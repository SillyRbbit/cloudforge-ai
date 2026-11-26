"""Evidence-based coaching for the installed CKA activities. All evidence is owner-scoped."""

from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime
from math import inf, nextafter
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.engine import Row

from . import followups, outage, outage_reviews, service_case
from .models import PolicyConnectionComparison, Attempt, CoachSession, Completion, ExerciseDraft, ExerciseResult, FollowupReview, OutageReview, OutageCheckedResult, OutageRun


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
TROUBLE = "troubleshooting-05"
SERVICE_LESSON = "cka-service-selectors"
OBJECTIVE_LESSONS = {WORKLOADS: LESSON, NETWORKING: NET_LESSON, TROUBLE: SERVICE_LESSON}
ORIGINAL_TARGETS = {WORKLOADS: SECRET, NETWORKING: NETWORK, TROUBLE: service_case.ID}
OBJECTIVE_NAMES = {WORKLOADS: "configuration", NETWORKING: "NetworkPolicy", TROUBLE: "Service troubleshooting"}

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
    if row or scope not in (WORKLOADS, DASHBOARD):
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
        displayed = {"action": "followup", "target_id": due["id"], "reason": due["reason"],
                     "evidence": due.get("evidence", []), "hint": None}
    return {"session": {
        "scope": state.get("scope", WORKLOADS),
        "objective_id": review_metadata["due_review"]["objective_id"] if displayed else state.get("objective_id", WORKLOADS),
        "id": session.id, "revision": session.revision, "status": session.status,
        **{key: state[key] for key in ("action", "target_id", "reason", "repair_outcome", "transfer_outcome")},
        "hint": state.get("hint"), "hints_shown": len(state["hints"]), "evidence": state.get("evidence", []),
        **review_metadata, **({"network_outcome": state["network_outcome"]} if state.get("network_outcome") else {}),
        **({"activity_candidate": state["activity_candidate"]} if state.get("activity_candidate") and not state.get("due_review") else {}),
        **displayed,
    }}


def latest_quiz(db, owner, lesson=LESSON):
    return db.execute(select(Attempt.id, Attempt.score, Attempt.submitted_at, Attempt.status)
                      .where(Attempt.owner_id == owner, Attempt.lesson_id == lesson, Attempt.status.in_(("submitted", "expired")))
                      .order_by(Attempt.submitted_at.desc(), Attempt.id.desc()).limit(1)).first()


def checks(owner, exercise):
    return select(ExerciseResult).where(ExerciseResult.owner_id == owner, ExerciseResult.exercise_id == exercise)


def last_check(db, owner, exercise):
    return db.scalar(checks(owner, exercise).order_by(ExerciseResult.draft_revision.desc()).limit(1))


def graded(result):
    return result.score == result.total


def requirement(result, *, exercise_id=None):
    if (exercise_id or result.exercise_id) == service_case.ID:
        return service_case.REVIEW_REPAIRS[service_case.failed_finding(result)]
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


def manifest_evidence(result, *, objective=None, review_id=None, outcome=None):
    exercise = result.exercise_id
    if exercise == service_case.ID:
        objective = TROUBLE
        result_outcome = result.snapshot["case"]["outcome"]
        outcome = "failed" if result_outcome == "miss" else result_outcome
    return {"kind": "delayed_review" if review_id else "manifest",
            "objective_id": objective or (NETWORKING if exercise == NETWORK else WORKLOADS),
            "result_id": result.id, "exercise_id": exercise, "review_id": review_id,
            "score": result.score, "total": result.total, "outcome": outcome or ("passed" if graded(result) else "failed")}


def quiz_evidence(quiz, objective):
    return {"kind": "quiz", "objective_id": objective, "result_id": quiz.id, "exercise_id": None,
            "review_id": None, "score": quiz.score, "total": 5, "outcome": quiz.status}


def set_decision(state, action, target, reason, *evidence):
    state.update(action=action, target_id=target, reason=reason, hint=None, evidence=list(evidence))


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


def offer_transfer(db, owner, state, reason, original):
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
        set_decision(state, "complete", None, reason, manifest_evidence(prior))
        return
    if "transfer_fresh" not in state:
        state["transfer_fresh"] = prior is None and db.get(ExerciseDraft, (owner, TRANSFER)) is None
    if prior:
        reason = f"Your variation check met {prior.score}/{prior.total} requirements, so reopen its saved draft to address the remaining feedback."
    set_decision(state, "transfer", TRANSFER, reason, manifest_evidence(prior or original))


