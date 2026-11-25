"""Local coaching for the application-configuration objective. All evidence is owner-scoped."""

from copy import deepcopy
from math import inf, nextafter
from uuid import uuid4

from sqlalchemy import select

from . import followups
from .models import Attempt, CoachSession, Completion, ExerciseDraft, ExerciseResult, FollowupReview


LESSON = "cka-application-configuration"
SECRET = "cka-secret-deployment"
CONFIG = "cka-configmap-deployment"
TRANSFER = "cka-secret-deployment-transfer"
ORIGINALS = (SECRET, CONFIG)

# Hint selection reads frozen rubric IDs, never the learner's submitted values.
HINTS = {
    "resources": ("resource structure", "Check each document's kind and API version, then compare the Deployment selector with its Pod labels."),
    "namespace": ("namespace", "Compare metadata.namespace on the two resources; a Pod looks up its source in its own namespace."),
    "secret": ("Secret name or type", "Compare the Secret's metadata.name with the source name the task asks for, then check its type."),
    "configmap": ("ConfigMap name", "Compare the ConfigMap's metadata.name with the name required by the task."),
    "key": ("source key", "Find the exact key on the configuration resource and check its spelling, capitalization, and effective value."),
    "environment": ("target container", "Start at the regular container named by the task and find its own env entry."),
    "reference": ("environment reference", "Trace the target container's valueFrom to the source kind, object name and exact key in the Pod's namespace."),
}
DOCUMENT_HINT = ("YAML document", "First separate the two resource mappings with a YAML document separator and check the reported line.")
REDIRECT_LABELS = {"diagnostic": "the five-question diagnostic", "lesson": "the application configuration lesson",
                   "original": "the original Secret exercise"}


def latest_session(db, owner):
    return db.scalar(select(CoachSession).where(CoachSession.owner_id == owner)
                     .order_by(CoachSession.started_at.desc(), CoachSession.id.desc()).limit(1))


def view(session):
    if session is None:
        return {"session": None}
    state = session.state
    displayed = {}
    if state.get("selected_review"):
        due = state["due_review"]
        displayed = {"action": "followup", "target_id": due["id"], "reason": due["reason"], "hint": None}
    return {"session": {
        "id": session.id, "revision": session.revision, "status": session.status,
        **{key: state[key] for key in ("action", "target_id", "reason", "repair_outcome", "transfer_outcome")},
        "hint": state.get("hint"), "hints_shown": len(state["hints"]),
        **{key: state[key] for key in ("due_review", "switch_candidate", "last_review") if key in state},
        **displayed,
    }}


def latest_quiz(db, owner):
    return db.execute(select(Attempt.id, Attempt.score, Attempt.submitted_at)
                      .where(Attempt.owner_id == owner, Attempt.lesson_id == LESSON, Attempt.status == "submitted")
                      .order_by(Attempt.submitted_at.desc(), Attempt.id.desc()).limit(1)).first()


def checks(owner, exercise):
    return select(ExerciseResult).where(ExerciseResult.owner_id == owner, ExerciseResult.exercise_id == exercise)


def last_check(db, owner, exercise):
    return db.scalar(checks(owner, exercise).order_by(ExerciseResult.draft_revision.desc()).limit(1))


def graded(result):
    return result.score == result.total


def requirement(result):
    if result.snapshot.get("diagnostic"):
        return DOCUMENT_HINT
    for row in result.snapshot["feedback"]:
        if not row["passed"] and row["id"] == "reference":
            feedback = row["message"]
            if "KeyRef.key must" in feedback:
                return "referenced key", "Compare the key in the target container’s valueFrom with the exact spelling of the key stored on its source."
            if "KeyRef.name must" in feedback:
                return "referenced name", "Trace the name in the target container’s valueFrom back to the source resource’s metadata.name."
            if "hard-coded" in feedback:
                return "hard-coded environment value", "Find the literal value on the target env entry and trace how valueFrom would read it from the configuration resource."
        if not row["passed"] and row["id"] in HINTS:
            return HINTS[row["id"]]
    return DOCUMENT_HINT


def set_decision(state, action, target, reason):
    state.update(action=action, target_id=target, reason=reason, hint=None)


def update_repair(db, owner, state):
    focus = state.get("repair_focus")
    if not focus:
        return
    passed = db.scalar(checks(owner, focus["exercise"]).where(
        ExerciseResult.draft_revision > focus["revision"], ExerciseResult.score == ExerciseResult.total,
    ).order_by(ExerciseResult.draft_revision).limit(1))
    if passed:
        followups.offer(db, passed, focus["hinted"])
        state["repair_outcome"] = "assisted" if focus["hinted"] else "unassisted"
        state["repair_result_id"] = passed.id
        state.pop("repair_focus")


