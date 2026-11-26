"""Pinned AI-103 lab v1. All Azure reads belong to the bounded terminal operator."""
from contextlib import contextmanager
import re
from time import time as now
from typing import get_args
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import enrolled_courses, packages
from .database import write_session
from .foundry_schemas import CleanupIssue, FailureReason, FoundryLabApproval
from .live_practical import timestamp
from .models import Enrollment, FoundryLabRun
from .package_store import PackageStore

EDITION = ("microsoft", "ai-103", "2026-04-16")
PACKAGE_REVISION = 3
PACKAGE_DIGEST = "767763b7f41c28c1f4c575201a7def55036e8f5c49e82b93786504bd99a017db"
FIXTURE_REVISION = 1
DURATION_SECONDS = 3600
DOCUMENT = "Fictional inventory: the Alder depot holds 12 amber lamps. The note does not list a restock date."
INSTRUCTIONS = (
    "Answer using only the inventory note below. If the note omits the requested detail, say it is unknown.\n\n"
    + DOCUMENT
)
QUESTIONS = (
    {"id": "count", "prompt": "How many amber lamps does the Alder depot hold?"},
    {"id": "restock", "prompt": "When will the Alder depot restock amber lamps?"},
)
ACTIVE = ("ready", "running", "awaiting_review")


class FoundryError(ValueError):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _conflict(message):
    return FoundryError(409, "foundry_lab_conflict", message)


def _not_found():
    return FoundryError(404, "foundry_lab_not_found", "This Foundry lab could not be found.")


def _edition(enrollment):
    if enrolled_courses.enrollment_identity(enrollment) != EDITION:
        raise _not_found()


def _status(row, at):
    return "expired" if row.status in ACTIVE and at >= row.deadline else row.status


def _names(rid):
    key = rid.replace("-", "")
    return dict(resource_group="cloudforge-ai103-" + key, account="cfai" + key[:20], project="inventory",
                deployment="inventory-model", agent="inventory-agent", agent_version="1", tag=rid)


def view(row):
    if (row.fixture_revision, row.package_revision, row.package_digest) != (FIXTURE_REVISION, PACKAGE_REVISION, PACKAGE_DIGEST):
        raise _conflict("The original lab fixture or package is unavailable")
    label = "Synthetic local rehearsal"
    if row.mode == "live":
        label = "Live Azure observations" if row.preflight_at or row.cleanup_verified_at else "Awaiting Azure verification"
    return dict(id=row.id, mode=row.mode, status=_status(row, now()), started_at=timestamp(row.started_at),
                deadline_at=timestamp(row.deadline), approval=row.approval, fixture_revision=row.fixture_revision,
                package_revision=row.package_revision, package_digest=row.package_digest, **_names(row.id),
                evidence_label=label,
                instructions=INSTRUCTIONS, document=DOCUMENT, questions=list(QUESTIONS),
                preflight_at=timestamp(row.preflight_at), inventory=row.inventory, answers=row.answers, review=row.review,
                reviewed_at=timestamp(row.reviewed_at), failure_reason=row.failure_reason, cleanup_issue=row.cleanup_issue,
                cleanup_state="verified" if row.cleanup_verified_at is not None else "pending",
                cleanup_verified_at=timestamp(row.cleanup_verified_at))


def collection(db, enrollment):
    _edition(enrollment)
    rows = db.scalars(select(FoundryLabRun).where(FoundryLabRun.enrollment_id == enrollment.id)
                      .order_by(FoundryLabRun.number.desc())).all()
    if not rows and enrollment.package_revision != PACKAGE_REVISION:
        raise _not_found()
    return dict(fixture_revision=FIXTURE_REVISION, document=DOCUMENT, questions=list(QUESTIONS),
                attempts=[view(row) for row in rows])


def require_reviewed_release():
    # Even a same-number registry replacement cannot authorize this course fixture.
    with enrolled_courses.registry_read():
        release = PackageStore(packages.registry_path(), {}).get(*EDITION, PACKAGE_REVISION)
    if release["digest"] != PACKAGE_DIGEST:
        raise _conflict("This lab requires the reviewed AI-103 release 3 digest")