def redirect_marker(db, owner, action, objective=WORKLOADS):
    lesson = OBJECTIVE_LESSONS[objective]
    if action == "lesson":
        return db.scalar(select(Completion.completed_at).where(Completion.owner_id == owner, Completion.lesson_id == lesson))
    if action == "original":
        check = last_check(db, owner, ORIGINAL_TARGETS[objective])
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
            set_decision(state, "diagnostic", LESSON, f"You studied the lesson after your {quiz.score}/5 quiz, so try the diagnostic again.", quiz_evidence(quiz, WORKLOADS))
        else:
            set_decision(state, "lesson", LESSON, f"Your latest configuration quiz scored {quiz.score}/5, so review how a container resolves its configuration.", quiz_evidence(quiz, WORKLOADS))
        return

    failed = next((row for row in originals if not graded(row)), None)
    if failed is not None:
        name = "Secret" if failed.exercise_id == SECRET else "ConfigMap"
        label, _hint = requirement(failed)
        reason = (f"Your configuration quiz scored {quiz.score}/5, but your {name} check met {failed.score}/{failed.total} "
                  f"requirements and flagged the {label}, so reopen that draft.")
        set_repair(state, failed, reason, quiz)
        return

    if originals:
        passed = originals[0]
        if state.get("repair_result_id") == passed.id and state["repair_outcome"] == "assisted":
            reason = (f"Your repaired draft met {passed.score}/{passed.total} requirements after a hint, so try "
                      "the Secret variation with different names and keys.")
        else:
            reason = f"Your original manifest met {passed.score}/{passed.total} requirements, so try tracing the references on the Secret variation."
        offer_transfer(db, owner, state, reason, passed)
        return
    set_decision(state, "original", SECRET, f"Your quiz scored {quiz.score}/5 and you have no checked configuration manifest yet, so try the Secret exercise.", quiz_evidence(quiz, WORKLOADS))


def set_repair(state, failed, reason, quiz=None):
    evidence = manifest_evidence(failed)
    set_decision(state, "repair", failed.exercise_id, reason, evidence)
    if quiz:
        state["evidence"].append(quiz_evidence(quiz, evidence["objective_id"]))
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
    set_repair(state, failed, f"{evidence} {name} manifest checked {failed.score}/{failed.total} and flagged the {finding}, so reopen that draft.", quiz)


def repair_was_hinted(db, owner, result):
    prior = checks(owner, result.exercise_id).where(ExerciseResult.draft_revision < result.draft_revision)
    last_pass = db.scalar(prior.where(ExerciseResult.score == ExerciseResult.total)
                          .order_by(ExerciseResult.draft_revision.desc()).limit(1))
    since = last_pass.draft_revision if last_pass else 0
    failed_ids = set(db.scalars(prior.where(ExerciseResult.draft_revision > since).with_only_columns(ExerciseResult.id)))
    if result.exercise_id == NETWORK and failed_ids:
        comparison = db.scalar(select(PolicyConnectionComparison.result_id).where(
            PolicyConnectionComparison.repair_miss_id.in_(failed_ids)).limit(1))
        if comparison:
            return True
    # Account-wide because different coach entry points open the same saved draft.
    histories = db.scalars(select(CoachSession.state).where(CoachSession.owner_id == owner))
    return any(hint["result_id"] in failed_ids for saved in histories for hint in saved.get("hints", []))


def network_pass_outcome(has_previous, previous_passed, repair_hinted):
    if not has_previous:
        return "first_unassisted"
    if previous_passed:
        return "practice_pass"
    return "assisted_repair" if repair_hinted else "unassisted_repair"


def network_pass(db, owner, result):
    prior = checks(owner, NETWORK).where(ExerciseResult.draft_revision < result.draft_revision)
    previous = db.scalar(prior.order_by(ExerciseResult.draft_revision.desc()).limit(1))
    previous_passed = bool(previous and graded(previous))
    hinted = previous is not None and not previous_passed and repair_was_hinted(db, owner, result)
    return {"result_id": result.id, "outcome": network_pass_outcome(previous is not None, previous_passed, hinted)}


def decide_network(db, owner, state):
    quiz = latest_quiz(db, owner, NET_LESSON)
    checked = last_check(db, owner, NETWORK)
    if checked and not graded(checked):
        recommend_repair(db, owner, state, NETWORKING, checked)
    elif checked:
        state["network_outcome"] = network_pass(db, owner, checked)
        state.pop("network_focus", None)
        set_decision(state, "complete", None, f"Your NetworkPolicy manifest checked {checked.score}/{checked.total}, so you can end this session.", manifest_evidence(checked))
    elif not quiz:
        set_decision(state, "diagnostic", NET_LESSON, "You have no scored NetworkPolicy quiz or manifest check yet, so start with five questions.")
    elif quiz.score < 4:
        studied = redirect_marker(db, owner, "lesson", NETWORKING)
        if studied and studied >= quiz.submitted_at:
            set_decision(state, "diagnostic", NET_LESSON, f"You studied NetworkPolicy after your {quiz.score}/5 quiz, so retry the five questions.", quiz_evidence(quiz, NETWORKING))
        else:
            set_decision(state, "lesson", NET_LESSON, f"Your NetworkPolicy quiz scored {quiz.score}/5, so review how ingress rules select sources and ports.", quiz_evidence(quiz, NETWORKING))
    else:
        set_decision(state, "original", NETWORK, f"Your NetworkPolicy quiz scored {quiz.score}/5 and you have no checked policy yet, so try the ingress exercise.", quiz_evidence(quiz, NETWORKING))


