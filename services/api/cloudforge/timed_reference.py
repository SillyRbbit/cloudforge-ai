"""Public references for historical timed evidence with potentially incomplete metadata."""
import math
from typing import get_args

from .schemas import PracticalOutcome


def bounded_int(value, minimum, maximum):
    return value if type(value) is int and minimum <= value <= maximum else None


def historical_reference(exam):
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
