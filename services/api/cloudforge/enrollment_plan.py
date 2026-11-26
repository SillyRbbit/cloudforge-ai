"""Explicit lesson dates for portable course editions, stored on the enrollment's existing study plan."""
from fastapi import Request
from pydantic import BaseModel, Field, field_validator

from . import enrolled_courses
from .models import StudyPlan
from .planning import lesson_entry_id
from .schemas import StrictInput, calendar_date


class LessonDate(StrictInput):
    lesson_id: str = Field(min_length=1, max_length=80)
    scheduled_date: str
    revision: int = Field(strict=True, ge=0)

    _valid_date = field_validator("scheduled_date")(calendar_date)


class ScheduledLesson(BaseModel):
    id: str
    lesson_id: str
    scheduled_date: str


class EnrollmentPlan(BaseModel):
    revision: int
    entries: list[ScheduledLesson]


def view(plan):
    if plan is None:
        return {"revision": 0, "entries": []}
    return {"revision": plan.revision, "entries": sorted(plan.entries, key=lambda row: (row["scheduled_date"], row["id"]))}


def attach_plan_routes(api):
    from .enrollment_routes import scoped_session
    from .main import APIError

    def portable_scope(enrollment):
        identity = enrolled_courses.enrollment_identity(enrollment)
        if identity == enrolled_courses.CKA:
            raise APIError(409, "native_study_plan", "Open Study plan in the CKA workspace.")
        return identity

    @api.get("/v1/enrollments/{enrollment_id}/study-plan", response_model=EnrollmentPlan)
    def read_plan(enrollment_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            portable_scope(enrollment)
            return view(db.get(StudyPlan, enrollment.id))

    @api.put("/v1/enrollments/{enrollment_id}/study-plan", response_model=EnrollmentPlan)
    def schedule_lesson(enrollment_id: str, payload: LessonDate, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            identity = portable_scope(enrollment)
            release = enrolled_courses.load(identity, enrollment.package_revision)
            if payload.lesson_id == enrolled_courses.COURSE_PRACTICE or payload.lesson_id not in release["lessons"]:
                raise APIError(404, "lesson_not_found", "This lesson is unavailable in your course edition.")
            plan = db.get(StudyPlan, enrollment.id)
            entries = list(plan.entries) if plan else []
            existing = next((entry for entry in entries if entry["lesson_id"] == payload.lesson_id), None)
            if existing and existing["scheduled_date"] == payload.scheduled_date:
                return view(plan)
            if payload.revision != (plan.revision if plan else 0):
                raise APIError(409, "plan_revision", "Your study dates changed. Review the saved dates before saving.")
            if plan is None:
                # Portable plans have explicit dates. Zero is an unallocated weekly budget.
                plan = StudyPlan(enrollment_id=enrollment.id, start_date=payload.scheduled_date, weekly_minutes=0,
                                 revision=0, entries=[])
                db.add(plan)
            if existing:
                entries[entries.index(existing)] = {**existing, "scheduled_date": payload.scheduled_date}
            else:
                entries.append({"id": lesson_entry_id(enrollment.id, payload.lesson_id),
                                "lesson_id": payload.lesson_id, "scheduled_date": payload.scheduled_date})
            plan.entries = entries
            plan.revision += 1
            return view(plan)