CASE_OUTCOMES = {
    "first_unassisted": "on your first check without a hint",
    "hinted_repair": "after a repair with a requested hint",
    "unassisted_repair": "after a repair without a requested hint",
    "practice_pass": "on a repeat practice pass",
}
CASE_MISSES = {
    "document": "the YAML could not be read", "service": "the Service identity or configuration changed",
    "port": "the TCP forwarding changed", "invalid": "the selector was invalid",
    "none": "the selector matched no Pods", "subset": "the selector matched only some API Pods",
    "unintended": "the selector included the worker", "diagnosis": "the diagnosis missed the selector mismatch",
}


def case_check(db, owner):
    return db.scalar(service_case.prior_results(owner, db.info["service_case"]).limit(1))


def decide_case(db, owner, state, result=None):
    result = result or case_check(db, owner)
    if not result:
        fixture = db.info["service_case"]
        saved = db.get(ExerciseDraft, (owner, service_case.ID))
        progress = service_case.progress(db, owner, fixture)
        quiz = latest_quiz(db, owner, SERVICE_LESSON)
        if saved and saved.exercise_revision == fixture["revision"]:
            reason = "Your Service troubleshooting draft has no check yet, so reopen it to finish the case."
        elif progress and progress.inspected:
            count = len(progress.inspected)
            reason = f"You inspected {count} of 3 Service troubleshooting snapshots, so resume the case to check your diagnosis."
        elif quiz:
            reason = f"Your Service selectors quiz scored {quiz.score}/5 and you have no checked Service case, so inspect its snapshots."
        else:
            reason = "You have no checked Service troubleshooting case yet, so inspect its snapshots and diagnose the missing endpoints."
        evidence = [quiz_evidence(quiz, TROUBLE)] if quiz and not saved and not (progress and progress.inspected) else []
        set_decision(state, "original", service_case.ID, reason, *evidence)
        return
    proof = manifest_evidence(result)
    if graded(result):
        outcome = CASE_OUTCOMES[proof["outcome"]]
        reason = f"Your Service troubleshooting case scored {result.score}/{result.total} {outcome}, so you can finish this session."
        set_decision(state, "complete", None, reason, proof)
        return
    finding = CASE_MISSES[service_case.failed_finding(result)]
    reason = f"Your Service troubleshooting case scored {result.score}/{result.total} because {finding}, so reopen its saved draft."
    set_decision(state, "repair", service_case.ID, reason, proof)
    progress = service_case.progress(db, owner, db.info["service_case"])
    if progress:
        state["hint"] = next((h["text"] for h in progress.hints if h["result_id"] == result.id), None)


def decide(db, owner, state):
    objective = state.get("objective_id", WORKLOADS)
    redirect = state.get("redirect")
    if redirect:
        if redirect_marker(db, owner, redirect["action"], objective) == redirect["marker"]:
            return
        del state["redirect"]
    if objective == TROUBLE:
        decide_case(db, owner, state)
    elif objective == NETWORKING:
        decide_network(db, owner, state)
    else:
        decide_config(db, owner, state)




def outage_delayed_evidence(db, owner):
    cause = OutageRun.content["answer"]["diagnosis"].as_string()
    query = (select(OutageReview.id.label("review_id"), OutageReview.scheduled_date, OutageReview.opened_on,
                    OutageRun.id.label("run_id"),
                    OutageRun.sequence, cause.label("cause"), OutageCheckedResult.id, OutageCheckedResult.score,
                    OutageCheckedResult.outcome, OutageCheckedResult.snapshot["checked_at"].as_float().label("checked_at"))
             .join_from(OutageReview, OutageRun, OutageReview.run_id == OutageRun.id)
             .join(OutageCheckedResult, (OutageReview.last_result_id == OutageCheckedResult.id)
                   & (OutageCheckedResult.run_id == OutageRun.id))
             .where(OutageReview.owner_id == owner, OutageRun.owner_id == owner, OutageReview.status == "completed"))
    for row in db.execute(query):
        # Older snapshots have no check timestamp. Use the latest known day lower bound.
        recorded = row.checked_at
        if recorded is None:
            known_day = max(row.scheduled_date, row.opened_on or row.scheduled_date)
            recorded = datetime.fromisoformat(known_day).timestamp()
        evidence = {"kind": "delayed_review", "objective_id": TROUBLE if row.cause == "service" else NETWORKING,
                    "run_id": row.run_id, "review_id": row.review_id, "result_id": row.id, "exercise_id": None,
                    "score": row.score, "total": outage.TOTAL, "outcome": row.outcome}
        yield recorded, row.sequence, evidence


