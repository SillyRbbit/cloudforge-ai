"""Local transfer checks for an exact, submitted claim-practice finding."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, select

from . import foundry_claim_coach as coach, foundry_lab as lab
from .models import FoundryDelayedClaimReview, FoundryFreshClaimCheck as Check, FoundryFreshClaimPractice as Practice

ITEMS = Path(__file__).with_name("fresh_claim_fixtures") / "v1.json"
ITEMS_DIGEST = "c6374ae9a9f127106bed5da1750ffa5830ced011e9129c66f5746cea6e7e4c1f"


DELAYED_ITEMS = ITEMS.with_name("v2.json")
DELAYED_DIGEST = "a9de13e7739000a2c9333e211dbba46bceb89ba990fb45a834fbb4d2f033965f"


def _read_items(path, digest):
    try:
        payload = path.read_bytes()
    except OSError:
        raise lab._conflict("The reviewed fresh-claim items are unavailable.") from None
    if sha256(payload).hexdigest() != digest:
        raise lab._conflict("The fresh-claim items differ from their reviewed revision.")
    return json.loads(payload)


def choose_item(db, enrollment, seed, mistake, *, delayed=False):
    items = _read_items(ITEMS, ITEMS_DIGEST)
    if delayed:
        items += _read_items(DELAYED_ITEMS, DELAYED_DIGEST)
    candidates = [item for item in items if item["mistake"] == mistake]
    # An assignment establishes exposure, even if the learner has not checked an answer.
    counts = Counter(dict(db.execute(select(Practice.item_id, func.count()).where(Practice.enrollment_id == enrollment.id)
                             .group_by(Practice.item_id)).all()))
    reviews = db.execute(select(FoundryDelayedClaimReview.item_id, func.count())
                         .join(Practice, Practice.id == FoundryDelayedClaimReview.id)
                         .where(Practice.enrollment_id == enrollment.id, FoundryDelayedClaimReview.item_id.is_not(None))
                         .group_by(FoundryDelayedClaimReview.item_id))
    counts.update(dict(reviews.all()))

    def rank(item):
        item_id = item["id"]
        return counts.get(item_id, 0), sha256(f"{seed}:{item_id}".encode()).digest(), item_id

    item = min(candidates, key=rank)
    return item, bool(counts[item["id"]])


def _assign(db, enrollment, attempt_id, finding, mistake, at):
    item, prior = choose_item(db, enrollment, attempt_id, mistake)
    assigned = Practice(id=str(uuid4()), enrollment_id=enrollment.id, source_attempt_id=attempt_id,
                        question_id=finding["question_id"], option_id=finding["option_id"], item_id=item["id"],
                        item_revision=item["revision"], snapshot=item, prior_exposure=prior,
                        assigned_at=at)
    db.add(assigned)
    db.flush()
    return assigned


def append_check(db, model, practice_id, snapshot, prior_exposure, checks, answer, at):
    expected = answer.expected_checks
    if expected != len(checks):
        # A delayed replay of an earlier click must not count as a new answer.
        if expected < len(checks) and checks[expected].answer == answer.answer:
            return False
        raise lab._conflict("This practice has changed. Reopen its saved checks before answering.")
    if checks and checks[-1].correct:
        raise lab._conflict("This practice already has a successful check.")
    correct = answer.answer == snapshot["supported"]
    if not correct:
        outcome = "incorrect"
    elif checks:
        outcome = "correction"
    elif prior_exposure:
        outcome = "repeat"
    else:
        outcome = "first_unassisted"
    checked = model(practice_id=practice_id, number=expected + 1, answer=answer.answer, correct=correct,
                    outcome=outcome, explanation=snapshot["explanation"], checked_at=at)
    db.add(checked)
    db.flush()
    checks.append(checked)
    return True


def exact_source(db, enrollment, attempt_id, question_id, option_id):
    attempt, _ = coach.eligible_result(db, enrollment, attempt_id)
    mistake, finding, _ = coach.saved_finding(attempt)
    if not finding or (question_id, option_id) != (finding["question_id"], finding["option_id"]):
        raise lab._not_found()
    assigned = db.scalar(select(Practice).where(Practice.enrollment_id == enrollment.id,
                                                Practice.source_attempt_id == attempt_id, Practice.question_id == question_id,
                                                Practice.option_id == option_id))
    return mistake, finding, assigned


def practice(db, enrollment, attempt_id, question_id, option_id, *, start=False, answer=None):
    from .main import now
    mistake, finding, assigned = exact_source(db, enrollment, attempt_id, question_id, option_id)
    if assigned is None:
        if start:
            assigned = _assign(db, enrollment, attempt_id, finding, mistake, now())
        elif answer is None:
            return dict(practice_id=None, item=None, prior_exposure=None, checks=[])
        else:
            raise lab._conflict("Start this fresh-claim practice before checking an answer.")

    checks = list(db.scalars(select(Check).where(Check.practice_id == assigned.id).order_by(Check.number)))
    if answer is not None:
        append_check(db, Check, assigned.id, assigned.snapshot, assigned.prior_exposure, checks, answer, now())
    return practice_view(assigned.id, assigned.snapshot, assigned.prior_exposure, checks)


def practice_view(practice_id, snapshot, prior_exposure, checks):
    return dict(practice_id=practice_id, prior_exposure=prior_exposure,
                item={k: snapshot[k] for k in ("id", "revision", "passage", "claim")} if snapshot else None,
                checks=[dict(number=c.number, answer=c.answer, correct=c.correct, outcome=c.outcome,
                             explanation=c.explanation) for c in checks])
