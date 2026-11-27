"""AI-103 release 3 evidence projection and explicit entry into a criterion's full assessment."""
from collections import defaultdict
from typing import Literal, get_args

from fastapi import Request
from pydantic import BaseModel
from sqlalchemy import select

from . import course, enrolled_courses, foundry_lab
from .ai103_decisions import FORMS
from .criterion_practice import Outcome
from .criterion_recheck_coach import Finding
from .enrollment_routes import scoped_session
from .models import Attempt, CriterionAssignment, CriterionPractice, IdempotencyRecord


class CriterionAssessmentSelection(BaseModel):
    previous_attempt_id: str | None
    resume_attempt_id: str | None


class CriterionAssessmentPreview(CriterionAssessmentSelection):
    question_count: int
    time_limit_seconds: int


class CriterionAssessmentTarget(BaseModel):
    attempt_id: str
    question_id: str


class CriterionEvidenceEvent(BaseModel):
    kind: Literal["assessment", "immediate", "delayed"]
    outcome: Literal["met", "missed"] | Outcome | None
    hint_used: bool | None
    number: int | None
    checked_at: float | None
    href: str
    coach_href: str | None
    source_href: str


class CriterionEvidenceRow(BaseModel):
    item_id: str
    item_revision: int
    objective_id: str
    title: str
    form_id: str
    form_title: str
    assessment_preview: CriterionAssessmentPreview | None = None
    latest: CriterionEvidenceEvent | None
    independent_passes: list[CriterionEvidenceEvent]
    history: list[CriterionEvidenceEvent]


class CriterionEvidenceDomain(BaseModel):
    id: str
    title: str
    criteria: list[CriterionEvidenceRow]


class CriterionEvidenceView(BaseModel):
    domains: list[CriterionEvidenceDomain]


def _criteria(course):
    domains = {key: CriterionEvidenceDomain(id=key, title=d["title"], criteria=[]) for key, d in course["domains"].items()}
    objectives = {obj: (domains[key], title) for key, d in course["domains"].items()
                  for obj, title in d["objectives"].items()}
    rows = {}
    ordered_domains = {}
    for form in course["study_path"]:
        if form not in FORMS:
            continue
        for item_id in course["groups"][form]:
            item = course["questions"][item_id]
            objective, = item["direct_objective_ids"]
            domain, title = objectives[objective]
            row = CriterionEvidenceRow(item_id=item_id, item_revision=item["revision"], objective_id=objective,
                                       title=title, form_id=form, form_title=course["lessons"][form]["title"],
                                       latest=None, independent_passes=[], history=[])
            ordered_domains.setdefault(domain.id, domain)
            domain.criteria.append(row)
            rows[item_id, item["revision"]] = row
    return rows, list(ordered_domains.values())


def _matches(row, item):
    return (item.get("item_id") == row.item_id and item.get("item_revision") == row.item_revision
            and item.get("objective_ids") == [row.objective_id]
            and item.get("pack_id") == "/".join(foundry_lab.EDITION)
            and item.get("pack_revision") == foundry_lab.PACKAGE_REVISION)


def saved_outcome(check):
    outcome = check.get("outcome")
    return outcome if outcome in get_args(Outcome) else None


def saved_hint(check):
    value = check.get("hint_used")
    return value if type(value) is bool else None


def _history(db, enrollment_id, rows):
    attempts = db.scalars(select(Attempt).where(Attempt.enrollment_id == enrollment_id, Attempt.status == "submitted",
        Attempt.lesson_id.in_(FORMS), Attempt.package_revision == foundry_lab.PACKAGE_REVISION,
        Attempt.submitted_at.is_not(None), Attempt.score.is_not(None)))
    root = f"#enrollments/{enrollment_id}"
    events = defaultdict(list)
    sources = {}
    for attempt in attempts:
        for item in attempt.snapshot:
            identity = item.get("item_id"), item.get("item_revision")
            row = rows.get(identity)
            if not row or row.form_id != attempt.lesson_id or not _matches(row, item):
                continue
            finding = Finding(attempt, item, root, row.title)
            sources[attempt.id, item["id"]] = finding
            event = CriterionEvidenceEvent(kind="assessment", outcome="missed" if finding.missed else "met",
                hint_used=None, number=None, checked_at=attempt.submitted_at, href=finding.href,
                source_href=finding.href, coach_href=None)
            events[identity].append((finding.order, 0, event))
    # Include even unscheduled, started, skipped and offered practices. Only an
    # actual recorded check contributes an event. Do not fetch either frozen fixture.
    records = db.execute(select(CriterionPractice.source_attempt_id, CriterionPractice.question_id,
        CriterionPractice.source_item_id, CriterionPractice.objective_id, CriterionAssignment.phase,
        CriterionAssignment.checks).join(CriterionAssignment).where(CriterionPractice.enrollment_id == enrollment_id))
    for attempt_id, question_id, item_id, objective_id, phase, checks in records:
        source = sources.get((attempt_id, question_id))
        if not source or item_id != source.identity[0] or source.item["objective_ids"] != [objective_id]:
            continue
        for check in checks:
            href = f'{source.href}/criterion-practice/{phase}/checks/{check["number"]}'
            event = CriterionEvidenceEvent(kind=phase, outcome=saved_outcome(check), number=check["number"],
                hint_used=saved_hint(check), checked_at=check.get("checked_at"), source_href=source.href,
                href=href, coach_href=href + "/coach" if phase == "delayed" else None)
            events[source.identity].append((source.check_order(check), 2 if phase == "delayed" else 1, event))
    for identity, recorded in events.items():
        # Use the same source/clock tie breaks as the recheck coach. At the
        # same instant under the same source, delayed follows immediate checks.
        recorded.sort(key=lambda r: (*r[0][:3], r[1], r[0][3]), reverse=True)
        row = rows[identity]
        row.history = [event for _, _, event in recorded]
        row.latest = next(event for event in row.history if event.kind != "immediate")
        row.independent_passes = [event for event in row.history
                                  if event.kind == "delayed" and event.outcome == "first_unassisted"]