def delayed_history(db, owner, objectives, *, include_outage=False):
    """Keep the latest outcome and independent proof separately, without reading submitted YAML."""
    sources = [key for key, objective in followups.SOURCE_OBJECTIVES.items() if objective in objectives]
    query = (select(ExerciseResult.id, ExerciseResult.exercise_id, ExerciseResult.score, ExerciseResult.total,
                    ExerciseResult.checked_at, FollowupReview.id.label("review_id"),
                    FollowupReview.source_exercise_id, FollowupReview.outcome)
             .join_from(FollowupReview, ExerciseResult, FollowupReview.last_result_id == ExerciseResult.id)
             .where(FollowupReview.owner_id == owner, ExerciseResult.owner_id == owner, FollowupReview.status == "completed",
                    FollowupReview.source_exercise_id.in_(sources)))
    outcomes = [(row.checked_at, 0, manifest_evidence(row, objective=followups.SOURCE_OBJECTIVES[row.source_exercise_id],
                                                     review_id=row.review_id, outcome=row.outcome))
                for row in db.execute(query)]
    outage_results = list(outage_delayed_evidence(db, owner)) if include_outage else []
    outcomes.extend(outage_results)
    # On simultaneous checks, a repeat can only follow its first exposure.
    # Remaining ties use assignment sequence then stable result ID.
    outcomes.sort(key=lambda item: (item[0], item[2]["outcome"] != "first_unassisted", item[1], item[2]["result_id"]),
                  reverse=True)
    latest, independent = {}, {}
    for _, _, evidence in outcomes:
        objective = evidence["objective_id"]
        latest.setdefault(objective, evidence)
        if evidence["outcome"] == "first_unassisted":
            independent.setdefault(objective, evidence)
    # Preserve the original checkpoint handoff until an outage recheck is completed.
    mixed_review_times = {proof["result_id"]: recorded for recorded, _, proof in outcomes} if outage_results else {}
    return latest, independent, mixed_review_times


def describe_delayed(state, latest, independent, source, conclusion, *, include_regular=False):
    result = latest[source]
    score = f"{result['score']}/{result['total']}"
    practice = "repeat practice pass" if source in independent or result.get("run_id") else "practice pass"
    descriptions = {"first_unassisted": f"scored {score} on a fresh first pass without a hint",
                    "after_repair": f"scored {score} after a repair",
                    "hinted_repair": f"scored {score} after a repair with a requested hint",
                    "unassisted_repair": f"scored {score} after a repair without a requested hint",
                    "practice_pass": f"scored {score} on a {practice}"}
    activity = "outage recheck" if result.get("run_id") else "delayed review"
    reason = f"Your {OBJECTIVE_NAMES[source]} {activity} {descriptions[result['outcome']]}"
    evidence = [result]
    first = independent.get(source)
    if first and first["result_id"] != result["result_id"]:
        reason += f" following an earlier fresh first pass of {first['score']}/{first['total']} without a hint"
        evidence.append(first)
    if include_regular:
        evidence.extend(state["evidence"])
    state.update(reason=f"{reason}, {conclusion}", evidence=evidence)


@dataclass
class ObjectiveChoice:
    objective: str
    lesson: str
    failure: ExerciseResult | None
    latest_manifest: ExerciseResult | None
    quiz: Row | None
    pending: Row | None
    tier: int
    recency: float
    order: int

    first: dict | None
    credit: int

    def priority(self):
        if self.failure:
            return (0, self.order)
        return (1, self.credit, self.tier, self.recency, self.order)


def first_manifest_pass(db, owner, objective, tasks):
    """Credit only an actual first passing check, never a repair or a later repeat."""
    for task in tasks:
        if task == TRANSFER:
            continue  # The variation has its own exposure and freshness rules.
        query = (service_case.prior_results(owner, db.info["service_case"]).order_by(None)
                 if objective == TROUBLE else checks(owner, task))
        first = db.scalar(query.order_by(ExerciseResult.draft_revision).limit(1))
        if first and graded(first):
            return manifest_evidence(first, outcome="first_unassisted")
    return None


def dashboard_choices(db, owner, independent):
    objectives = {WORKLOADS: (*ORIGINALS, TRANSFER), NETWORKING: (NETWORK,)}
    fixture = db.info.get("service_case")
    if fixture:
        objectives[TROUBLE] = (service_case.ID,)
    choices = []
    for order, (objective, tasks) in enumerate(objectives.items()):
        lesson = OBJECTIVE_LESSONS[objective]
        rows = ([case_check(db, owner)] if objective == TROUBLE else [last_check(db, owner, task) for task in tasks])
        rows = [row for row in rows if row is not None]
        failure = min((row for row in rows if not graded(row)), key=lambda row: (-row.checked_at, row.exercise_id), default=None)
        last = max(rows, key=lambda row: (row.checked_at, row.id), default=None)
        quiz = latest_quiz(db, owner, lesson)
        pending = db.execute(select(Attempt.responses).where(Attempt.owner_id == owner, Attempt.lesson_id == lesson,
                             Attempt.status == "in_progress").order_by(Attempt.started_at.desc(), Attempt.id.desc()).limit(1)).first()
        started = False
        if objective == TROUBLE:
            progress = service_case.progress(db, owner, fixture)
            draft = db.get(ExerciseDraft, (owner, service_case.ID))
            started = bool((progress and progress.inspected) or (draft and draft.exercise_revision == fixture["revision"]))
        tier = 3 if last else 2 if quiz or pending or started else 1
        first = first_manifest_pass(db, owner, objective, tasks) if fixture and last else None
        credit = 2 if objective in independent or (objective == TROUBLE and first) else int(bool(first))
        choices.append(ObjectiveChoice(objective, lesson, failure, last, quiz, pending, tier,
                                       last.checked_at if last else 0, order, first, credit))
    return sorted(choices, key=lambda item: item.priority())