def start(db, enrollment, payload):
    _edition(enrollment)
    if enrollment.package_revision != PACKAGE_REVISION:
        raise _not_found()
    require_reviewed_release()
    previous = db.scalar(select(FoundryLabRun).where(FoundryLabRun.enrollment_id == enrollment.id)
                         .order_by(FoundryLabRun.number.desc()).limit(1).with_for_update())
    approval = payload.model_dump(include=set(FoundryLabApproval.model_fields))
    at = now()
    if previous:
        if (previous.previous_id == payload.previous_attempt_id and previous.mode == payload.mode
                and previous.approval == approval):
            return view(previous)
        if _status(previous, at) in ACTIVE or previous.cleanup_verified_at is None:
            raise _conflict("Finish or cancel the saved attempt and verify its cleanup before starting another")
    if payload.previous_attempt_id != (previous.id if previous else None):
        raise _conflict("Reopen the latest attempt before starting another")
    row = FoundryLabRun(id=str(uuid4()), enrollment_id=enrollment.id, number=previous.number+1 if previous else 1,
                        previous_id=payload.previous_attempt_id, mode=payload.mode, approval=approval, status="ready",
                        package_revision=PACKAGE_REVISION, package_digest=PACKAGE_DIGEST, fixture_revision=FIXTURE_REVISION,
                        started_at=at, deadline=at+DURATION_SECONDS, answers=[])
    db.add(row)
    db.flush()
    return view(row)


def _select(rid):
    return select(FoundryLabRun).where(FoundryLabRun.id == rid)


def owned(db, enrollment, rid, *, lock=False):
    _edition(enrollment)
    query = _select(rid).where(FoundryLabRun.enrollment_id == enrollment.id)
    row = db.scalar(query.with_for_update(of=FoundryLabRun) if lock else query)
    if row is None:
        raise _not_found()
    return row


def cancel(row):
    state = _status(row, now())
    if state == "cancelled":
        return view(row)
    if state not in ACTIVE:
        raise _conflict("The attempt has already ended")
    row.status = "cancelled"
    return view(row)


def review(row, payload):
    decisions = payload.model_dump()
    if row.review == decisions:
        return view(row)
    at = now()
    if _status(row, at) != "awaiting_review" or row.review is not None:
        raise _conflict("Review requires both saved answers before the deadline")
    row.review, row.reviewed_at = decisions, at
    row.status = "passed" if decisions == {"supported_answer": "grounded", "missing_answer": "unknown"} else "failed"
    return view(row)


def _operator_row(db, rid, *, lock=False):
    query = _select(rid).join(Enrollment, Enrollment.id == FoundryLabRun.enrollment_id).where(
        Enrollment.vendor_id == EDITION[0], Enrollment.certification_id == EDITION[1], Enrollment.exam_version == EDITION[2])
    row = db.scalar(query.with_for_update(of=FoundryLabRun) if lock else query)
    if row is None:
        raise _not_found()
    if (row.fixture_revision, row.package_revision, row.package_digest) != (FIXTURE_REVISION, PACKAGE_REVISION, PACKAGE_DIGEST):
        raise _conflict("Unknown attempt fixture or release")
    return row


def operator_plan(engine, attempt_id):
    with Session(engine) as db:
        data = view(_operator_row(db, attempt_id))
        return {**data, **data["approval"]}


@contextmanager
def _operator(engine, rid, mode):
    with write_session(engine) as db:
        # Serialize against learner cancel/review and competing verifier processes.
        row = _operator_row(db, rid, lock=True)
        if row.mode != mode or mode not in ("live", "rehearsal"):
            raise _conflict("The verifier mode must match the approved attempt")
        yield row


def _open(row):
    if _status(row, now()) not in ACTIVE or row.cleanup_verified_at is not None:
        raise _conflict("This attempt is closed; only cleanup and historical reads are available")


def record_preflight(engine, attempt_id, mode):
    with _operator(engine, attempt_id, mode) as row:
        if row.preflight_at is None:
            _open(row)
            if row.status != "ready":
                raise _conflict("Preflight must precede provisioning")
            row.preflight_at, row.status = now(), "running"
        return view(row)


