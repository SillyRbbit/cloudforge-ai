"""Local coaching for application configuration and NetworkPolicy. All evidence is owner-scoped."""

from copy import deepcopy
from datetime import date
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
WORKLOADS = "workloads-02"
NETWORKING = "networking-02"
DASHBOARD = "dashboard"
NET_LESSON = "cka-network-policy"
NETWORK = "cka-network-policy-ingress"

NETWORK_HINTS = {
    "resource": ("policy identity", "Check the policy kind, API version and namespace against the task."),
    "target": ("destination selector", "Compare spec.podSelector with the labels of the destination Pods."),
    "direction": ("traffic direction", "Check which directions policyTypes isolates and whether the task calls for egress isolation."),
    "sources": ("ingress source selector", "Trace each ingress rule’s from list and check which Pods and namespaces its peer selectors admit."),
    "ports": ("ingress port", "Check the protocol and numeric port on each ingress rule that can admit traffic."),
}
NETWORK_DOCUMENT = ("YAML document", "Check the reported YAML diagnostic and start with one NetworkPolicy mapping.")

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


def latest_session(db, owner, scope):
    query = select(CoachSession).where(CoachSession.owner_id == owner)
    order = (CoachSession.started_at.desc(), CoachSession.id.desc())
    stored_scope = CoachSession.state["scope"].as_string()
    row = db.scalar(query.where(stored_scope == scope).order_by(*order).limit(1))
    if row or scope == NETWORKING:
        return row
    # Earlier releases shared one configuration session between both entry points.
    # The first compatible entry adopts that exact session and keeps its saved ID.
    legacy = db.scalar(query.where(stored_scope.is_(None)).order_by(*order).limit(1))
    if legacy and legacy.status == "active":
        state = deepcopy(legacy.state)
        state.update(scope=scope, objective_id=WORKLOADS)
        persist(legacy, state)
        return legacy
    return legacy if scope == WORKLOADS else None


def active_sessions(db, owner):
    return db.scalars(select(CoachSession).where(CoachSession.owner_id == owner, CoachSession.status == "active")
                      .order_by(CoachSession.started_at, CoachSession.id)).all()


def view(session):
    if session is None:
        return {"session": None}
    state = session.state
    displayed = {}
    # Ended sessions saved before mixed reviews have configuration-only metadata.
    review_metadata = {key: {"objective_id": WORKLOADS, **state[key]}
                       for key in ("due_review", "switch_candidate", "last_review") if key in state}
    if state.get("selected_review"):
        due = state["due_review"]
        displayed = {"action": "followup", "target_id": due["id"], "reason": due["reason"], "hint": None}
    return {"session": {
        "scope": state.get("scope", WORKLOADS),
        "objective_id": review_metadata["due_review"]["objective_id"] if displayed else state.get("objective_id", WORKLOADS),
        "id": session.id, "revision": session.revision, "status": session.status,
        **{key: state[key] for key in ("action", "target_id", "reason", "repair_outcome", "transfer_outcome")},
        "hint": state.get("hint"), "hints_shown": len(state["hints"]),
        **review_metadata, **({"network_outcome": state["network_outcome"]} if state.get("network_outcome") else {}),
        **({"activity_candidate": state["activity_candidate"]} if state.get("activity_candidate") and not state.get("due_review") else {}),
        **displayed,
    }}


def latest_quiz(db, owner, lesson=LESSON):
    return db.execute(select(Attempt.id, Attempt.score, Attempt.submitted_at)
                      .where(Attempt.owner_id == owner, Attempt.lesson_id == lesson, Attempt.status.in_(("submitted", "expired")))
                      .order_by(Attempt.submitted_at.desc(), Attempt.id.desc()).limit(1)).first()


def checks(owner, exercise):
    return select(ExerciseResult).where(ExerciseResult.owner_id == owner, ExerciseResult.exercise_id == exercise)


def last_check(db, owner, exercise):
    return db.scalar(checks(owner, exercise).order_by(ExerciseResult.draft_revision.desc()).limit(1))


def graded(result):
    return result.score == result.total