def dashboard_pick(db, owner, state):
    latest, independent, mixed_review_times = delayed_history(db, owner, OBJECTIVE_NAMES, include_outage=True)
    choices = dashboard_choices(db, owner, independent)
    choice, peers = choices[0], choices[1:]
    objective, lesson, name = choice.objective, choice.lesson, OBJECTIVE_NAMES[choice.objective]
    state["objective_id"] = objective
    state.pop("redirect", None)
    if choice.failure:
        if objective == TROUBLE:
            decide_case(db, owner, state, choice.failure)
        else:
            recommend_repair(db, owner, state, objective, choice.failure)
        return
    if choice.tier == 1 and all(peer.tier == 1 for peer in peers):
        subjects = "None of the three objectives has" if len(choices) == 3 else "Neither objective has"
        set_decision(state, "diagnostic", lesson, f"{subjects} a scored quiz or manifest check yet, so start with the configuration questions, which come first on a tie.")
    elif choice.tier == 2 and choice.pending:
        answered = sum(value is not None for value in choice.pending.responses.values())
        quiz_name = "Service selectors" if objective == TROUBLE else name
        set_decision(state, "diagnostic", lesson, f"Your unfinished {quiz_name} diagnostic has {answered} of 5 answers saved, so resume that practice.")
    elif choice.tier == 3:
        passing = choice.latest_manifest
        proof = manifest_evidence(passing)
        if objective == TROUBLE:
            reason = f"Your Service troubleshooting case scored {passing.score}/{passing.total} {CASE_OUTCOMES[proof['outcome']]}, so revisit the Service selectors questions."
        else:
            reason = (f"Your passing {name} manifest scored {passing.score}/{passing.total} on {date.fromtimestamp(choice.recency)}, "
                      f"so revisit its questions as the least recently checked objective with comparable independent evidence.")
        set_decision(state, "diagnostic", lesson, reason, proof)
    else:
        decide(db, owner, state)
    activities = {"diagnostic": f"revisit the {name} questions", "lesson": f"study the {name} lesson",
                  "original": "open the Service troubleshooting case" if objective == TROUBLE else f"try the {name} manifest",
                  "transfer": "try the configuration variation"}
    action = activities[state["action"]]
    stronger = [peer for peer in peers if peer.credit > choice.credit]
    stronger_objectives = {peer.objective for peer in stronger}
    source = next((key for key in latest if key in stronger_objectives and key in independent), None)
    if source:
        describe_delayed(state, latest, independent, source, f"so {action} to build independent practice on this objective.")
    elif latest and (objective in latest or not stronger):
        source = objective if objective in latest else next(iter(latest))
        regular = state["reason"]
        if latest[source].get("run_id") and choice.tier == 1:
            describe_delayed(state, latest, independent, source, f"so {action} to build independent practice.")
        else:
            describe_delayed(state, latest, independent, source, f"and {regular[0].lower()}{regular[1:]}", include_regular=True)
    elif stronger and (choice.tier == 1 or choice.tier == 2 and not choice.pending):
        peer = stronger[0]
        proof = peer.first
        if peer.objective == TROUBLE:
            current = manifest_evidence(peer.latest_manifest)
            reason = f"Your Service troubleshooting case scored {current['score']}/{current['total']} {CASE_OUTCOMES[current['outcome']]}"
            evidence = [current]
            if proof["result_id"] != current["result_id"]:
                reason += f" after an earlier first unassisted check of {proof['score']}/{proof['total']}"
                evidence.append(proof)
        else:
            reason = f"Your first unassisted {OBJECTIVE_NAMES[peer.objective]} manifest scored {proof['score']}/{proof['total']}"
            evidence = [proof]
        state.update(reason=f"{reason}, so {action} to build independent practice on this objective.", evidence=evidence)
    elif choice.tier == 1:
        peer = next((p for p in peers if p.latest_manifest or p.quiz), None)
        if peer:
            kind = "manifest" if peer.latest_manifest else "quiz"
            proof = manifest_evidence(peer.latest_manifest) if peer.latest_manifest else quiz_evidence(peer.quiz, peer.objective)
            subject = "Service selectors" if peer.objective == TROUBLE and kind == "quiz" else OBJECTIVE_NAMES[peer.objective]
            state.update(reason=f"Your {subject} {kind} scored {proof['score']}/{proof['total']} and you have no scored {name} check yet, so {action}.", evidence=[proof])
    if source:
        return mixed_review_times.get(latest[source]["result_id"])



