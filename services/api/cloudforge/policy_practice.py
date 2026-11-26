"""Optional practice links between one timed isolation miss and explicitly checked local manifests."""
import math
from typing import get_args

from sqlalchemy import select
from sqlalchemy.orm import defer

from . import coach, live_lab, practical_coach
from .models import ExerciseDraft, ExerciseResult, LiveLabEvent, LiveLabRun, LivePractical, PolicyPracticeCheck, PolicyPracticeLink
from .objective_live import bounded_int, checked_timed_query, original_resolutions, requirement_observation, requirement_status
from .schemas import PracticalOutcome


def _unavailable():
    return live_lab.LiveLabError(404, "policy_miss_not_found", "This timed worker-isolation miss could not be found.")


def source_record(db, owner, run_id, event_id):
    if not live_lab.canonical_uid(run_id) or not live_lab.canonical_uid(event_id):
        raise _unavailable()
    row = db.execute(checked_timed_query(owner, LivePractical, LiveLabRun.number, LiveLabEvent.fields)
                     .where(LiveLabRun.id == run_id, LiveLabEvent.id == event_id)).one_or_none()
    if row is None:
        raise _unavailable()
    exam, number, fields = row
    if (requirement_status(exam.result, "policy") is not False or exam.result.get("event_id") != event_id):
        raise _unavailable()
    return exam, number, fields


def _reference(exam):
    result = exam.result
    hint = exam.hint_at
    assisted = False
    if hint is not None:
        assisted = True if type(hint) in (int, float) and math.isfinite(hint) and hint > 0 else None
    return dict(run_id=exam.run_id, event_id=result["event_id"],
                variant=exam.variant if exam.variant in ("harbor", "orchard") else None,
                attempt_number=bounded_int(exam.attempt_number, 1, 2**31-1), assisted=assisted,
                outcome=result.get("outcome") if result.get("outcome") in get_args(PracticalOutcome) else None,
                score=bounded_int(result.get("score"), 0, 3), total=bounded_int(result.get("total"), 3, 3),
                prior_exposure=None)


def _observation(fields):
    measured = requirement_observation("policy", fields)
    verified, denied = measured["api_listeners_verified"], measured["worker_denied_count"]
    if measured["worker_denied"] is False and verified and denied is not None and 0 <= denied < verified:
        return f"The worker reached {verified - denied} of {verified} healthy API listeners on TCP 8080."
    return "The timed submission missed worker isolation. Detailed listener observations are unavailable."


def _original_resolution(db, owner, number, source_id):
    rows = db.execute(checked_timed_query(owner, LivePractical, LiveLabEvent.id).where(LiveLabRun.number > number))
    findings = [(source_id, False)]
    for exam, event_id in rows:
        passed = requirement_status(exam.result, "policy")
        if passed is None or exam.result.get("event_id") != event_id:
            continue
        findings.append((event_id, passed))
        if passed and original_resolutions(findings).get(source_id) == event_id:
            return _reference(exam)
    return None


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
    return dict(source=_reference(exam), observation=_observation(fields), accepted=link is not None,
                exercise_id=coach.NETWORK, results=[{**summary(result), "reused_result": reused} for result, reused in results],
                resolving_result=_original_resolution(db, owner, number, event_id),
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