def requirement(result, *, exercise_id=None):
    if (exercise_id or result.exercise_id) == NETWORK:
        if not result.snapshot.get("diagnostic"):
            for row in result.snapshot["feedback"]:
                if not row["passed"] and row["id"] in NETWORK_HINTS:
                    return NETWORK_HINTS[row["id"]]
        return NETWORK_DOCUMENT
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
        if passed.exercise_id == TRANSFER:
            state.pop("repair_focus")
            return
        hinted = focus["hinted"] or repair_was_hinted(db, owner, passed)
        if passed.exercise_id in ORIGINALS:
            followups.offer(db, passed, hinted)
        state["repair_outcome"] = "assisted" if hinted else "unassisted"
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


def redirect_marker(db, owner, action, objective=WORKLOADS):
    lesson = NET_LESSON if objective == NETWORKING else LESSON
    if action == "lesson":
        return db.scalar(select(Completion.completed_at).where(Completion.owner_id == owner, Completion.lesson_id == lesson))
    if action == "original":
        check = last_check(db, owner, NETWORK if objective == NETWORKING else SECRET)
        return check.id if check else None
    quiz = latest_quiz(db, owner, lesson)
    return quiz.id if quiz else None


def decide_config(db, owner, state):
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
        set_repair(state, failed, reason)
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


def set_repair(state, failed, reason):
    set_decision(state, "repair", failed.exercise_id, reason)
    field = "network_focus" if failed.exercise_id == NETWORK else "repair_focus"
    focus = state.get(field)
    if not focus or focus["exercise"] != failed.exercise_id:
        focus = {"exercise": failed.exercise_id, "hinted": False}
    focus.update(revision=failed.draft_revision, result_id=failed.id)
    state[field] = focus
    shown = next((hint for hint in reversed(state["hints"]) if hint["result_id"] == failed.id), None)
    state["hint"] = shown["text"] if shown else None


def recommend_repair(db, owner, state, objective, failed):
    network = objective == NETWORKING
    quiz = latest_quiz(db, owner, NET_LESSON if network else LESSON)
    label = "NetworkPolicy" if network else "configuration"
    finding, _hint = requirement(failed)
    evidence = f"Your {label} quiz scored {quiz.score}/5, and your" if quiz else "Your"
    name = {NETWORK: "NetworkPolicy", SECRET: "Secret", CONFIG: "ConfigMap", TRANSFER: "Secret variation"}[failed.exercise_id]
    set_repair(state, failed, f"{evidence} {name} manifest checked {failed.score}/{failed.total} and flagged the {finding}, so reopen that draft.")


def repair_was_hinted(db, owner, result):
    prior = checks(owner, result.exercise_id).where(ExerciseResult.draft_revision < result.draft_revision)
    last_pass = db.scalar(prior.where(ExerciseResult.score == ExerciseResult.total)
                          .order_by(ExerciseResult.draft_revision.desc()).limit(1))
    since = last_pass.draft_revision if last_pass else 0
    failed_ids = set(db.scalars(prior.where(ExerciseResult.draft_revision > since).with_only_columns(ExerciseResult.id)))
    # Account-wide because different coach entry points open the same saved draft.
    histories = db.scalars(select(CoachSession.state).where(CoachSession.owner_id == owner))
    return any(hint["result_id"] in failed_ids for saved in histories for hint in saved.get("hints", []))


def network_pass(db, owner, result):
    prior = checks(owner, NETWORK).where(ExerciseResult.draft_revision < result.draft_revision)
    previous = db.scalar(prior.order_by(ExerciseResult.draft_revision.desc()).limit(1))
    if previous is None:
        outcome = "first_unassisted"
    elif graded(previous):
        outcome = "practice_pass"
    else:
        outcome = "assisted_repair" if repair_was_hinted(db, owner, result) else "unassisted_repair"
    return {"result_id": result.id, "outcome": outcome}


