"""Opt-in follow-ups to a corrected fresh claim. Unscheduled offers are read-only projections."""
from uuid import uuid4

from sqlalchemy import select

from . import followups, fresh_claim, foundry_lab as lab
from .models import (Enrollment, FollowupReview, FoundryDelayedClaimCheck as Check, FoundryDelayedClaimReview as Review,
                     FoundryFreshClaimCheck as ImmediateCheck, FoundryFreshClaimPractice as Practice, OutageReview)

PENDING = ("scheduled", "needs_repair")


def _offer(db, practice, mistake):
    checks = list(db.scalars(select(ImmediateCheck).where(ImmediateCheck.practice_id == practice.id)
                             .order_by(ImmediateCheck.number)))
    if (len(checks) < 2 or checks[0].correct or not checks[-1].correct or checks[-1].outcome != "correction"):
        raise lab._not_found()
    initial, correction = checks[0], checks[-1]
    original = "selected an unsupported claim" if mistake == "extra_unsupported" else "missed a supported claim"
    first_answer = "supported" if initial.answer else "unsupported"
    final_answer = "supported" if correction.answer else "unsupported"
    claim = practice.snapshot["claim"].rstrip(".!?")
    reason = (f'You {original} on the scored assessment and changed “{claim}” from {first_answer} to {final_answer} '
              'in practice, so revisit this skill three days after that correction.')
    return Review(id=practice.id, repaired_on=followups.today(correction.checked_at), reason=reason,
                  source_check_number=correction.number, status="offered", revision=1)


def _summary(practice, review, day):
    return dict(id=review.id, enrollment_id=practice.enrollment_id, attempt_id=practice.source_attempt_id,
                question_id=practice.question_id, option_id=practice.option_id, source_practice_id=practice.id,
                source_check_number=review.source_check_number, revision=review.revision, reason=review.reason,
                status=review.status, scheduled_date=review.scheduled_date, suggested_date=followups.suggested(review, day),
                available=followups.available(review, day))


def review(db, enrollment, attempt_id, question_id, option_id, *, schedule=None, start=False, answer=None):
    from .main import now
    at = now()
    day = followups.today(at)
    mistake, _, source = fresh_claim.exact_source(db, enrollment, attempt_id, question_id, option_id)
    if source is None:
        raise lab._not_found()
    row = db.get(Review, source.id)
    if row is None:
        # Includes eligible checks written by schema 26. Persist only when the learner chooses.
        row = _offer(db, source, mistake)
    if schedule is not None:
        try:
            followups.command(row, schedule, day)
        except ValueError as exc:
            raise lab._conflict(str(exc)) from None
        db.add(row)
        db.flush()
    if start and row.status != "completed" and not followups.available(row, day):
        raise lab._conflict("Start this review on or after its scheduled date.")
    if start and not row.practice_id:
        item, prior = fresh_claim.choose_item(db, enrollment, row.id, mistake, delayed=True)
        row.snapshot, row.item_id, row.prior_exposure = item, item["id"], prior
        row.practice_id, row.assigned_at = str(uuid4()), at
        row.revision += 1
        db.flush()
    checks = list(db.scalars(select(Check).where(Check.practice_id == row.practice_id)
                             .order_by(Check.number))) if row.practice_id else []
    if answer is not None:
        if not row.practice_id:
            raise lab._conflict("Explicitly start the scheduled review before answering.")
        if row.status != "completed" and not followups.available(row, day):
            raise lab._conflict("This review is not open on the current date.")
        changed = fresh_claim.append_check(db, Check, row.practice_id, row.snapshot, row.prior_exposure, checks, answer, at)
        if changed:
            row.status = "completed" if checks[-1].correct else "needs_repair"
            row.revision += 1
    return {**_summary(source, row, day), "practice": fresh_claim.practice_view(row.practice_id, row.snapshot, row.prior_exposure, checks)}


def _scheduled_pairs():
    return select(Practice, Review).join(Review, Practice.id == Review.id)


def enrolled_reviews(db, enrollment_id, day):
    pairs = db.execute(_scheduled_pairs().where(Practice.enrollment_id == enrollment_id, Review.status.in_((*PENDING, "completed")))
                       .order_by(Review.scheduled_date, Review.id))
    return [_summary(practice, review, day) for practice, review in pairs]


def dashboard(db, user_id, day, review_sources):
    entries = []
    # Same installed template gate as the native dashboard. No changes to its coach or enrollment selection.
    for model, kind in ((FollowupReview, "cka_followup"), (OutageReview, "cka_outage")):
        query = select(model).join(Enrollment, model.enrollment_id == Enrollment.id).where(
            Enrollment.owner_id == user_id, Enrollment.vendor_id == "cncf", Enrollment.certification_id == "cka",
            model.status.in_(PENDING), model.scheduled_date.is_not(None))
        if model is FollowupReview:
            query = query.where(model.source_exercise_id.in_(review_sources))
        for row in db.scalars(query):
            entries.append(dict(kind=kind, id=row.id, enrollment_id=row.enrollment_id, attempt_id=None, question_id=None,
                                option_id=None, status=row.status, scheduled_date=row.scheduled_date,
                                available=followups.available(row, day)))
    pairs = db.execute(_scheduled_pairs().join(Enrollment, Practice.enrollment_id == Enrollment.id).where(
        Enrollment.owner_id == user_id, Enrollment.vendor_id == lab.EDITION[0], Enrollment.certification_id == lab.EDITION[1],
        Enrollment.exam_version == lab.EDITION[2], Review.status.in_(PENDING)))
    for practice, row in pairs:
        entries.append(dict(kind="ai103_claim", id=row.id, enrollment_id=practice.enrollment_id,
                            attempt_id=practice.source_attempt_id, question_id=practice.question_id, option_id=practice.option_id,
                            status=row.status, scheduled_date=row.scheduled_date, available=followups.available(row, day)))
    return {"reviews": sorted(entries, key=lambda entry: (entry["scheduled_date"], entry["id"]))}