def _release(enrollment):
    from .main import APIError
    if (enrolled_courses.enrollment_identity(enrollment) != foundry_lab.EDITION
            or enrollment.package_revision != foundry_lab.PACKAGE_REVISION):
        raise APIError(404, "criterion_evidence_unavailable", "Criterion evidence requires AI-103 release 3.")
    foundry_lab.require_reviewed_release()
    return enrolled_courses.load(foundry_lab.EDITION, enrollment.package_revision)


def _form_previews(db, enrollment_id, data, timestamp):
    from .main import LESSON_ATTEMPT_SECONDS
    previews = {form: CriterionAssessmentPreview(question_count=len(data["groups"][form]),
                time_limit_seconds=LESSON_ATTEMPT_SECONDS, resume_attempt_id=None, previous_attempt_id=None)
                for form in FORMS}
    attempts = db.execute(select(Attempt.lesson_id, Attempt.id, Attempt.status, Attempt.deadline_at)
        .where(Attempt.enrollment_id == enrollment_id, Attempt.lesson_id.in_(FORMS),
               Attempt.package_revision == foundry_lab.PACKAGE_REVISION)
        .order_by(Attempt.started_at.desc(), Attempt.id.desc()))
    for form, attempt_id, status, deadline in attempts:
        preview = previews[form]
        if preview.previous_attempt_id is None:
            preview.previous_attempt_id = attempt_id
        if preview.resume_attempt_id is None and status == "in_progress" and deadline > timestamp:
            preview.resume_attempt_id = attempt_id
    return previews


def _target(attempt, row):
    from .main import APIError
    for item in attempt.snapshot:
        if _matches(row, item):
            return CriterionAssessmentTarget(attempt_id=attempt.id, question_id=item["id"])
    raise APIError(409, "criterion_attempt_mismatch", "The saved assessment does not contain this released criterion.")


def attach_routes(api):
    from . import main as legacy

    @api.get("/v1/enrollments/{enrollment_id}/criterion-evidence", response_model=CriterionEvidenceView)
    def read_criterion_evidence(enrollment_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            data = _release(enrollment)
            rows, domains = _criteria(data)
            _history(db, enrollment_id, rows)
            previews = _form_previews(db, enrollment_id, data, legacy.now())
            for row in rows.values():
                if row.latest is None:
                    row.assessment_preview = previews[row.form_id]
            return CriterionEvidenceView(domains=domains)

    @api.post("/v1/enrollments/{enrollment_id}/criterion-evidence/{form_id}/{item_id}/start",
              response_model=CriterionAssessmentTarget)
    def open_criterion_assessment(enrollment_id: str, form_id: str, item_id: str,
                                  payload: CriterionAssessmentSelection, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            data = _release(enrollment)
            if form_id not in FORMS or item_id not in data["groups"][form_id]:
                raise legacy.APIError(404, "criterion_not_found", "This released criterion is unavailable in this assessment.")
            rows, _ = _criteria(data)
            identity = item_id, data["questions"][item_id]["revision"]
            row = rows[identity]
            owned = select(Attempt).where(Attempt.enrollment_id == enrollment_id, Attempt.lesson_id == form_id,
                                          Attempt.package_revision == enrollment.package_revision)
            if payload.resume_attempt_id is not None:
                # A deadline or submission between preview and Resume may close this exact attempt.
                attempt = db.scalar(owned.where(Attempt.id == payload.resume_attempt_id))
                if attempt is None:
                    raise legacy.APIError(404, "attempt_not_found", "This saved assessment is unavailable.")
                return _target(attempt, row)

            # The leading space reserves a namespace that public Idempotency-Key headers cannot use.
            # All criteria in one form share one start, including a replay after submission.
            generation = "first" if payload.previous_attempt_id is None else f"after:{payload.previous_attempt_id}"
            key = f" criterion-start:{form_id}:{generation}"
            replay = db.scalar(owned.join(IdempotencyRecord, IdempotencyRecord.attempt_id == Attempt.id)
                               .where(IdempotencyRecord.enrollment_id == enrollment_id, IdempotencyRecord.key == key))
            if replay is not None:
                return _target(replay, row)
            timestamp = legacy.now()
            preview = _form_previews(db, enrollment_id, data, timestamp)[form_id]
            _history(db, enrollment_id, {identity: row})
            if row.latest or preview.resume_attempt_id or payload.previous_attempt_id != preview.previous_attempt_id:
                raise legacy.APIError(409, "assessment_preview_changed", "The assessment changed. Reopen the criterion for its current status.")
            attempt = legacy.start_lesson_attempt(db, enrollment_id, form_id, data["lessons"][form_id]["revision"],
                                                  timestamp, lambda: enrolled_courses.snapshot(data, form_id))
            target = _target(attempt, row)
            db.add(IdempotencyRecord(enrollment_id=enrollment_id, key=key, attempt_id=attempt.id))
            course.set_position(db, enrollment_id, "practice", attempt.id)
            return target
