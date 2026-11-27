"""Portable, read-only evidence from one release-3 criterion and its optional delayed check."""
import json
from typing import Literal

from fastapi import Request
from pydantic import Field
from sqlalchemy import select

from . import evidence_export
from .catalog import answer_is_correct
from .criterion_evidence import _criteria, _matches, _release, saved_hint, saved_outcome
from .criterion_practice import Outcome
from .enrollment_routes import scoped_session
from .live_lab import canonical_uid
from .models import Attempt, CriterionAssignment, CriterionPractice
from .schemas import ObjectiveExportPreview, StrictInput

FILENAME = "cloudforge-ai103-criterion-evidence-v1.json"


class CriterionExportSelection(StrictInput):
    form_id: str = Field(min_length=1, max_length=80)
    item_id: str = Field(min_length=1, max_length=120)
    attempt_id: str = Field(min_length=1, max_length=36)
    question_id: str = Field(min_length=1, max_length=36)
    delayed_check_number: int | None = Field(default=None, strict=True, ge=1)


class CriterionExportDownload(CriterionExportSelection):
    preview_token: str = Field(min_length=1, max_length=128)


class CriterionExportCourse(StrictInput):
    vendor_id: Literal["microsoft"]
    certification_id: Literal["ai-103"]
    exam_version: Literal["2026-04-16"]
    package_revision: Literal[3]


class CriterionExportAssessment(StrictInput):
    form_id: str
    title: str
    attempt_id: str
    score: int
    total: int
    submitted_at: str | None


class CriterionExportFinding(StrictInput):
    item_id: str
    item_revision: int
    objective_id: str
    title: str
    question_id: str
    outcome: Literal["met", "missed"]
    score: Literal[0, 1]
    total: Literal[1]
    hint_used: None
    prior_exposure: None


class CriterionExportDelayed(StrictInput):
    number: int
    outcome: Outcome | None
    hint_used: bool | None
    prior_exposure: bool | None
    fixture_revision: int | None
    checked_at: str | None


class CriterionExportDocument(StrictInput):
    schema_version: Literal[1]
    evidence_type: Literal["ai103_criterion"]
    course: CriterionExportCourse
    assessment: CriterionExportAssessment
    criterion: CriterionExportFinding
    delayed_check: CriterionExportDelayed | None


def _unavailable():
    from .main import APIError
    return APIError(404, "criterion_export_unavailable", "This selected criterion evidence is unavailable.")


def _delayed(db, enrollment_id, row, selection):
    assignment = db.execute(select(CriterionPractice.fixture_revision, CriterionAssignment.prior_exposure,
        CriterionAssignment.checks).join(CriterionAssignment).where(
            CriterionPractice.enrollment_id == enrollment_id, CriterionPractice.source_attempt_id == selection.attempt_id,
            CriterionPractice.question_id == selection.question_id, CriterionPractice.source_item_id == row.item_id,
            CriterionPractice.objective_id == row.objective_id, CriterionAssignment.phase == "delayed",
            CriterionAssignment.item_id == row.item_id + "-delayed")).one_or_none()
    if not assignment:
        raise _unavailable()
    checks = [c for c in assignment.checks if type(c.get("number")) is int and c["number"] == selection.delayed_check_number]
    if len(checks) != 1:
        raise _unavailable()
    check, = checks
    return CriterionExportDelayed(number=check["number"], outcome=saved_outcome(check), hint_used=saved_hint(check),
        prior_exposure=assignment.prior_exposure, fixture_revision=assignment.fixture_revision,
        checked_at=evidence_export.export_time(check.get("checked_at")))


def _document(db, enrollment, selection):
    course = _release(enrollment)
    rows, _ = _criteria(course)
    attempt = db.scalar(select(Attempt).where(Attempt.id == selection.attempt_id, Attempt.enrollment_id == enrollment.id,
        Attempt.package_revision == enrollment.package_revision, Attempt.lesson_id == selection.form_id,
        Attempt.status == "submitted", Attempt.submitted_at.is_not(None), Attempt.score.is_not(None)))
    # Export only canonical evidence IDs. Never serialize owner, enrollment or opaque snapshot strings.
    ids = (selection.attempt_id, selection.question_id)
    if not attempt or not all(map(canonical_uid, ids)) or {enrollment.id, enrollment.owner_id}.intersection(ids):
        raise _unavailable()
    item = next((q for q in attempt.snapshot if q["id"] == selection.question_id), None)
    row = rows.get((selection.item_id, item.get("item_revision"))) if item else None
    if not row or attempt.lesson_id != row.form_id or not _matches(row, item):
        raise _unavailable()
    passed = answer_is_correct(attempt.responses, item)
    delayed = None
    if selection.delayed_check_number is not None:
        if passed:
            raise _unavailable()
        delayed = _delayed(db, enrollment.id, row, selection)
    return CriterionExportDocument(schema_version=1, evidence_type="ai103_criterion",
        course=dict(vendor_id=enrollment.vendor_id, certification_id=enrollment.certification_id,
                    exam_version=enrollment.exam_version, package_revision=enrollment.package_revision),
        assessment=dict(form_id=row.form_id, title=row.form_title, attempt_id=attempt.id, score=attempt.score,
                        total=len(attempt.snapshot), submitted_at=evidence_export.export_time(attempt.submitted_at)),
        criterion=dict(item_id=row.item_id, item_revision=row.item_revision, objective_id=row.objective_id,
                       title=row.title, question_id=item["id"], outcome="met" if passed else "missed",
                       score=int(passed), total=1, hint_used=None, prior_exposure=None),
        delayed_check=delayed)


def attach_routes(api, signing_key):
    path = "/v1/enrollments/{enrollment_id}/criterion-evidence/export"

    def selected(enrollment_id, payload, request):
        with scoped_session(request, enrollment_id, require_csrf=True) as (db, enrollment):
            document = _document(db, enrollment, payload)
            text = json.dumps(document.model_dump(), ensure_ascii=False, indent=2) + "\n"
            fields = ["ai103_criterion", payload.form_id, payload.item_id, payload.attempt_id, payload.question_id,
                      payload.delayed_check_number]
            return text, evidence_export.token(signing_key, enrollment, fields, text)

    @api.post(path + "/preview", response_model=ObjectiveExportPreview)
    def preview_criterion_export(enrollment_id: str, payload: CriterionExportSelection, request: Request):
        text, token = selected(enrollment_id, payload, request)
        return {"json_text": text, "preview_token": token}

    @api.post(path + "/download", response_model=CriterionExportDocument)
    def download_criterion_export(enrollment_id: str, payload: CriterionExportDownload, request: Request):
        text, token = selected(enrollment_id, payload, request)
        return evidence_export.attachment(text, payload.preview_token, token, FILENAME)
