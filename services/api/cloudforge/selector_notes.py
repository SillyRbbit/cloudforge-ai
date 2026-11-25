"""Account-owned takeaways and review suggestions from submitted inventory checks."""
from sqlalchemy import select

from . import service_case
from .models import ExerciseResult, NoteSuggestionDismissal, SelectorNote


REASONS = {
    "none": "Both this check and the check behind your note selected zero Pods in the inventory snapshot.",
    "subset": "Both this check and the check behind your note selected only some of the intended inventory API Pods.",
    "unintended": "Both this check and the check behind your note selected the inventory worker.",
}


def selector_miss(result):
    if result.exercise_id != service_case.ID:
        return None
    return next((row for row in result.snapshot.get("feedback", [])
                 if row.get("id") == "selector" and row.get("passed") is False), None)


def suggestion(db, result):
    missed = selector_miss(result)
    if (not missed or missed.get("finding") not in REASONS
            or result.exercise_revision != 1 or result.grader_revision != 1):
        return None
    if db.get(NoteSuggestionDismissal, (result.owner_id, result.id)):
        return None
    finding = missed["finding"]
    # Draft revisions order submissions within this exercise, even with tied timestamps.
    note = db.scalar(select(SelectorNote).join(ExerciseResult, SelectorNote.result_id == ExerciseResult.id)
                     .where(SelectorNote.owner_id == result.owner_id,
                            SelectorNote.failure_type == finding,
                            SelectorNote.created_at <= result.checked_at,
                            ExerciseResult.owner_id == result.owner_id,
                            ExerciseResult.exercise_id == result.exercise_id,
                            ExerciseResult.draft_revision < result.draft_revision)
                     .order_by(SelectorNote.created_at.desc(), SelectorNote.id.asc()).limit(1))
    return (note, REASONS[finding]) if note else None
