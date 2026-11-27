"""Read-only AI-103 release 3 findings and exact links to independently saved practice."""
from collections import defaultdict
from typing import Literal

from fastapi import Request
from pydantic import BaseModel
from sqlalchemy import select

from . import enrolled_courses, foundry_lab
from .ai103_decisions import FORMS
from .criterion_recheck_coach import Finding
from .enrollment_routes import scoped_session
from .models import Attempt, CriterionAssignment, CriterionPractice


class CriterionEvidenceEvent(BaseModel):
    kind: Literal["assessment", "immediate", "delayed"]
    outcome: Literal["met", "missed", "incorrect", "assisted", "correction", "repeat", "first_unassisted"]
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
            if (not row or row.form_id != attempt.lesson_id or item.get("objective_ids") != [row.objective_id]
                    or item.get("pack_id") != "/".join(foundry_lab.EDITION)
                    or item.get("pack_revision") != foundry_lab.PACKAGE_REVISION):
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
            event = CriterionEvidenceEvent(kind=phase, outcome=check["outcome"], number=check["number"],
                hint_used=check["hint_used"], checked_at=check.get("checked_at"), source_href=source.href,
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


def attach_routes(api):
    from .main import APIError

    @api.get("/v1/enrollments/{enrollment_id}/criterion-evidence", response_model=CriterionEvidenceView)
    def read_criterion_evidence(enrollment_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            if (enrolled_courses.enrollment_identity(enrollment) != foundry_lab.EDITION
                    or enrollment.package_revision != foundry_lab.PACKAGE_REVISION):
                raise APIError(404, "criterion_evidence_unavailable", "Criterion evidence requires AI-103 release 3.")
            foundry_lab.require_reviewed_release()
            rows, domains = _criteria(enrolled_courses.load(foundry_lab.EDITION, enrollment.package_revision))
            _history(db, enrollment_id, rows)
            return CriterionEvidenceView(domains=domains)