def decide_network(db, owner, state):
    quiz = latest_quiz(db, owner, NET_LESSON)
    checked = last_check(db, owner, NETWORK)
    if checked and not graded(checked):
        recommend_repair(db, owner, state, NETWORKING, checked)
    elif checked:
        state["network_outcome"] = network_pass(db, owner, checked)
        state.pop("network_focus", None)
        set_decision(state, "complete", None, f"Your NetworkPolicy manifest checked {checked.score}/{checked.total}, so you can end this session.")
    elif not quiz:
        set_decision(state, "diagnostic", NET_LESSON, "You have no scored NetworkPolicy quiz or manifest check yet, so start with five questions.")
    elif quiz.score < 4:
        studied = redirect_marker(db, owner, "lesson", NETWORKING)
        if studied and studied >= quiz.submitted_at:
            set_decision(state, "diagnostic", NET_LESSON, f"You studied NetworkPolicy after your {quiz.score}/5 quiz, so retry the five questions.")
        else:
            set_decision(state, "lesson", NET_LESSON, f"Your NetworkPolicy quiz scored {quiz.score}/5, so review how ingress rules select sources and ports.")
    else:
        set_decision(state, "original", NETWORK, f"Your NetworkPolicy quiz scored {quiz.score}/5 and you have no checked policy yet, so try the ingress exercise.")


def decide(db, owner, state):
    objective = state.get("objective_id", WORKLOADS)
    redirect = state.get("redirect")
    if redirect:
        if redirect_marker(db, owner, redirect["action"], objective) == redirect["marker"]:
            return
        del state["redirect"]
    if objective == NETWORKING:
        decide_network(db, owner, state)
    else:
        decide_config(db, owner, state)


def dashboard_pick(db, owner, state):
    """Equal priority uses the authored order: workloads first, then networking."""
    objectives = ((WORKLOADS, LESSON, (*ORIGINALS, TRANSFER)), (NETWORKING, NET_LESSON, (NETWORK,)))
    choices = []
    for order, (objective, lesson, exercises) in enumerate(objectives):
        rows = [row for exercise in exercises if (row := last_check(db, owner, exercise))]
        failures = sorted((row for row in rows if not graded(row)), key=lambda row: (-row.checked_at, row.exercise_id))
        quiz = latest_quiz(db, owner, lesson)
        pending = db.execute(select(Attempt.responses).where(Attempt.owner_id == owner, Attempt.lesson_id == lesson,
                             Attempt.status == "in_progress").order_by(Attempt.started_at.desc(), Attempt.id.desc()).limit(1)).first()
        if failures:
            rank = 0
        elif not rows and not quiz and pending is None:
            rank = 1
        elif not rows:
            rank = 2
        else:
            rank = 3
        # In the refresher tier, rotate to the least recently checked objective.
        recency = max((row.checked_at for row in rows), default=0) if rank == 3 else 0
        choices.append(((rank, recency, order), objective, lesson, failures, pending))
    (rank, recency, _order), objective, lesson, failures, pending = min(choices, key=lambda item: item[0])
    state["objective_id"] = objective
    state.pop("redirect", None)
    if failures:
        recommend_repair(db, owner, state, objective, failures[0])
    elif rank == 1 and all(choice[0][0] == 1 for choice in choices):
        set_decision(state, "diagnostic", lesson, "Neither objective has a scored quiz or manifest check yet, so start with the configuration questions, which come first on a tie.")
    elif rank == 2 and pending is not None:
        name = "configuration" if objective == WORKLOADS else "NetworkPolicy"
        answered = sum(value is not None for value in pending.responses.values())
        set_decision(state, "diagnostic", lesson, f"Your unfinished {name} diagnostic has {answered} of 5 answers saved, so resume that practice.")
    elif rank == 3:
        name = "configuration" if objective == WORKLOADS else "NetworkPolicy"
        set_decision(state, "diagnostic", lesson, f"Both objectives have passing manifest checks, so revisit {name}, whose latest passing check on {date.fromtimestamp(recency)} is the oldest.")
    else:
        decide(db, owner, state)


