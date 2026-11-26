"""Objective attribution from saved static and supplied-snapshot checks."""
from collections import defaultdict

from sqlalchemy import select

from . import coach, followups, service_case
from .evidence_item import item, labels, link, route
from .models import (CoachSession, ExerciseResult, FollowupReview, NotePractice, NotePracticeResult,
                     OutageCheckedResult, OutageReview, OutageRun, PolicyConnectionComparison, ServiceCaseProgress)


def attach_repairs(rows, stream):
    """Resolve only earlier misses from this same workspace with an actual subsequent pass."""
    unresolved = []
    for row in rows:
        if row["finding"] == "miss":
            unresolved.append(row)
        elif row["finding"] == "met" and row["href"]:
            for miss in unresolved:
                miss["resolved_by"] = link("Open resolving check", row["href"])
            unresolved.clear()
    stream.extend(rows)


def hinted_misses(db, owner, source):
    ids = set()
    if source == coach.NETWORK:
        ids.update(db.scalars(select(PolicyConnectionComparison.repair_miss_id)
                   .join(ExerciseResult, ExerciseResult.id == PolicyConnectionComparison.result_id)
                   .where(ExerciseResult.owner_id == owner, PolicyConnectionComparison.repair_miss_id.is_not(None))))
        histories = db.scalars(select(CoachSession.state["hints"]).where(CoachSession.owner_id == owner))
    else:
        histories = db.scalars(select(ServiceCaseProgress.hints).where(ServiceCaseProgress.owner_id == owner))
    for history in histories:
        for hint in history or []:
            ids.add(hint.get("result_id"))
            if hint.get("used_during_repair"):
                ids.add(hint["used_during_repair"])
    return ids


def exercise_items(db, owner, objective, published):
    source = coach.NETWORK if objective == coach.NETWORKING else service_case.ID
    reviews = {followups.PREFIX + row.id: row for row in db.scalars(select(FollowupReview).where(
        FollowupReview.owner_id == owner, FollowupReview.source_exercise_id == source))}
    case = ExerciseResult.snapshot["case"]
    checks = db.execute(select(ExerciseResult.id, ExerciseResult.exercise_id, ExerciseResult.title,
            ExerciseResult.checked_at, ExerciseResult.draft_revision, ExerciseResult.exercise_revision,
            ExerciseResult.grader_revision, ExerciseResult.score, ExerciseResult.total,
            ExerciseResult.snapshot["feedback"].label("feedback"), case["outcome"].as_string().label("case_outcome"),
            case["fixture_revision"].as_integer().label("fixture"), case["hints"].label("hints"))
        .where(ExerciseResult.owner_id == owner, ExerciseResult.exercise_id.in_([source, *reviews]))
        .order_by(ExerciseResult.exercise_id, ExerciseResult.draft_revision))
    prior = defaultdict(list)
    assisted_ids = hinted_misses(db, owner, source)
    pending_help = set()
    for check in checks:
        review = reviews.get(check.exercise_id)
        history = prior[check.exercise_id]
        passed = check.score == check.total
        outcome = check.case_outcome or "miss"
        if passed and not check.case_outcome:
            if review:
                outcome = review.outcome if review.last_result_id == check.id else "pass"
            else:
                outcome = coach.network_pass_outcome(
                    bool(history), bool(history and history[-1]["finding"] == "met"), check.exercise_id in pending_help)
        label, assistance, exposure = labels(outcome)
        if not passed and check.id in assisted_ids:
            assistance = "Help requested for this miss"
            pending_help.add(check.exercise_id)
        elif check.hints and not assistance:
            assistance = "Hint recorded"
        if passed:
            pending_help.discard(check.exercise_id)
        missed = [f["id"] for f in check.feedback or [] if not f["passed"]]
        checked = f"Manifest checked against {check.total} requirements, with {check.score} met."
        versions = [f"Exercise v{check.exercise_revision}", f"Grader v{check.grader_revision}", f"Draft v{check.draft_revision}"]
        if check.fixture:
            versions.append(f"Snapshot v{check.fixture}")
            checked = f"Supplied Service snapshots and static repair checked, with {check.score}/{check.total} requirements met."
        if missed:
            checked += " Missed " + ", ".join(missed) + "."
        href = route("coach-review", review.id, "result", check.id) if review else route("exercise", source, check.id)
        related = [link("Original repaired check", route("exercise", source, review.id))] if review and source in published else []
        history.append(item("exercise:" + check.id, "snapshot" if check.fixture else "manifest",
                            check.title, label, checked, at=check.checked_at, href=href if source in published else None,
                            finding="met" if passed else "miss", assistance=assistance, exposure=exposure,
                            versions=versions, related=related))
    results = []
    for history in prior.values():
        attach_repairs(history, results)
    return results