def offer_transfer(db, owner, state, reason):
    prior = last_check(db, owner, TRANSFER)
    if prior and graded(prior):
        previous = state.get("transfer_result_id")
        if previous != prior.id:
            # A pass checked outside a coached transfer is evidence of completion,
            # but cannot establish a fresh coached transfer.
            if not previous:
                state["transfer_outcome"] = None
            reason = f"Your saved variation check met {prior.score}/{prior.total} requirements, so you can end this session."
        elif state["transfer_outcome"] == "first_unassisted":
            reason = f"Your first check on the fresh variation met {prior.score}/{prior.total} requirements without a coach hint."
        elif state["transfer_outcome"] == "after_retry":
            reason = f"Your variation now meets {prior.score}/{prior.total} requirements after an earlier check."
        else:
            reason = f"Your saved variation now meets {prior.score}/{prior.total} requirements."
        set_decision(state, "complete", None, reason)
        return
    if "transfer_fresh" not in state:
        state["transfer_fresh"] = prior is None and db.get(ExerciseDraft, (owner, TRANSFER)) is None
    if prior:
        reason = f"Your variation check met {prior.score}/{prior.total} requirements, so reopen its saved draft to address the remaining feedback."
    set_decision(state, "transfer", TRANSFER, reason)


def redirect_marker(db, owner, action):
    if action == "lesson":
        return db.scalar(select(Completion.completed_at).where(Completion.owner_id == owner, Completion.lesson_id == LESSON))
    if action == "original":
        check = last_check(db, owner, SECRET)
        return check.id if check else None
    quiz = latest_quiz(db, owner)
    return quiz.id if quiz else None


def decide(db, owner, state):
    update_repair(db, owner, state)
    redirect = state.get("redirect")
    if redirect:
        if redirect_marker(db, owner, redirect["action"]) == redirect["marker"]:
            return
        del state["redirect"]
    quiz = latest_quiz(db, owner)
    originals = [check for exercise in ORIGINALS if (check := last_check(db, owner, exercise))]
    originals.sort(key=lambda row: (row.checked_at, row.id), reverse=True)
    if originals and state.get("repair_result_id") == originals[0].id:
        originals = originals[:1]
    if not quiz:
        reason = "You have no submitted configuration quiz yet, so start with five questions to choose what to work on."
        set_decision(state, "diagnostic", LESSON, reason)
        return

    if quiz.score < 4:
        studied = redirect_marker(db, owner, "lesson")
        if studied and studied >= quiz.submitted_at:
            set_decision(state, "diagnostic", LESSON, f"You studied the lesson after your {quiz.score}/5 quiz, so try the diagnostic again.")
        else:
            set_decision(state, "lesson", LESSON, f"Your latest configuration quiz scored {quiz.score}/5, so review how a container resolves its configuration.")
        return

    failed = next((row for row in originals if not graded(row)), None)
    if failed is not None:
        name = "Secret" if failed.exercise_id == SECRET else "ConfigMap"
        label, _hint = requirement(failed)
        reason = (f"Your configuration quiz scored {quiz.score}/5, but your {name} check met {failed.score}/{failed.total} "
                  f"requirements and flagged the {label}, so reopen that draft.")
        set_decision(state, "repair", failed.exercise_id, reason)
        focus = state.get("repair_focus")
        if not focus or focus["exercise"] != failed.exercise_id:
            focus = {"exercise": failed.exercise_id, "hinted": False}
        focus.update(revision=failed.draft_revision, result_id=failed.id)
        state["repair_focus"] = focus
        revealed = next((hint for hint in reversed(state["hints"]) if hint["result_id"] == failed.id), None)
        state["hint"] = revealed["text"] if revealed else None
        return

    if originals:
        passed = originals[0]
        if state.get("repair_result_id") == passed.id and state["repair_outcome"] == "assisted":
            reason = (f"Your repaired draft met {passed.score}/{passed.total} requirements after a hint, so try "
                      "the Secret variation with different names and keys.")
        else:
            reason = f"Your original manifest met {passed.score}/{passed.total} requirements, so try tracing the references on the Secret variation."
        offer_transfer(db, owner, state, reason)
        return
    set_decision(state, "original", SECRET, f"Your quiz scored {quiz.score}/5 and you have no checked configuration manifest yet, so try the Secret exercise.")


def persist(session, state):
    if state != session.state:
        session.state = state
        session.revision += 1


def due_summary(row):
    reason = f"For the review scheduled for {row.scheduled_date}, {row.reason[0].lower()}{row.reason[1:]}"
    return {"id": row.id, "scheduled_date": row.scheduled_date, "status": row.status, "revision": row.revision,
            "reason": reason, "recommendation": row.recommendation}


