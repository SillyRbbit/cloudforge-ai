"""Owner-scoped practice anchored to exact misses on the seven release-3 AI-103 forms."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from . import enrolled_courses, followups, foundry_lab
from .catalog import answer_is_correct
from .enrollment_routes import _select_attempt, scoped_session
from .models import CriterionAssignment, CriterionPractice, Enrollment
from .schemas import StrictInput, calendar_date

Phase = Literal["immediate", "delayed"]
Outcome = Literal["incorrect", "first_unassisted", "assisted", "correction", "repeat"]


class CriterionPracticeCommand(StrictInput):
    command: Literal["start", "hint", "check", "accept", "reschedule", "skip"]
    revision: int = Field(strict=True, ge=0)
    answer: str | None = Field(default=None, max_length=100)
    scheduled_date: str | None = None

    @model_validator(mode="after")
    def validate_command(self):
        if (self.command == "check") != (self.answer is not None):
            raise ValueError("Supply one option ID only for a check.")
        if self.scheduled_date is not None:
            calendar_date(self.scheduled_date)
            if self.command not in ("accept", "reschedule"):
                raise ValueError("Supply a date only when scheduling.")
        if self.command == "reschedule" and self.scheduled_date is None:
            raise ValueError("Choose a new date.")
        return self


class CriterionOption(BaseModel):
    id: str
    text: str


class CriterionItem(BaseModel):
    id: str
    revision: int
    scenario: str
    prompt: str
    options: list[CriterionOption]


class CriterionCheck(BaseModel):
    number: int
    answer: str
    outcome: Outcome
    explanation: str
    hint_used: bool


class CriterionReview(BaseModel):
    id: str
    status: Literal["offered", "scheduled", "needs_repair", "completed", "skipped"]
    scheduled_date: str | None
    suggested_date: str
    available: bool


class CriterionPracticeView(BaseModel):
    revision: int
    objective_id: str
    source_item_id: str
    phase: Phase
    item: CriterionItem | None
    hint: str | None
    checks: list[CriterionCheck]
    prior_exposure: bool | None
    review: CriterionReview | None


REVIEWED_V1_SHA256 = "4dc4b44217351febb4c582ad904d1c7a3f62b85e2666ad597d8e7a11c0206068"


@lru_cache(maxsize=1)
def fixtures():
    raw = (Path(__file__).parent / "criterion_fixtures" / "v1.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != REVIEWED_V1_SHA256:
        raise _error(503, "This practice revision could not be verified.")
    return json.loads(raw)


def _error(status, message):
    from .main import APIError
    return APIError(status, "criterion_practice", message)


def _source(db, enrollment, attempt_id, question_id):
    from .ai103_decisions import FORMS
    attempt = _select_attempt(db, enrollment, attempt_id)
    item = next((q for q in attempt.snapshot if q["id"] == question_id), None)
    if (enrolled_courses.enrollment_identity(enrollment) != foundry_lab.EDITION
            or attempt.package_revision != foundry_lab.PACKAGE_REVISION or attempt.lesson_id not in FORMS
            or attempt.status != "submitted" or attempt.score is None or not item
            or item.get("pack_id") != "/".join(foundry_lab.EDITION)
            or item.get("pack_revision") != foundry_lab.PACKAGE_REVISION or answer_is_correct(attempt.responses, item)):
        raise _error(404, "No criterion practice is available for this finding.")
    row = db.scalar(select(CriterionPractice).where(CriterionPractice.enrollment_id == enrollment.id,
                    CriterionPractice.source_attempt_id == attempt_id, CriterionPractice.question_id == question_id))
    if row:
        return row, item, row.snapshot
    fixture = fixtures()["criteria"].get(item["item_id"])
    if not fixture or item["objective_ids"] != [fixture["objective_id"]]:
        raise _error(404, "This finding has no reviewed practice.")
    return None, item, fixture


def _view(row, item_id, fixture, phase, assignment, day):
    review = None
    if row and row.repaired_on:
        review = CriterionReview(id=row.id, status=row.status, scheduled_date=row.scheduled_date,
                                 suggested_date=followups.suggested(row, day), available=followups.available(row, day))
    item = fixture[phase] if assignment else None
    return CriterionPracticeView(revision=row.revision if row else 0, source_item_id=item_id,
                                 objective_id=fixture["objective_id"], phase=phase, review=review,
                                 item=CriterionItem(**item) if item else None,
                                 hint=item["hint"] if assignment and assignment.hint_used else None,
                                 prior_exposure=assignment.prior_exposure if assignment else None,
                                 checks=assignment.checks if assignment else [])


def _seen(db, owner_id, item_id, exclude=None):
    query = (select(CriterionAssignment.practice_id).join(CriterionPractice)
             .join(Enrollment, Enrollment.id == CriterionPractice.enrollment_id)
             .where(Enrollment.owner_id == owner_id, CriterionAssignment.item_id == item_id))
    if exclude:
        query = query.where(CriterionAssignment.practice_id != exclude)
    return db.scalar(query.limit(1)) is not None


def _start(db, enrollment, attempt_id, item, row, fixture, phase, day):
    if phase == "delayed" and (not row or not followups.available(row, day)):
        raise _error(409, "Schedule the review and return on its chosen date.")
    if row is None:
        foundry_lab.require_reviewed_release()
        row = CriterionPractice(id=str(uuid4()), enrollment_id=enrollment.id, source_attempt_id=attempt_id,
                                question_id=item["id"], source_item_id=item["item_id"], objective_id=fixture["objective_id"],
                                fixture_revision=fixtures()["revision"], snapshot=fixture, revision=0, status="practicing")
        db.add(row)
        db.flush()
    item_id = fixture[phase]["id"]
    assignment = CriterionAssignment(practice_id=row.id, phase=phase, item_id=item_id,
                                     prior_exposure=_seen(db, enrollment.owner_id, item_id), hint_used=False, checks=[])
    row.revision += 1
    db.add(assignment)
    return row, assignment


def _check(db, enrollment, row, assignment, payload, day):
    from .main import now
    item = row.snapshot[assignment.phase]
    if payload.answer not in {option["id"] for option in item["options"]}:
        raise _error(422, "Choose an option from this assigned item.")
    if payload.answer != item["answer"]:
        outcome = "incorrect"
    elif assignment.checks:
        outcome = "correction"
    elif assignment.prior_exposure or _seen(db, enrollment.owner_id, item["id"], exclude=row.id):
        outcome = "repeat"
    elif assignment.hint_used:
        outcome = "assisted"
    else:
        outcome = "first_unassisted"
    assignment.checks = [*assignment.checks, dict(number=len(assignment.checks) + 1, answer=payload.answer,
                         outcome=outcome, explanation=item["explanation"], hint_used=assignment.hint_used,
                         submission_revision=payload.revision, checked_at=now())]
    row.revision += 1
    if assignment.phase == "delayed":
        row.status = "needs_repair" if outcome == "incorrect" else "completed"
    elif outcome != "incorrect":
        row.status = "offered"
        row.repaired_on = day


def _apply(db, enrollment, attempt_id, item, row, fixture, phase, assignment, payload, day):
    command = payload.command
    if command in ("accept", "reschedule", "skip"):
        if not row or not row.repaired_on:
            raise _error(409, "Complete your immediate practice before scheduling.")
        try:
            followups.command(row, payload, day)
        except ValueError as exc:
            raise _error(409, str(exc)) from exc
        return row, assignment
    if assignment:
        if command == "start" or (command == "hint" and assignment.hint_used):
            return row, assignment
        if command == "check" and any(c["submission_revision"] == payload.revision and c["answer"] == payload.answer
                                      for c in assignment.checks):
            return row, assignment
    if payload.revision != (row.revision if row else 0):
        raise _error(409, "The practice changed. Reopen it before continuing.")
    if command == "start":
        return _start(db, enrollment, attempt_id, item, row, fixture, phase, day)
    if not assignment:
        raise _error(409, "Start this practice before asking for a hint or checking an answer.")
    if assignment.checks and assignment.checks[-1]["outcome"] != "incorrect":
        raise _error(409, "This practice already has a successful check.")
    if phase == "delayed" and not followups.available(row, day):
        raise _error(409, "Return on the scheduled review date.")
    if command == "hint":
        assignment.hint_used = True
        row.revision += 1
    else:
        _check(db, enrollment, row, assignment, payload, day)
    return row, assignment


def enrolled_reviews(db, enrollment_id, day, *, for_coach=False):
    statuses = ("scheduled", "needs_repair", "completed")
    if for_coach:
        statuses += ("offered", "skipped")
    rows = db.scalars(select(CriterionPractice).where(CriterionPractice.enrollment_id == enrollment_id,
                      CriterionPractice.status.in_(statuses))
                      .order_by(CriterionPractice.scheduled_date, CriterionPractice.id)).all()
    if not rows:
        return []
    assignments = {(a.practice_id, a.phase): a for a in db.scalars(select(CriterionAssignment).where(
        CriterionAssignment.practice_id.in_([row.id for row in rows])))}
    result = []
    for row in rows:
        root = f"#enrollments/{enrollment_id}/attempts/{row.source_attempt_id}/findings/{row.question_id}/criterion-practice"
        assignment = assignments.get((row.id, "delayed"))
        last = assignment.checks[-1] if assignment and assignment.checks else None
        immediate = assignments[(row.id, "immediate")]
        evidence = f'{root}/immediate/checks/{immediate.checks[-1]["number"]}'
        href = root + "/delayed"
        reason = f'Your recheck on {row.scheduled_date} follows immediate check {immediate.checks[-1]["number"]} for {row.objective_id}.'
        if last:
            evidence = href + f'/checks/{last["number"]}'
            href = evidence
            label = {"incorrect": "a miss", "first_unassisted": "a first unassisted pass", "repeat": "a repeat pass",
                     "correction": "a correction", "assisted": "a hinted pass"}[last["outcome"]]
            reason = f'Your {row.scheduled_date} recheck for {row.objective_id} recorded {label} on check {last["number"]}.'
        result.append(dict(id=row.id, scheduled_date=row.scheduled_date, status=row.status,
                           available=followups.available(row, day), objective_id=row.objective_id, href=href,
                           evidence_href=evidence, title="Recheck the criterion I missed", reason=reason))
        if for_coach:
            result[-1].update(source_attempt_id=row.source_attempt_id, question_id=row.question_id,
                              checks=[{k: c[k] for k in ("number", "outcome", "hint_used", "checked_at") if k in c}
                                      for c in assignment.checks] if assignment else [])
    return result


def attach_routes(api):
    from . import main
    route = "/v1/enrollments/{enrollment_id}/attempts/{attempt_id}/findings/{question_id}/criterion-practice"

    def practice(request, enrollment_id, attempt_id, question_id, phase, payload=None):
        with scoped_session(request, enrollment_id, mutate=payload is not None) as (db, enrollment):
            row, item, fixture = _source(db, enrollment, attempt_id, question_id)
            assignment = db.get(CriterionAssignment, (row.id, phase)) if row else None
            day = followups.today(main.now())
            if payload:
                row, assignment = _apply(db, enrollment, attempt_id, item, row, fixture, phase, assignment, payload, day)
            return _view(row, item["item_id"], fixture, phase, assignment, day)

    @api.get(route, response_model=CriterionPracticeView)
    def read_criterion_practice(enrollment_id: str, attempt_id: str, question_id: str, request: Request,
                                phase: Phase = "immediate"):
        return practice(request, enrollment_id, attempt_id, question_id, phase)

    @api.post(route, response_model=CriterionPracticeView)
    def update_criterion_practice(enrollment_id: str, attempt_id: str, question_id: str, request: Request,
                                  payload: CriterionPracticeCommand, phase: Phase = "immediate"):
        return practice(request, enrollment_id, attempt_id, question_id, phase, payload)