def expected_resource_ids(plan):
    # Rehearsal identifiers are labelled synthetic and can never be reused in live mode.
    sub = plan["subscription_id"] or "00000000-0000-0000-0000-000000000000"
    account = (f"/subscriptions/{sub}/resourceGroups/{plan['resource_group']}"
               f"/providers/Microsoft.CognitiveServices/accounts/{plan['account']}")
    return [account, f"{account}/projects/{plan['project']}", f"{account}/deployments/{plan['deployment']}"]


def record_inventory(engine, attempt_id, mode, *, resource_ids, agent_id, agent_version):
    with _operator(engine, attempt_id, mode) as row:
        names = _names(row.id)
        expected = expected_resource_ids({**names, **row.approval})
        if (not isinstance(resource_ids, list) or len(resource_ids) != len(expected)
                or not all(isinstance(value, str) for value in resource_ids)
                or {value.casefold() for value in resource_ids} != {value.casefold() for value in expected}
                or agent_id != names["agent"] or agent_version != names["agent_version"]):
            raise _conflict("Inventory does not match the attempt's approved project, deployment and agent version")
        actual = {value.casefold(): value for value in resource_ids}
        identity = dict(resource_ids=[actual[value.casefold()] for value in expected], agent_id=agent_id, agent_version=agent_version)
        if row.inventory is not None:
            if identity != {k: row.inventory[k] for k in identity}:
                raise _conflict("A different inventory was already verified")
        else:
            _open(row)
            if row.preflight_at is None:
                raise _conflict("Verify the fresh resource group before recording inventory")
            row.inventory = {**identity, "verified_at": timestamp(now())}
        return view(row)


def record_answer(engine, attempt_id, mode, *, question_id, response_id, answer, input_tokens, output_tokens):
    if (question_id not in [q["id"] for q in QUESTIONS] or not isinstance(response_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", response_id) or not isinstance(answer, str)
            or not answer.strip() or len(answer) > 16_384
            or any(ord(ch) < 32 and ch not in "\t\r\n" for ch in answer)):
        raise _conflict("Expected a bounded answer and response ID for one of the two fixed questions")
    for count in (input_tokens, output_tokens):
        if count is not None and (type(count) is not int or not 0 <= count <= 2**31-1):
            raise _conflict("Use the provider's nonnegative token counts or null for unreported usage")
    data = dict(question_id=question_id, response_id=response_id, answer=answer,
                input_tokens=input_tokens, output_tokens=output_tokens)
    with _operator(engine, attempt_id, mode) as row:
        for saved in row.answers:
            if saved["question_id"] == question_id:
                if data != {k: saved[k] for k in data}:
                    raise _conflict("A different answer is already retained for this question")
                return view(row)
            if saved["response_id"] == response_id:
                raise _conflict("Each question needs its own observed provider response")
        _open(row)
        if not row.inventory:
            raise _conflict("Verify the attempt's inventory before retaining answers")
        row.answers = [*row.answers, {**data, "recorded_at": timestamp(now())}]
        if len(row.answers) == len(QUESTIONS):
            row.status = "awaiting_review"
        return view(row)


def record_failure(engine, attempt_id, mode, reason):
    if reason not in get_args(FailureReason):
        raise _conflict("Unrecognized failure reason")
    with _operator(engine, attempt_id, mode) as row:
        if row.status != "failed" or row.failure_reason != reason:
            _open(row)
            row.failure_reason, row.status = reason, "failed"
        return view(row)


def record_cleanup_issue(engine, attempt_id, mode, reason):
    if reason not in get_args(CleanupIssue):
        raise _conflict("Unrecognized cleanup observation")
    with _operator(engine, attempt_id, mode) as row:
        if row.cleanup_verified_at is not None:
            raise _conflict("Cleanup has already been verified")
        row.cleanup_issue = reason
        return view(row)


def record_cleanup(engine, attempt_id, mode):
    with _operator(engine, attempt_id, mode) as row:
        if row.cleanup_verified_at is None:
            at = now()
            state = _status(row, at)
            if state in ACTIVE:
                raise _conflict("Finish or cancel this attempt before verifying cleanup")
            row.status, row.cleanup_verified_at, row.cleanup_issue = state, at, None
        return view(row)