def latest_checkpoint(db, owner, scope):
    """Sessions use frozen findings. Assignment sequence and draft revision are owner-serialized."""
    if scope not in (DASHBOARD, NETWORKING, TROUBLE):
        return None
    cause = OutageRun.content["answer"]["diagnosis"].as_string()
    query = (select(OutageRun.id.label("run_id"), cause.label("cause"),
                    OutageRun.content["answer"]["snapshot"].as_string().label("supporting_snapshot"),
                    OutageCheckedResult.id, OutageCheckedResult.score, OutageCheckedResult.outcome,
                    OutageCheckedResult.snapshot["checked_at"].as_float().label("checked_at"),
                    OutageCheckedResult.snapshot["feedback"].label("feedback"),
                    OutageCheckedResult.snapshot["recommendation"].as_string().label("recommendation"))
             .join_from(OutageRun, OutageCheckedResult).where(OutageRun.owner_id == owner, outage.standalone_run()))
    if scope != DASHBOARD:
        query = query.where(cause == ("service" if scope == TROUBLE else "policy"))
    return db.execute(query.order_by(OutageRun.sequence.desc(), OutageCheckedResult.draft_revision.desc()).limit(1)).first()


def checkpoint_evidence(row):
    return {"kind": "checkpoint", "objective_id": TROUBLE if row.cause == "service" else NETWORKING,
            "run_id": row.run_id, "result_id": row.id, "exercise_id": None, "review_id": None,
            "score": row.score, "total": len(row.feedback), "outcome": "failed" if row.outcome == "miss" else row.outcome}


def checkpoint_repair(state, row):
    evidence = checkpoint_evidence(row)
    failed = {item["id"] for item in row.feedback if not item["passed"]}
    finding = next(key for key in ("diagnosis", "evidence", "repair") if key in failed)
    evidence["finding"] = finding
    if finding == "diagnosis":
        evidence["snapshot_id"] = "endpointslice"
        next_step = "missed the diagnosis, so compare the ready endpoint targets with the intended API Pods"
    elif finding == "evidence":
        evidence["snapshot_id"] = row.supporting_snapshot
        snapshot = {"policy": "NetworkPolicy", "endpointslice": "EndpointSlice"}[row.supporting_snapshot]
        next_step = f"lacked a supporting observation, so inspect the {snapshot} snapshot in this checkpoint"
    else:
        # The exact saved result includes every sentence of the grader's feedback.
        instruction = row.recommendation.split(". ", 1)[0].rstrip(".")
        next_step = f"missed the repair, so reopen this draft to {instruction[0].lower()}{instruction[1:]}"
    state["objective_id"] = evidence["objective_id"]
    set_decision(state, "checkpoint", row.run_id,
                 f"Your outage checkpoint scored {row.score}/{evidence['total']} and {next_step}.", evidence)


def select_regular(db, owner, state):
    row = latest_checkpoint(db, owner, state.get("scope")) if not state.get("legacy_progression") else None
    if row and row.outcome == "miss":
        checkpoint_repair(state, row)
        return
    review_time = select_objective_activity(db, owner, state)
    if row and review_time is not None and (row.checked_at is None or row.checked_at <= review_time):
        return
    if row and state["action"] != "repair" and not state.get("redirect"):
        objective = state["objective_id"]
        name = OBJECTIVE_NAMES[objective]
        if state["action"] == "complete":
            set_decision(state, "diagnostic", OBJECTIVE_LESSONS[objective], "")
        activity = {"diagnostic": f"practice the {name} questions", "lesson": f"review the {name} lesson",
                    "original": f"try the {name} exercise", "transfer": "try the configuration variation"}[state["action"]]
        evidence = checkpoint_evidence(row)
        state.update(reason=f"Your outage checkpoint scored {row.score}/{evidence['total']} {CASE_OUTCOMES[row.outcome]}, so {activity}.",
                     evidence=[evidence, *state["evidence"]])


def select_objective_activity(db, owner, state):
    if state.get("scope") == DASHBOARD:
        return dashboard_pick(db, owner, state)
    objective = state.get("objective_id", WORKLOADS)
    if objective == WORKLOADS and not state.get("legacy_progression"):
        rows = [row for task in (*ORIGINALS, TRANSFER) if (row := last_check(db, owner, task)) and not graded(row)]
        if rows:
            failed = min(rows, key=lambda row: (-row.checked_at, row.exercise_id))
            recommend_repair(db, owner, state, WORKLOADS, failed)
            return
    decide(db, owner, state)
    if not state.get("legacy_progression") and state["action"] != "repair" and not state.get("redirect"):
        latest, independent, _ = delayed_history(db, owner, [objective])
        if objective in latest:
            name = OBJECTIVE_NAMES[objective]
            # Once the original task and delayed review are passed, offer scoped
            # practice even if the earlier single-session progression was complete.
            if state["action"] == "complete":
                set_decision(state, "diagnostic", OBJECTIVE_LESSONS[objective], "")
                describe_delayed(state, latest, independent, objective, f"so revisit the {name} questions.")
            else:
                regular = state["reason"]
                describe_delayed(state, latest, independent, objective, f"and {regular[0].lower()}{regular[1:]}",
                                 include_regular=True)


