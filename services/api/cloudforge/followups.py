"""Owner-scoped retention reviews with an independent workspace per repaired result."""
from datetime import date, timedelta

from sqlalchemy import select

from . import service_case
from .exercise_registry import FOLLOWUP_ID, NETWORK_FOLLOWUP_ID
from .models import CoachSession, ExerciseResult, FollowupReview, OutageReview, ServiceCaseProgress

TEMPLATE = FOLLOWUP_ID
TEMPLATES = {"workloads-02": FOLLOWUP_ID, "networking-02": NETWORK_FOLLOWUP_ID,
             "troubleshooting-05": service_case.FOLLOWUP_ID}
SOURCE_OBJECTIVES = {
    "cka-secret-deployment": "workloads-02",
    "cka-configmap-deployment": "workloads-02",
    "cka-network-policy-ingress": "networking-02",
    service_case.ID: "troubleshooting-05",
}
PREFIX = "cka-followup-"


def today(timestamp):
    return date.fromtimestamp(timestamp).isoformat()


def offer_fields(result, assisted, failed_requirement=None):
    task = "Secret" if result.exercise_id == "cka-secret-deployment" else "ConfigMap"
    help_used = " with a coach hint" if assisted else " without requesting a coach hint"
    reason = f"Your repaired {task} manifest met {result.score}/{result.total} requirements{help_used}, so revisit the reference on a different task."
    if result.exercise_id == service_case.ID:
        reason = (f"Your Service repair fixed the {failed_requirement} and met {result.score}/{result.total} requirements"
                  f"{help_used}, so investigate a different routing incident.")
    elif failed_requirement is not None:
        reason = (f"You repaired the {failed_requirement} on your NetworkPolicy and met {result.score}/{result.total} "
                  f"requirements{help_used}, so check a different ingress policy.")
    return dict(id=result.id, enrollment_id=result.enrollment_id, repaired_on=today(result.checked_at),
                reason=reason,
                status="offered", revision=1)


def offer(db, result, assisted, failed_requirement=None):
    if db.get(FollowupReview, result.id) is None:
        db.add(FollowupReview(**offer_fields(result, assisted, failed_requirement)))


def migrate_offers(connection):
    # An owner can carry the same repair into multiple coach sessions.
    seen = set()
    sessions = connection.execute(select(CoachSession.owner_id, CoachSession.state)
                                  .order_by(CoachSession.started_at, CoachSession.id))
    for owner, state in sessions:
        result_id = state.get("repair_result_id")
        if not result_id or result_id in seen:
            continue
        result = connection.execute(select(ExerciseResult.id, ExerciseResult.enrollment_id, ExerciseResult.exercise_id,
                                           ExerciseResult.checked_at, ExerciseResult.score, ExerciseResult.total)
                                    .where(ExerciseResult.owner_id == owner, ExerciseResult.id == result_id)).first()
        if result and SOURCE_OBJECTIVES.get(result.exercise_id) == "workloads-02" and result.score == result.total:
            connection.execute(FollowupReview.__table__.insert(),
                               offer_fields(result, state.get("repair_outcome") == "assisted"))
            seen.add(result_id)


def suggested(row, day):
    return max(day, (date.fromisoformat(row.repaired_on) + timedelta(days=3)).isoformat())


def available(row, day):
    return row.status in ("scheduled", "needs_repair") and row.scheduled_date <= day


def view(row, day):
    if isinstance(row, OutageReview):
        location = {"kind": "outage", "objective_id": row.objective_id, "exercise_id": None, "run_id": row.run_id,
                    "source_run_id": row.source_run_id, "source_miss_id": row.source_miss_id}
    else:
        location = {"objective_id": SOURCE_OBJECTIVES[row.source_exercise_id], "exercise_id": PREFIX + row.id}
    return {**location, "id": row.id, "revision": row.revision, "status": row.status, "reason": row.reason,
            "suggested_date": suggested(row, day), "scheduled_date": row.scheduled_date,
            "available": available(row, day),
            "first_result_id": row.first_result_id, "last_result_id": row.last_result_id,
            "outcome": row.outcome, "recommendation": row.recommendation}


def command(row, payload, day):
    # A replay can arrive days later, after the suggested date has changed.
    if (payload.command == "accept" and row.status in ("scheduled", "needs_repair", "completed")
            and payload.scheduled_date in (None, row.scheduled_date)):
        return
    chosen = payload.scheduled_date or suggested(row, day)
    if payload.command == "skip" and row.status == "skipped":
        return
    if row.status in ("scheduled", "needs_repair") and payload.command != "skip" and row.scheduled_date == chosen:
        return
    if row.revision != payload.revision:
        raise ValueError("The review changed. Reopen it before editing.")
    if payload.command == "skip":
        if row.status not in ("offered", "scheduled"):
            raise ValueError("This review has already been checked.")
        row.status = "skipped"
        row.scheduled_date = None
    else:
        expected = ("offered",) if payload.command == "accept" else ("scheduled", "needs_repair")
        if row.status not in expected:
            raise ValueError("This review can no longer be scheduled that way.")
        if chosen < day:
            raise ValueError("Choose today or a later date.")
        if row.status == "offered":
            row.status = "scheduled"
        row.scheduled_date = chosen
    row.revision += 1


def expose(row, day, *, read_only):
    if row.status == "completed" and read_only:
        return
    if not available(row, day):
        raise ValueError("This review opens on its scheduled date and closes when completed.")
    if row.opened_on is None:
        row.opened_on = day


def record_check(db, row, result):
    from .coach import requirement
    previous = row.first_result_id
    if not previous:
        row.first_result_id = result.id
    row.last_result_id = result.id
    row.revision += 1
    if result.score < result.total:
        row.status = "needs_repair"
        finding, action = requirement(result, exercise_id=row.source_exercise_id)
        row.recommendation = f"Your check met {result.score}/{result.total} requirements and flagged the {finding}. {action}"
        return
    row.status = "completed"
    row.recommendation = None
    if "case" in result.snapshot:
        row.outcome = result.snapshot["case"]["outcome"]
        return
    if previous:
        row.outcome = "after_repair"
        return
    row.outcome = "first_unassisted" if fresh_task(db, row) else "practice_pass"


def fresh_task(db, row):
    # A second invitation reuses the same authored task. Any other encounter
    # prevents a fresh attribution, even if it involved reading without submitting.
    objective = SOURCE_OBJECTIVES[row.source_exercise_id]
    same_template_sources = [source for source, group in SOURCE_OBJECTIVES.items() if group == objective]
    other_exposure = db.scalar(select(FollowupReview.id).where(
        FollowupReview.owner_id == row.owner_id, FollowupReview.id != row.id,
        FollowupReview.opened_on.is_not(None), FollowupReview.source_exercise_id.in_(same_template_sources)).limit(1))
    return not other_exposure and row.opened_on >= row.scheduled_date and row.opened_on > row.repaired_on


def service_pass(db, review):
    if not review.first_result_id:
        return "first_unassisted" if fresh_task(db, review) else "practice_pass"
    # This review can only have misses before its one completing pass. Its own
    # requested hints stay attributable across published fixture revisions.
    histories = db.scalars(select(ServiceCaseProgress.hints).where(
        ServiceCaseProgress.owner_id == review.owner_id, ServiceCaseProgress.exercise_id == PREFIX + review.id))
    return "hinted_repair" if any(histories) else "unassisted_repair"