def checkpoint_items(db, owner, objective):
    cause = "service" if objective == coach.TROUBLE else "policy"
    snapshot = OutageCheckedResult.snapshot
    query = (select(OutageRun.id.label("run_id"), OutageRun.case_revision, OutageRun.hints, OutageRun.status,
                    OutageRun.content["answer"]["diagnosis"].as_string().label("cause"),
                    OutageCheckedResult.id, OutageCheckedResult.draft_revision, OutageCheckedResult.score,
                    OutageCheckedResult.outcome, snapshot["checked_at"].as_float().label("checked"),
                    snapshot["grader_revision"].as_integer().label("grader"), snapshot["hints"].label("used"),
                    snapshot["feedback"].label("feedback"), OutageReview.id.label("review"),
                    OutageReview.source_run_id, OutageReview.source_miss_id)
             .join_from(OutageRun, OutageCheckedResult, OutageRun.id == OutageCheckedResult.run_id)
             .outerjoin(OutageReview, (OutageReview.run_id == OutageRun.id) & (OutageReview.owner_id == owner))
             .where(OutageRun.owner_id == owner)
             .order_by(OutageRun.sequence, OutageCheckedResult.draft_revision))
    runs = defaultdict(list)
    for row in db.execute(query):
        # An active incident is neutral until the learner demonstrates its diagnosis.
        # An unresolved diagnosis appears under both mapped objectives with the same result identity.
        diagnosed = any(f["id"] == "diagnosis" and f["passed"] for f in row.feedback or [])
        if row.cause != cause and (diagnosed or row.status == "completed"):
            continue
        name, assistance, exposure = labels(row.outcome)
        if any(h["result_id"] == row.id for h in row.hints):
            assistance = "Hint requested for this miss"
        elif row.used and not assistance:
            assistance = "Hint used"
        details = ", ".join(f"{f['id']} {'met' if f['passed'] else 'missed'}" for f in row.feedback or [])
        related = []
        if row.review:
            related = [link("Original missed checkpoint", route("checkpoint", row.source_run_id, "result", row.source_miss_id)),
                       link("Original repaired checkpoint", route("checkpoint", row.source_run_id, "result", row.review))]
        versions = [f"Fixture v{row.case_revision}", f"Draft v{row.draft_revision}"]
        if row.grader:
            versions.append(f"Grader v{row.grader}")
        runs[row.run_id].append(item("checkpoint:" + row.id, "snapshot",
            "Diagnose the outage recheck" if row.review else "Diagnose the outage", name,
            f"Supplied snapshot diagnosis and manifest checked ({row.score}/3): {details}.",
            at=row.checked, href=route("checkpoint", row.run_id, "result", row.id), assistance=assistance,
            exposure=exposure, versions=versions, related=related, finding="miss" if row.outcome == "miss" else "met"))
    results = []
    for history in runs.values():
        attach_repairs(history, results)
    return results


def note_items(db, owner):
    rows = db.execute(select(NotePractice.id.label("practice"), NotePractice.source_result_id, NotePractice.fixture_revision,
                      NotePracticeResult.id, NotePracticeResult.checked_at, NotePracticeResult.submitted_revision,
                      NotePracticeResult.snapshot["outcome"].as_string().label("outcome"))
                      .join_from(NotePractice, NotePracticeResult, NotePracticeResult.practice_id == NotePractice.id)
                      .join(ExerciseResult, ExerciseResult.id == NotePractice.source_result_id)
                      .where(NotePractice.owner_id == owner, ExerciseResult.owner_id == owner,
                             ExerciseResult.exercise_id == service_case.ID)
                      .order_by(NotePractice.id, NotePracticeResult.submitted_revision))
    practice = defaultdict(list)
    for row in rows:
        name, assistance, exposure = labels(row.outcome)
        correct = row.outcome != "incorrect"
        practice[row.practice].append(item("prediction:" + row.id, "snapshot", "Pod selection prediction", name,
            "The predicted Pod set matched the supplied snapshot." if correct else
            "The predicted Pod set differed from the supplied snapshot.", at=row.checked_at,
            href=route("note-practice", row.practice, "result", row.id), finding="met" if correct else "miss",
            exposure=exposure, assistance=assistance, versions=[f"Fixture v{row.fixture_revision}", f"Prediction v{row.submitted_revision}"],
            related=[link("Source selector result", route("exercise", service_case.ID, row.source_result_id))]))
    results = []
    for history in practice.values():
        attach_repairs(history, results)
    return results