def select_regular(db, owner, state):
    if state.get("scope") == DASHBOARD:
        dashboard_pick(db, owner, state)
        return
    objective = state.get("objective_id", WORKLOADS)
    if objective == WORKLOADS and not state.get("legacy_progression"):
        rows = [row for task in (*ORIGINALS, TRANSFER) if (row := last_check(db, owner, task)) and not graded(row)]
        if rows:
            failed = min(rows, key=lambda row: (-row.checked_at, row.exercise_id))
            recommend_repair(db, owner, state, WORKLOADS, failed)
            return
    decide(db, owner, state)


def refresh_candidate(db, owner, state):
    state.pop("activity_candidate", None)
    if state.get("legacy_progression") or "scope" not in state:
        return
    proposal = deepcopy(state)
    proposal.pop("redirect", None)
    select_regular(db, owner, proposal)
    if state["scope"] != DASHBOARD and proposal["action"] != "repair":
        return
    if (proposal["objective_id"], proposal["target_id"], proposal["action"]) != (
            state["objective_id"], state["target_id"], state["action"]):
        state["activity_candidate"] = {key: proposal[key] for key in ("objective_id", "action", "target_id", "reason")}


def persist(session, state):
    if state != session.state:
        session.state = state
        session.revision += 1


def due_summary(row):
    reason = f"For the review scheduled for {row.scheduled_date}, {row.reason[0].lower()}{row.reason[1:]}"
    return {"id": row.id, "objective_id": followups.SOURCE_OBJECTIVES[row.source_exercise_id], "scheduled_date": row.scheduled_date, "status": row.status, "revision": row.revision,
            "reason": reason, "recommendation": row.recommendation}


