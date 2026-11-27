"""Optional practice links between one timed isolation miss and explicitly checked local manifests."""
from sqlalchemy import select
from sqlalchemy.orm import defer

from . import coach, live_lab, practical_coach
from .models import ExerciseDraft, ExerciseResult, PolicyPracticeCheck, PolicyPracticeLink
from .objective_live import checked_miss, first_resolving_submission, requirement_observation
from .timed_reference import historical_reference


def _unavailable():
    return live_lab.LiveLabError(404, "policy_miss_not_found", "This timed worker-isolation miss could not be found.")


def source_record(db, owner, run_id, event_id):
    row = checked_miss(db, owner, run_id, event_id, "policy")
    if row is None:
        raise _unavailable()
    return row


def _observation(fields):
    measured = requirement_observation("policy", fields)
    verified, denied = measured["api_listeners_verified"], measured["worker_denied_count"]
    if measured["worker_denied"] is False and verified and denied is not None and 0 <= denied < verified:
        return f"The worker reached {verified - denied} of {verified} healthy API listeners on TCP 8080."
    return "The timed submission missed worker isolation. Detailed listener observations are unavailable."


def view(db, owner, run_id, event_id, summary, *, accept_at=None):
    exam, number, fields = source_record(db, owner, run_id, event_id)
    link = db.get(PolicyPracticeLink, event_id)
    if link is None and accept_at is not None:
        link = PolicyPracticeLink(source_event_id=event_id, accepted_at=accept_at)
        db.add(link)
        db.flush()
    results = db.execute(select(ExerciseResult, PolicyPracticeCheck.reused_result)
                         .join(PolicyPracticeCheck, PolicyPracticeCheck.result_id == ExerciseResult.id)
                         .where(PolicyPracticeCheck.source_event_id == event_id, ExerciseResult.enrollment_id == owner,
                                ExerciseResult.exercise_id == coach.NETWORK)
                         .options(defer(ExerciseResult.snapshot))
                         .order_by(ExerciseResult.draft_revision, ExerciseResult.id))
    resolution = first_resolving_submission(db, owner, number, "policy")
    return dict(source=historical_reference(exam), observation=_observation(fields), accepted=link is not None,
                exercise_id=coach.NETWORK, results=[{**summary(result), "reused_result": reused} for result, reused in results],
                resolving_result=historical_reference(resolution) if resolution else None,
                unfinished=practical_coach.unfinished_work(db, owner))


def require_accepted(db, owner, exercise_id, source):
    if exercise_id != coach.NETWORK:
        raise _unavailable()
    source_record(db, owner, source.run_id, source.event_id)
    if db.get(PolicyPracticeLink, source.event_id) is None:
        raise live_lab.LiveLabError(409, "policy_practice_not_accepted", "Open the timed miss and choose this practice first.")


def attach(db, source, result, *, reused, at, current_revision):
    if db.get(PolicyPracticeCheck, (source.event_id, result.id)) is not None:
        return
    if reused:
        draft = db.get(ExerciseDraft, (result.enrollment_id, result.exercise_id))
        if (draft is None or draft.revision != result.draft_revision or draft.exercise_revision != result.exercise_revision
                or current_revision != result.exercise_revision):
            raise live_lab.LiveLabError(409, "draft_changed", "Reopen the current saved draft before linking a manifest check.")
    db.add(PolicyPracticeCheck(source_event_id=source.event_id, result_id=result.id, reused_result=reused, linked_at=at))
