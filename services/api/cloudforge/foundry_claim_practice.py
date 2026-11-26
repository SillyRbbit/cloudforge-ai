"""Explicit, enrollment-scoped links between a reviewed answer and an ordinary course quiz."""
from sqlalchemy import select

from . import enrolled_courses as courses, foundry_lab as lab
from .models import Attempt, FoundryClaimPracticeLink as Link, FoundryClaimPracticeRetry as Retry, FoundryLabRun

LESSON = "supported-claims"
DECISIONS = {"count": "supported_answer", "restock": "missing_answer"}


def source(row, question_id):
    decision_key = DECISIONS.get(question_id)
    if (not decision_key or row.status != "failed" or row.reviewed_at is None
            or (row.review or {}).get(decision_key) != "unsupported"):
        raise lab._not_found()
    # Resolves the recorded fixture and package revisions; an unknown revision fails closed.
    saved = lab.view(row)
    answers = [answer for answer in saved["answers"] if answer["question_id"] == question_id]
    if len(answers) != 1:
        raise lab._not_found()
    question = next(question for question in saved["questions"] if question["id"] == question_id)
    return dict(foundry_attempt_id=row.id, question_id=question_id, question=question["prompt"],
                response_id=answers[0]["response_id"], answer=answers[0]["answer"], decision="unsupported",
                **{key: saved[key] for key in ("document", "reviewed_at", "mode", "evidence_label", "fixture_revision",
                                               "package_revision", "package_digest", "resource_group", "cleanup_state")})


def compatible(attempt):
    # These two items and their revisions are fixed in the reviewed release 3 bundle.
    if (attempt.lesson_id != LESSON or attempt.package_revision != lab.PACKAGE_REVISION
            or attempt.lesson_revision != 1 or len(attempt.snapshot) != 2):
        return False
    return ({(item.get("item_id"), item.get("item_revision")) for item in attempt.snapshot}
            == {("archive-claims", 1), ("ferry-claims", 1)}
            and all(item.get("pack_id") == "/".join(lab.EDITION) and item.get("pack_revision") == lab.PACKAGE_REVISION
                    and item.get("strategy_id") == "multi-select-v1" for item in attempt.snapshot))


def direct_sources(db, attempt):
    pairs = db.execute(select(FoundryLabRun, Link.question_id)
                       .join(Link, Link.foundry_attempt_id == FoundryLabRun.id)
                       .where(Link.practice_attempt_id == attempt.id, FoundryLabRun.enrollment_id == attempt.enrollment_id)
                       .order_by(FoundryLabRun.number, Link.question_id))
    return [source(row, question_id) for row, question_id in pairs]


def origin(db, attempt):
    """Return the immutable parent association and its enrollment-owned root."""
    edge = db.scalar(select(Retry).where(Retry.retry_id == attempt.id))
    if edge is None:
        return None, attempt
    root = db.scalar(select(Attempt).where(Attempt.id == edge.root_id, Attempt.enrollment_id == attempt.enrollment_id))
    parent = db.scalar(select(Attempt).where(Attempt.id == edge.parent_id, Attempt.enrollment_id == attempt.enrollment_id))
    if root is None or parent is None or not compatible(root) or not compatible(parent):
        raise lab._not_found()
    return edge, root


def associations(db, attempt):
    if not compatible(attempt):
        return {}
    edge, root = origin(db, attempt)
    return dict(foundry_claim_sources=direct_sources(db, root), claim_retry_of=edge.parent_id if edge else None)


def resume_candidate(db, enrollment, at):
    # Scoped writes serialize ordinary practice starts, handoffs and submissions on this enrollment.
    open_quizzes = db.scalars(select(Attempt).where(Attempt.enrollment_id == enrollment.id, Attempt.lesson_id == LESSON,
                                                    Attempt.status == "in_progress", Attempt.deadline_at > at)).all()
    if len(open_quizzes) > 1 or any(not compatible(quiz) for quiz in open_quizzes):
        raise lab._conflict("An unfinished supported-claims assessment has different provenance. Reopen that assessment first.")
    return next(iter(open_quizzes), None)


def start_or_resume(db, enrollment, candidate, expected_resume_id, at):
    from . import main
    if expected_resume_id != (candidate.id if candidate else None):
        raise lab._conflict("Available practice changed. Reopen the offer before accepting.")
    if candidate:
        return candidate
    data = courses.load(lab.EDITION, lab.PACKAGE_REVISION)
    # The enrollment is locked. An elapsed earlier quiz retains its original stored evidence.
    created = main.new_lesson_attempt(db, enrollment.id, LESSON, data["lessons"][LESSON]["revision"], at,
                                      lambda: courses.snapshot(data, LESSON))
    if not compatible(created):
        raise lab._conflict("The assessment differs from the reviewed release.")
    return created


def practice(db, enrollment, run_id, question_id, *, accept=None):
    from . import main
    at = main.now()
    row = lab.owned(db, enrollment, run_id)
    original = source(row, question_id)
    view = dict(source=original, lesson_id=LESSON, practice_attempt_id=None, practice_status=None, deadline_at=None,
                score=None, total=None, resume_candidate_id=None, resume_candidate_deadline_at=None)
    link = db.get(Link, (row.id, question_id))
    if link:
        attempt = db.scalar(select(Attempt).where(Attempt.id == link.practice_attempt_id,
                                                  Attempt.enrollment_id == enrollment.id))
        if attempt is None or not compatible(attempt):
            raise lab._not_found()
    else:
        if enrollment.package_revision != lab.PACKAGE_REVISION:
            raise lab._conflict("This activity requires the original release 3 enrollment.")
        lab.require_reviewed_release()
        candidate = resume_candidate(db, enrollment, at)
        if candidate and db.scalar(select(Retry.parent_id).where(Retry.retry_id == candidate.id)):
            raise lab._conflict("The open assessment is an accepted retry. Finish it before linking another reviewed answer.")
        if accept is None:
            return {**view, "resume_candidate_id": candidate.id if candidate else None,
                    "resume_candidate_deadline_at": main.iso(candidate.deadline_at) if candidate else None}
        attempt = start_or_resume(db, enrollment, candidate, accept.expected_resume_id, at)
        db.add(Link(foundry_attempt_id=row.id, question_id=question_id, practice_attempt_id=attempt.id, accepted_at=at))
        db.flush()
    result = main.attempt_view(attempt, at, total=len(attempt.snapshot))
    return {**view, "practice_attempt_id": attempt.id, "practice_status": result["status"],
            "deadline_at": result["deadline_at"], "score": result["score"],
            "total": result["total"] if result["status"] != "in_progress" else None}
