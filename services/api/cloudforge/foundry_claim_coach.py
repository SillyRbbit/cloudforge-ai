"""One post-submission coaching observation and an explicitly accepted practice retry."""
from sqlalchemy import select

from . import enrolled_courses as courses, foundry_claim_practice as practice, foundry_lab as lab
from .models import Attempt, FoundryClaimPracticeLink, FoundryClaimPracticeRetry as Retry


def saved_finding(attempt):
    from .main import review_view
    # Use the submitted review's own option decisions and explanations. Preserve both
    # frozen orders within each priority even when several scenarios have mistakes.
    reviews = [review_view(item, attempt.responses) for item in attempt.snapshot]
    if sum(review["correct"] for review in reviews) != attempt.score:
        raise lab._conflict("The stored score and saved review differ.")
    if attempt.score == len(reviews):
        return "complete", None, "You selected exactly the supported claims in both scenarios."
    for selected, outcome in ((True, "extra_unsupported"), (False, "missed_supported")):
        for question, review in zip(attempt.snapshot, reviews, strict=True):
            for option, feedback in zip(question["options"], review["option_feedback"], strict=True):
                if feedback["selected"] == selected and feedback["supported"] != selected:
                    finding = dict(scenario_id=question["item_id"], question_id=question["id"], option_id=option["id"],
                                   passage=question["source_passage"], claim=option["text"], feedback=feedback["explanation"])
                    claim = option["text"].rstrip(".!?")
                    if selected:
                        action = f'Recheck “{claim}” against the saved passage because you selected a claim it does not support.'
                    else:
                        action = f'Find the detail supporting “{claim}” in the saved passage because you left that claim unselected.'
                    return outcome, finding, action
    raise lab._conflict("No saved claim finding is available for this submission.")


def eligible_result(db, enrollment, attempt_id):
    if courses.enrollment_identity(enrollment) != lab.EDITION:
        raise lab._not_found()
    attempt = db.scalar(select(Attempt).where(Attempt.id == attempt_id, Attempt.enrollment_id == enrollment.id))
    if attempt is None or attempt.status != "submitted" or not practice.compatible(attempt):
        raise lab._not_found()
    _, root = practice.origin(db, attempt)
    if not practice.direct_sources(db, root):
        raise lab._not_found()

    return attempt, root


def project(db, enrollment, attempt_id, *, accept=None):
    from . import main
    attempt, root = eligible_result(db, enrollment, attempt_id)
    outcome, finding, action = saved_finding(attempt)
    view = dict(attempt_id=attempt.id, score=attempt.score, total=len(attempt.snapshot), outcome=outcome,
                action=action, finding=finding, resume_candidate_id=None, resume_candidate_deadline_at=None,
                retry_attempt_id=None, retry_status=None, retry_deadline_at=None, retry_blocked_reason=None)
    if outcome == "complete":
        if accept is not None:
            raise lab._conflict("Both scenarios are complete.")
        return view

    at = main.now()
    edge = db.get(Retry, attempt.id)
    if edge:
        retry = db.scalar(select(Attempt).where(Attempt.id == edge.retry_id, Attempt.enrollment_id == enrollment.id))
        if retry is None or edge.root_id != root.id or not practice.compatible(retry):
            raise lab._not_found()
    else:
        # Keep the exact finding readable even when the available activity is unsuitable.
        try:
            if enrollment.package_revision != lab.PACKAGE_REVISION:
                raise lab._conflict("Starting a retry requires the original release 3 enrollment.")
            lab.require_reviewed_release()
            candidate = practice.resume_candidate(db, enrollment, at)
            if candidate and (db.scalar(select(Retry.parent_id).where(Retry.retry_id == candidate.id))
                              or db.scalar(select(FoundryClaimPracticeLink.question_id)
                                           .where(FoundryClaimPracticeLink.practice_attempt_id == candidate.id).limit(1))):
                raise lab._conflict("Finish the open assessment already linked to another source before accepting this retry.")
        except courses.CatalogUnavailable:
            if accept is not None:
                raise
            return {**view, "retry_blocked_reason": "The reviewed course release is unavailable for another attempt."}
        except lab.FoundryError as exc:
            if accept is not None:
                raise
            return {**view, "retry_blocked_reason": exc.message}
        if accept is None:
            return {**view, "resume_candidate_id": candidate.id if candidate else None,
                    "resume_candidate_deadline_at": main.iso(candidate.deadline_at) if candidate else None}
        retry = practice.start_or_resume(db, enrollment, candidate, accept.expected_resume_id, at)
        db.add(Retry(parent_id=attempt.id, root_id=root.id, retry_id=retry.id, accepted_at=at))
        db.flush()

    elapsed = retry.status == "in_progress" and at >= retry.deadline_at
    return {**view, "retry_attempt_id": retry.id, "retry_status": "expired" if elapsed else retry.status,
            "retry_deadline_at": main.iso(retry.deadline_at)}