def choose_review(db, owner, state, day, enabled, *, prioritize=False):
    """Overlay a due review on the regular activity, retaining its hint, redirect and draft target."""
    selected_id = state.get("selected_review")
    deferred = state.get("deferred_reviews", [])
    selected = db.get(FollowupReview, selected_id) if enabled and selected_id else None
    if selected and selected.owner_id != owner:
        selected = None
    if selected and selected.status == "completed":
        state["last_review"] = {"id": selected.id, "result_id": selected.last_result_id, "outcome": selected.outcome}
    if selected and (not followups.available(selected, day) or selected.id in deferred):
        selected = None

    oldest = None
    if enabled:
        candidates = select(FollowupReview).where(FollowupReview.owner_id == owner,
                    FollowupReview.status.in_(("scheduled", "needs_repair")), FollowupReview.scheduled_date <= day)
        if deferred:
            candidates = candidates.where(FollowupReview.id.not_in(deferred))
        oldest = db.scalar(candidates.order_by(FollowupReview.scheduled_date, FollowupReview.id).limit(1))

    if not selected and (prioritize or selected_id or state["action"] == "complete"):
        selected = oldest
    for key in ("selected_review", "due_review", "switch_candidate"):
        state.pop(key, None)
    if selected:
        state["selected_review"] = selected.id
        state["due_review"] = due_summary(selected)
        if oldest and oldest.id != selected.id:
            state["switch_candidate"] = due_summary(oldest)
    elif oldest:
        state["due_review"] = due_summary(oldest)


def sync_reviews(db, session, day, enabled):
    if session and session.status == "active":
        state = deepcopy(session.state)
        choose_review(db, session.owner_id, state, day, enabled)
        persist(session, state)


def refresh(db, session):
    state = deepcopy(session.state)
    decide(db, session.owner_id, state)
    persist(session, state)


def start(db, owner, timestamp, reviews_enabled):
    previous = latest_session(db, owner)
    if previous and previous.status == "active":
        refresh(db, previous)
        sync_reviews(db, previous, followups.today(timestamp), reviews_enabled)
        return previous
    state = {"hints": [], "repair_outcome": None, "transfer_outcome": None}
    if previous:
        for key in ("repair_focus", "repair_result_id", "repair_outcome", "transfer_outcome", "transfer_result_id", "transfer_fresh"):
            if key in previous.state:
                state[key] = deepcopy(previous.state[key])
    decide(db, owner, state)
    choose_review(db, owner, state, followups.today(timestamp), reviews_enabled, prioritize=True)
    # The latest saved session must remain deterministic even when two starts share one clock tick.
    started_at = max(timestamp, nextafter(previous.started_at, inf)) if previous else timestamp
    row = CoachSession(id=str(uuid4()), owner_id=owner, revision=1, started_at=started_at, status="active", state=state)
    db.add(row)
    return row


def command(db, session, payload, timestamp):
    if payload.command == "end":
        refresh(db, session)
        session.status = "ended"
        session.revision += 1
        return
    if payload.command == "refresh":
        refresh(db, session)
        return
    state = deepcopy(session.state)
    if payload.command == "switch_review":
        candidate = state.get("switch_candidate") if state.get("selected_review") else state.get("due_review")
        if not candidate or candidate["id"] != payload.review_id:
            raise ValueError("Reopen the coach to switch to the current due review.")
        state["selected_review"] = payload.review_id
    elif payload.command == "defer_review":
        due = state.get("due_review")
        if not due or due["id"] != payload.review_id:
            raise ValueError("Reopen the coach before deferring this review.")
        state.setdefault("deferred_reviews", []).append(due["id"])
        state.pop("selected_review", None)
        if state["action"] == "complete":
            state["redirect"] = {"action": "diagnostic", "marker": redirect_marker(db, session.owner_id, "diagnostic")}
            set_decision(state, "diagnostic", LESSON, "You chose to leave the due review for another session and revisit the configuration questions.")
    elif payload.command == "hint":
        if state.get("selected_review") or state["action"] != "repair":
            raise ValueError("A repair hint is available only while repairing the original draft.")
        if state.get("hint"):
            return
        focus = state["repair_focus"]
        result = db.get(ExerciseResult, focus["result_id"])
        _, hint = requirement(result)
        state["hints"].append({"result_id": result.id, "exercise": result.exercise_id, "shown_at": timestamp, "text": hint})
        state["hint"] = hint
        focus["hinted"] = True
    else:
        selected = state.pop("selected_review", None)
        if selected:
            state.setdefault("deferred_reviews", []).append(selected)
        action = payload.target
        state["redirect"] = {"action": action, "marker": redirect_marker(db, session.owner_id, action)}
        target = SECRET if action == "original" else LESSON
        set_decision(state, action, target, f"You chose {REDIRECT_LABELS[action]} as your next activity.")
    persist(session, state)


def activity_saved(db, owner, target_id, result=None):
    """Persist the next decision in the transaction that produced its evidence."""
    if target_id not in (LESSON, *ORIGINALS, TRANSFER):
        return
    session = latest_session(db, owner)
    if session is None or session.status != "active":
        return
    state = deepcopy(session.state)
    if (result and target_id == TRANSFER and state["action"] == "transfer" and not state.get("selected_review") and graded(result)
            and not state.get("transfer_result_id")):
        first = db.scalar(checks(owner, TRANSFER).order_by(ExerciseResult.draft_revision).limit(1))
        if first.id != result.id:
            state["transfer_outcome"] = "after_retry"
        elif state.get("transfer_fresh"):
            state["transfer_outcome"] = "first_unassisted"
        state["transfer_result_id"] = result.id
    decide(db, owner, state)
    persist(session, state)