def refresh_candidate(db, owner, state):
    state.pop("activity_candidate", None)
    if (state.get("due_review") or state.get("legacy_progression") or "scope" not in state
            or (state["scope"] == TROUBLE and not db.info.get("service_case"))):
        return
    proposal = deepcopy(state)
    proposal.pop("redirect", None)
    select_regular(db, owner, proposal)
    before, after = state.get("evidence", []), proposal.get("evidence", [])
    new_checkpoint = bool(after and after[0]["kind"] == "checkpoint" and after[:1] != before[:1])
    changed_recheck = state["scope"] == DASHBOARD and before != after and any(
        proof["kind"] == "delayed_review" and proof.get("run_id") for proof in [*before, *after]
    )
    if (state["scope"] != DASHBOARD and not new_checkpoint and proposal["action"] not in ("repair", "checkpoint")
            and state["action"] not in ("complete", "checkpoint")):
        return
    if (state["objective_id"] == TROUBLE and state["action"] == proposal["action"] == "repair"
            and state["evidence"] == proposal["evidence"]):
        state["hint"] = proposal["hint"]
    changed = any(proposal[key] != state[key] for key in ("objective_id", "target_id", "action"))
    if changed or new_checkpoint or changed_recheck:
        state["activity_candidate"] = {key: proposal[key] for key in ("objective_id", "action", "target_id", "reason", "evidence")}


def persist(session, state):
    if state != session.state:
        session.state = state
        session.revision += 1


def due_summary(db, row):
    if isinstance(row, OutageReview):
        return outage_reviews.due_summary(db, row)
    objective = followups.SOURCE_OBJECTIVES[row.source_exercise_id]
    reason = f"For the review scheduled for {row.scheduled_date}, {row.reason[0].lower()}{row.reason[1:]}"
    if row.status == "needs_repair":
        result = db.scalar(checks(row.owner_id, followups.PREFIX + row.id).where(ExerciseResult.id == row.last_result_id))
        finding, _ = requirement(result, exercise_id=row.source_exercise_id)
        reason = (f"Your {OBJECTIVE_NAMES[objective]} delayed review scheduled for {row.scheduled_date} scored "
                  f"{result.score}/{result.total} and flagged the {finding}, so reopen that review draft.")
        evidence = manifest_evidence(result, objective=objective, review_id=row.id, outcome="failed")
    else:
        result = db.scalar(checks(row.owner_id, row.source_exercise_id).where(ExerciseResult.id == row.id))
        evidence = manifest_evidence(result, outcome="after_repair")
    return {"id": row.id, "objective_id": objective, "scheduled_date": row.scheduled_date, "status": row.status,
            "revision": row.revision, "reason": reason, "recommendation": row.recommendation, "evidence": [evidence]}


def has_unfinished_activity(db, owner, state):
    target = state["target_id"]
    if state["action"] == "checkpoint":
        return True  # Its exact run and missed result are the underlying unfinished work.
    if state["action"] == "diagnostic":
        return db.scalar(select(Attempt.id).where(Attempt.owner_id == owner, Attempt.lesson_id == target,
                                                  Attempt.status == "in_progress").limit(1)) is not None
    if state["action"] in ("original", "repair", "transfer"):
        draft = db.get(ExerciseDraft, (owner, target))
        checked = last_check(db, owner, target) if draft else None
        return draft is not None and (checked is None or draft.revision > checked.draft_revision)
    return False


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
    if not selected and scope == DASHBOARD and selected_id:
        delayed = db.get(OutageReview, selected_id)
        if delayed and delayed.owner_id == owner:
            selected = delayed
    if selected and selected.status == "completed":
        location = ({"kind": "outage", "run_id": selected.run_id, "objective_id": selected.objective_id}
                    if isinstance(selected, OutageReview) else {"objective_id": followups.SOURCE_OBJECTIVES[selected.source_exercise_id]})
        state["last_review"] = {"id": selected.id, **location,
                                "result_id": selected.last_result_id, "outcome": selected.outcome}
        if state.get("review_first") or state["action"] == "complete":
            select_regular(db, owner, state)
            state.pop("activity_candidate", None)
    if selected and (not followups.available(selected, day) or selected.id in deferred):
        selected = None

    def earliest(model, *filters):
        candidates = select(model).where(model.owner_id == owner, model.status.in_(("scheduled", "needs_repair")),
                                         model.scheduled_date <= day, *filters)
        if deferred:
            candidates = candidates.where(model.id.not_in(deferred))
        return db.scalar(candidates.order_by(model.scheduled_date, model.id).limit(1))

    oldest = earliest(FollowupReview, FollowupReview.source_exercise_id.in_(eligible_sources)) if eligible_sources else None
    if scope == DASHBOARD:
        delayed = earliest(OutageReview)
        if delayed and (not oldest or (delayed.scheduled_date, delayed.id) < (oldest.scheduled_date, oldest.id)):
            oldest = delayed

    if not selected and (prioritize or selected_id or state["action"] == "complete"):
        selected = oldest
    for key in ("selected_review", "due_review", "switch_candidate"):
        state.pop(key, None)
    if selected:
        if prioritize and not has_unfinished_activity(db, owner, state):
            state["review_first"] = True
        state["selected_review"] = selected.id
        state["due_review"] = due_summary(db, selected)
        if oldest and oldest.id != selected.id:
            state["switch_candidate"] = due_summary(db, oldest)
    elif oldest:
        state["due_review"] = due_summary(db, oldest)
    if not selected:
        state.pop("review_first", None)