def choose_review(db, owner, state, day, review_sources, *, prioritize=False):
    """Overlay a due review on the regular activity, retaining its hint, redirect and draft target."""
    scope = state.get("scope", WORKLOADS)
    eligible_sources = {source for source in review_sources
                        if scope == DASHBOARD or followups.SOURCE_OBJECTIVES[source] == scope}
    selected_id = state.get("selected_review")
    deferred = state.get("deferred_reviews", [])
    selected = db.get(FollowupReview, selected_id) if eligible_sources and selected_id else None
    if selected and (selected.owner_id != owner or selected.source_exercise_id not in eligible_sources):
        selected = None
    if selected and selected.status == "completed":
        state["last_review"] = {"id": selected.id, "objective_id": followups.SOURCE_OBJECTIVES[selected.source_exercise_id],
                                "result_id": selected.last_result_id, "outcome": selected.outcome}
    if selected and (not followups.available(selected, day) or selected.id in deferred):
        selected = None

    oldest = None
    if eligible_sources:
        candidates = select(FollowupReview).where(FollowupReview.owner_id == owner,
                    FollowupReview.source_exercise_id.in_(eligible_sources),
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


def sync_reviews(db, session, day, review_sources):
    if session and session.status == "active":
        state = deepcopy(session.state)
        choose_review(db, session.owner_id, state, day, review_sources)
        persist(session, state)


def sync_all_reviews(db, owner, day, review_sources):
    for session in active_sessions(db, owner):
        sync_reviews(db, session, day, review_sources)


def refresh(db, session):
    state = deepcopy(session.state)
    refresh_candidate(db, session.owner_id, state)
    persist(session, state)


def start(db, owner, timestamp, review_sources, scope, *, legacy_progression=False):
    previous = latest_session(db, owner, scope)
    if previous and previous.status == "active":
        refresh(db, previous)
        sync_reviews(db, previous, followups.today(timestamp), review_sources)
        return previous
    state = {"scope": scope, "objective_id": NETWORKING if scope == NETWORKING else WORKLOADS,
             "hints": [], "repair_outcome": None, "transfer_outcome": None}
    if legacy_progression:
        state["legacy_progression"] = True
    if previous:
        for key in ("repair_focus", "repair_result_id", "repair_outcome", "transfer_outcome", "transfer_result_id", "transfer_fresh", "network_outcome"):
            if key in previous.state:
                state[key] = deepcopy(previous.state[key])
    update_repair(db, owner, state)
    select_regular(db, owner, state)
    choose_review(db, owner, state, followups.today(timestamp), review_sources, prioritize=True)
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
    objective = state.get("objective_id", WORKLOADS)
    if payload.command == "switch_activity":
        if not state.get("activity_candidate") or state.get("due_review"):
            raise ValueError("Reopen the coach to switch to the current recommendation.")
        state.pop("redirect", None)
        select_regular(db, session.owner_id, state)
    elif payload.command == "switch_review":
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
            lesson = NET_LESSON if objective == NETWORKING else LESSON
            state["redirect"] = {"action": "diagnostic", "marker": redirect_marker(db, session.owner_id, "diagnostic", objective)}
            set_decision(state, "diagnostic", lesson, "You chose to leave the due review for another session and revisit the practice questions.")
    elif payload.command == "hint":
        if state.get("selected_review") or state["action"] != "repair":
            raise ValueError("A repair hint is available only while repairing the original draft.")
        if state.get("hint"):
            return
        focus = state["network_focus" if objective == NETWORKING else "repair_focus"]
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
        if selected:
            objective = state["due_review"].get("objective_id", WORKLOADS)
            state["objective_id"] = objective
        state["redirect"] = {"action": action, "marker": redirect_marker(db, session.owner_id, action, objective)}
        if objective == NETWORKING:
            target = NETWORK if action == "original" else NET_LESSON
            label = {"diagnostic": "the NetworkPolicy questions", "lesson": "the NetworkPolicy lesson", "original": "the NetworkPolicy exercise"}[action]
        else:
            target = SECRET if action == "original" else LESSON
            label = REDIRECT_LABELS[action]
        set_decision(state, action, target, f"You chose {label} as your next activity.")
    refresh_candidate(db, session.owner_id, state)
    persist(session, state)


def activity_saved(db, owner, target_id, result=None, *, activity="manifest", review_sources=()):
    """Persist the next decision in the transaction that produced its evidence."""
    if target_id not in (LESSON, *ORIGINALS, TRANSFER, NET_LESSON, NETWORK):
        return
    sessions = active_sessions(db, owner)
    if target_id == NETWORK and NETWORK in review_sources and result and graded(result):
        previous = db.scalar(checks(owner, NETWORK).where(ExerciseResult.draft_revision < result.draft_revision)
                             .order_by(ExerciseResult.draft_revision.desc()).limit(1))
        if previous and not graded(previous):
            hinted = repair_was_hinted(db, owner, result)
            coached = any(session.state["action"] == "repair" and session.state["target_id"] == NETWORK
                          and not session.state.get("selected_review")
                          and session.state.get("network_focus", {}).get("result_id") == previous.id for session in sessions)
            if hinted or coached:
                finding, _ = requirement(previous)
                followups.offer(db, result, hinted, finding)
    for session in sessions:
        state = deepcopy(session.state)
        network = target_id in (NET_LESSON, NETWORK)
        relevant = network == (state.get("objective_id", WORKLOADS) == NETWORKING)
        if not relevant and state.get("scope") != DASHBOARD:
            continue
        if (result and target_id == TRANSFER and state["target_id"] == TRANSFER
                and not state.get("selected_review") and graded(result) and not state.get("transfer_result_id")):
            first = db.scalar(checks(owner, TRANSFER).order_by(ExerciseResult.draft_revision).limit(1))
            if first.id != result.id:
                state["transfer_outcome"] = "after_retry"
            elif state.get("transfer_fresh"):
                state["transfer_outcome"] = "first_unassisted"
            state["transfer_result_id"] = result.id
        same_target = target_id == state["target_id"] and (
            activity == "manifest" or state["action"] == activity)
        if relevant and (state.get("legacy_progression") or same_target):
            update_repair(db, owner, state)
            if result and not graded(result) and not state.get("legacy_progression"):
                state.pop("redirect", None)
                recommend_repair(db, owner, state, state["objective_id"], result)
            else:
                decide(db, owner, state)
            if state["action"] == "complete" and state.get("scope") == DASHBOARD:
                dashboard_pick(db, owner, state)
        refresh_candidate(db, owner, state)
        persist(session, state)
