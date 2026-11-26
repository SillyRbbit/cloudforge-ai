"""Local transfer checks for an exact, submitted claim-practice finding."""
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, select

from . import foundry_claim_coach as coach, foundry_lab as lab
from .models import FoundryFreshClaimCheck as Check, FoundryFreshClaimPractice as Practice

ITEMS = Path(__file__).with_name("fresh_claim_fixtures") / "v1.json"
ITEMS_DIGEST = "c6374ae9a9f127106bed5da1750ffa5830ced011e9129c66f5746cea6e7e4c1f"


def _assign(db, enrollment, attempt_id, finding, mistake, at):
    try:
        payload = ITEMS.read_bytes()
    except OSError:
        raise lab._conflict("The reviewed fresh-claim items are unavailable.") from None
    if sha256(payload).hexdigest() != ITEMS_DIGEST:
        raise lab._conflict("The fresh-claim items differ from their reviewed revision.")
    candidates = [item for item in json.loads(payload) if item["mistake"] == mistake]
    # An assignment establishes exposure, even if the learner has not checked an answer.
    counts = dict(db.execute(select(Practice.item_id, func.count()).where(Practice.enrollment_id == enrollment.id)
                             .group_by(Practice.item_id)).all())
    def rank(item):
        item_id = item["id"]
        return counts.get(item_id, 0), sha256(f"{attempt_id}:{item_id}".encode()).digest(), item_id

    item = min(candidates, key=rank)
    assigned = Practice(id=str(uuid4()), enrollment_id=enrollment.id, source_attempt_id=attempt_id,
                        question_id=finding["question_id"], option_id=finding["option_id"], item_id=item["id"],
                        item_revision=item["revision"], snapshot=item, prior_exposure=bool(counts.get(item["id"])),
                        assigned_at=at)
    db.add(assigned)
    db.flush()
    return assigned


def _check(db, assigned, checks, answer, at):
    expected = answer.expected_checks
    if expected != len(checks):
        # A delayed replay of an earlier click must not count as a new answer.
        if expected < len(checks) and checks[expected].answer == answer.answer:
            return
        raise lab._conflict("This practice has changed. Reopen its saved checks before answering.")
    if checks and checks[-1].correct:
        raise lab._conflict("This practice already has a successful check.")
    correct = answer.answer == assigned.snapshot["supported"]
    if not correct:
        outcome = "incorrect"
    elif checks:
        outcome = "correction"
    elif assigned.prior_exposure:
        outcome = "repeat"
    else:
        outcome = "first_unassisted"
    checked = Check(practice_id=assigned.id, number=expected + 1, answer=answer.answer, correct=correct,
                    outcome=outcome, explanation=assigned.snapshot["explanation"], checked_at=at)
    db.add(checked)
    db.flush()
    checks.append(checked)


def practice(db, enrollment, attempt_id, question_id, option_id, *, start=False, answer=None):
    from .main import now
    attempt, _ = coach.eligible_result(db, enrollment, attempt_id)
    mistake, finding, _ = coach.saved_finding(attempt)
    if not finding or (question_id, option_id) != (finding["question_id"], finding["option_id"]):
        raise lab._not_found()
    assigned = db.scalar(select(Practice).where(Practice.enrollment_id == enrollment.id,
                                                Practice.source_attempt_id == attempt_id, Practice.question_id == question_id,
                                                Practice.option_id == option_id))
    if assigned is None:
        if start:
            assigned = _assign(db, enrollment, attempt_id, finding, mistake, now())
        elif answer is None:
            return dict(practice_id=None, item=None, prior_exposure=None, checks=[])
        else:
            raise lab._conflict("Start this fresh-claim practice before checking an answer.")

    checks = list(db.scalars(select(Check).where(Check.practice_id == assigned.id).order_by(Check.number)))
    if answer is not None:
        _check(db, assigned, checks, answer, now())
    return dict(practice_id=assigned.id, prior_exposure=assigned.prior_exposure,
                item=dict(id=assigned.item_id, revision=assigned.item_revision,
                          passage=assigned.snapshot["passage"], claim=assigned.snapshot["claim"]),
                checks=[dict(number=c.number, answer=c.answer, correct=c.correct, outcome=c.outcome,
                             explanation=c.explanation) for c in checks])