def sync_reviews(db, session, day, review_sources):
    if session and session.status == "active":
        state = deepcopy(session.state)
        had_due = bool(state.get("due_review"))
        choose_review(db, session.owner_id, state, day, review_sources)
        if state.get("due_review"):
            state.pop("activity_candidate", None)
        elif had_due:
            refresh_candidate(db, session.owner_id, state)
        persist(session, state)


def sync_all_reviews(db, owner, day, review_sources):
    for session in active_sessions(db, owner):
        sync_reviews(db, session, day, review_sources)
        refresh(db, session)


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
    state = {"scope": scope, "objective_id": WORKLOADS if scope == DASHBOARD else scope,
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
            lesson = OBJECTIVE_LESSONS[objective]
            state["redirect"] = {"action": "diagnostic", "marker": redirect_marker(db, session.owner_id, "diagnostic", objective)}
            set_decision(state, "diagnostic", lesson, "You chose to leave the due review for another session and revisit the practice questions.")
    elif payload.command == "hint":
        if state.get("selected_review") or state["action"] != "repair":
            raise ValueError("A repair hint is available only while repairing the original draft.")
        if state.get("hint"):
            return
        if objective == TROUBLE:
            exercise = db.info.get("service_case")
            if not exercise or not state.get("evidence"):
                raise ValueError("Reopen the Service case to request its hint.")
            result_id = state["evidence"][0]["result_id"]
            progress = service_case.progress(db, session.owner_id, exercise, create=True)
            hint = service_case.record_hint(db, progress, exercise, result_id)
        else:
            focus = state["network_focus" if objective == NETWORKING else "repair_focus"]
            result_id = focus["result_id"]
            result = db.get(ExerciseResult, result_id)
            if result is None or result.enrollment_id != session.enrollment_id:
                raise ValueError("The saved repair result is unavailable.")
            _, hint = requirement(result)
            focus["hinted"] = True
        state["hints"].append({"result_id": result_id, "exercise": state["target_id"], "shown_at": timestamp, "text": hint})
        state["hint"] = hint
    else:
        selected = state.pop("selected_review", None)
        if selected:
            state.setdefault("deferred_reviews", []).append(selected)
        action = payload.target
        if selected:
            objective = state["due_review"].get("objective_id", WORKLOADS)
            state["objective_id"] = objective
        state["redirect"] = {"action": action, "marker": redirect_marker(db, session.owner_id, action, objective)}
        if objective == TROUBLE:
            target = service_case.ID if action == "original" else SERVICE_LESSON
            label = {"diagnostic": "the Service selectors questions", "lesson": "the Service selectors lesson", "original": "the Service case"}[action]
        elif objective == NETWORKING:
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
    if target_id not in (*OBJECTIVE_LESSONS.values(), *ORIGINALS, TRANSFER, NETWORK, service_case.ID):
        return
    sessions = active_sessions(db, owner)
    if target_id in (NETWORK, service_case.ID) and target_id in review_sources and result and graded(result):
        prior = checks(owner, target_id).where(ExerciseResult.draft_revision < result.draft_revision)
        if target_id == service_case.ID:
            prior = prior.where(ExerciseResult.exercise_revision == result.exercise_revision)
        previous = db.scalar(prior.order_by(ExerciseResult.draft_revision.desc()).limit(1))
        if previous and not graded(previous):
            active_repairs = [session.state for session in sessions if session.state["action"] == "repair"
                              and session.state["target_id"] == target_id and not session.state.get("selected_review")]
            if target_id == service_case.ID:
                hinted = result.snapshot["case"]["outcome"] == "hinted_repair"
                coached = any(e["result_id"] == previous.id for state in active_repairs for e in state.get("evidence", []))
            else:
                hinted = repair_was_hinted(db, owner, result)
                coached = any(state.get("network_focus", {}).get("result_id") == previous.id for state in active_repairs)
            if hinted or coached:
                finding, _ = requirement(previous)
                followups.offer(db, result, hinted, finding)
    for session in sessions:
        state = deepcopy(session.state)
        target_objective = TROUBLE if target_id in (SERVICE_LESSON, service_case.ID) else (
            NETWORKING if target_id in (NET_LESSON, NETWORK) else WORKLOADS)
        relevant = target_objective == state.get("objective_id", WORKLOADS)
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
                if target_objective == TROUBLE:
                    decide_case(db, owner, state, result)
                else:
                    recommend_repair(db, owner, state, state["objective_id"], result)
            else:
                decide(db, owner, state)
            if state["action"] == "complete" and state.get("scope") == DASHBOARD:
                dashboard_pick(db, owner, state)
        refresh_candidate(db, owner, state)
        persist(session, state)


def checkpoint_checked(db, owner, run_id):
    """A new check finishes the selected checkpoint step. Keep other activities pinned."""
    for session in active_sessions(db, owner):
        state = deepcopy(session.state)
        if state["action"] == "checkpoint" and state["target_id"] == run_id:
            select_regular(db, owner, state)
        refresh_candidate(db, owner, state)
        persist(session, state)
