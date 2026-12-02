"""Enrollment-addressed learning. The browser's selected course never sets an account-wide pointer."""
from contextlib import contextmanager
from uuid import uuid4

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import competency_connections, course, course_final, enrolled_courses as courses, foundry_claim_practice
from .catalog import CURRICULUM, get_pack
from .database import write_session
from .models import Attempt, Completion, CourseFinal, CoursePosition, Enrollment, IdempotencyRecord, User
from .schemas import (CertificationCatalog, DashboardCourse, CompetencyConnections, CompletionInput, CompletionResponse, EnrolledLessonView, EnrollmentAttemptResponse,
                      EnrollmentCreated, EnrollmentInput, EnrollmentLessonInput, EnrollmentProgress, EnrollmentSubmit,
                      EnrollmentUpgrade, MultiSelectAnswer, ResponseInput)


@contextmanager
def scoped_session(request, enrollment_id, *, mutate=False, require_csrf=False, operator=False):
    from . import main as legacy
    engine = request.app.state.engine
    with (write_session(engine) if mutate else Session(engine)) as db:
        auth = legacy.mutation_session(db, request) if (mutate or require_csrf) else legacy.session_from_request(db, request, required=True)
        query = select(Enrollment).where(Enrollment.id == enrollment_id, Enrollment.owner_id == auth.user_id)
        enrollment = db.scalar(query.with_for_update() if mutate else query)
        if enrollment is None:
            raise legacy.APIError(404, "enrollment_not_found", "Course enrollment not found.")
        if operator:
            legacy.require_operator_account(db, auth.user_id)
        yield db, enrollment


def _material(enrollment):
    return courses.load(courses.enrollment_identity(enrollment), enrollment.package_revision)


def _lesson(data, lesson_id):
    from .main import APIError
    lesson = data["lessons"].get(lesson_id)
    if lesson is None:
        raise APIError(404, "lesson_not_found", "Lesson not found in this course.")
    return lesson


def _summary(data, key, completed):
    return dict(id=key, title=data["lessons"][key]["title"], domains=data["lessons"][key].get("domains", []), completed=key in completed,
                question_count=len(data["groups"][key]), practice_only=key == courses.COURSE_PRACTICE)


def _view(db, attempt, timestamp):
    from .main import attempt_view
    view = attempt_view(attempt, timestamp, total=len(attempt.snapshot))
    view.update(foundry_claim_practice.associations(db, attempt))
    return view


def _resume(db, enrollment, data, attempts, completed, finals):
    if data["edition"] == courses.CKA:
        result = course.outline(db, enrollment.id, get_pack(enrollment.package_revision), CURRICULUM,
                                completed, attempts, finals)["resume"]
        return dict(kind=result["kind"], lesson_id=result["lesson_id"], target_id=result["attempt_id"] or result["lesson_id"])
    position = db.get(CoursePosition, enrollment.id)
    if position and position.kind == "practice":
        record = next((a for a in attempts if a.id == position.target_id), None)
        if record:
            return dict(kind="practice", target_id=record.id, lesson_id=record.lesson_id)
    key = position.target_id if position and position.target_id in data["lessons"] else next(
        (k for k in data["lessons"] if k not in completed), next(iter(data["lessons"]), None))
    return dict(kind="lesson" if key else "course", target_id=key, lesson_id=key)


def _select_attempt(db, enrollment, attempt_id):
    from .main import APIError
    row = db.scalar(select(Attempt).where(Attempt.id == attempt_id, Attempt.enrollment_id == enrollment.id))
    if row is None:
        raise APIError(404, "attempt_not_found", "Practice attempt not found in this course.")
    return row


def _review_topics(data, attempts, history):
    from .catalog import answer_is_correct

    if data["edition"] == courses.CKA:
        revision = CURRICULUM["curriculum_revision"]
        titles = {obj["id"]: obj["title"] for domain in CURRICULUM["domains"] for obj in domain["objectives"]}
    else:
        revision = data["curriculum"]
        titles = {key: title for domain in data["domains"].values() for key, title in domain["objectives"].items()}
    seen = set()
    topics = []
    for row, summary in zip(attempts, history):
        # Use the newest closed attempt per activity. A perfect retry clears its suggestion.
        if summary["status"] == "in_progress" or row.lesson_id in seen:
            continue
        seen.add(row.lesson_id)
        lesson = data["lessons"].get(row.lesson_id)
        if not lesson or summary["score"] is None or summary["score"] >= summary["total"]:
            continue
        missed = [item for item in row.snapshot if not answer_is_correct(row.responses, item)]
        objectives = dict.fromkeys(titles[key] for item in missed if item.get("curriculum_revision") == revision
                                   for key in item.get("objective_ids", []) if key in titles)
        links = {ref["id"]: ref for item in missed for ref in item.get("review_lessons", [])
                 if ref["id"] in data["lessons"]}
        if not links and row.lesson_id != courses.COURSE_PRACTICE:
            links[row.lesson_id] = {"id": row.lesson_id, "title": lesson["title"]}
        topics.append(dict(attempt_id=row.id, lesson_id=row.lesson_id, objectives=list(objectives),
                           title=row.snapshot[0].get("lesson_title") or lesson["title"], review_lessons=list(links.values())))
    return topics


def attach_enrollment_routes(api):
    from . import main as legacy

    @api.exception_handler(courses.CatalogUnavailable)
    async def unavailable(request, _exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({"code": "catalog_unavailable", "message": "The published course could not be read."}, status_code=503)

    @api.get("/v1/certifications", response_model=CertificationCatalog)
    def certifications(request: Request):
        with Session(api.state.engine) as db:
            auth = legacy.session_from_request(db, request, required=True)
            owned = {courses.enrollment_identity(row): row for row in db.scalars(
                select(Enrollment).where(Enrollment.owner_id == auth.user_id))}
            defaults = courses.active_releases(api.state.content_pack)
            results = []
            for edition, release in defaults.items():
                enrollment = owned.get(edition)
                revision = enrollment.package_revision if enrollment else release["package_revision"]
                data = courses.load(edition, revision)
                # Title and coverage describe the course that Resume actually opens.
                # The release/generation pair identifies the default for a new enrollment.
                results.append({**courses.card(data, enrollment, release["generation"]),
                                "package_revision": release["package_revision"]})
            return {"courses": results}

    @api.post("/v1/enrollments", response_model=EnrollmentCreated)
    def enroll(payload: EnrollmentInput, request: Request):
        with write_session(api.state.engine) as db:
            auth = legacy.mutation_session(db, request)
            # Serialize even the first insert when there isn't an enrollment row to lock.
            db.scalar(select(User.id).where(User.id == auth.user_id).with_for_update())
            edition = (payload.vendor_id, payload.certification_id, payload.exam_version)
            existing = db.scalar(select(Enrollment).where(Enrollment.owner_id == auth.user_id,
                Enrollment.vendor_id == edition[0], Enrollment.certification_id == edition[1], Enrollment.exam_version == edition[2]))
            if existing:
                if existing.package_revision != payload.package_revision:
                    raise legacy.APIError(409, "already_enrolled", "Resume your existing enrollment at its saved release.")
                return {"enrollment_id": existing.id}
            active = courses.active_releases(api.state.content_pack).get(edition)
            if active is None:
                raise legacy.APIError(404, "course_not_found", "This course edition is unavailable for enrollment.")
            if (payload.package_revision, payload.generation) != (active["package_revision"], active["generation"]):
                raise legacy.APIError(409, "release_changed", "The default release changed. Refresh the catalog before enrolling.")
            data = courses.load(edition, payload.package_revision)
            if data["unavailable_reason"]:
                raise legacy.APIError(409, "course_unavailable", data["unavailable_reason"])
            new = Enrollment(id=auth.user_id if edition == courses.CKA else str(uuid4()), owner_id=auth.user_id,
                             vendor_id=edition[0], certification_id=edition[1], exam_version=edition[2],
                             package_revision=payload.package_revision)
            db.add(new)
            return {"enrollment_id": new.id}

    base = "/v1/enrollments/{enrollment_id}"

    @api.post(base + "/upgrade", response_model=EnrollmentCreated)
    def upgrade(enrollment_id: str, payload: EnrollmentUpgrade, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (_, enrollment):
            edition = courses.enrollment_identity(enrollment)
            if edition == courses.CKA:
                raise legacy.APIError(409, "native_course", "The CKA course uses its native release workflow.")
            active = courses.active_releases(api.state.content_pack).get(edition)
            if not active or (payload.package_revision, payload.generation) != (active["package_revision"], active["generation"]):
                raise legacy.APIError(409, "release_changed", "The default release changed. Refresh the catalog before upgrading.")
            if enrollment.package_revision > payload.package_revision:
                raise legacy.APIError(409, "older_release", "The default release is older than your saved release.")
            if enrollment.package_revision < payload.package_revision:
                updated = courses.load(edition, payload.package_revision)
                if updated["unavailable_reason"]:
                    raise legacy.APIError(409, "course_unavailable", updated["unavailable_reason"])
                old = _material(enrollment)
                # Keep bookmarks, self-reported completions and scheduled lessons valid.
                if any(key not in updated["lessons"] or lesson["revision"] != updated["lessons"][key]["revision"]
                       for key, lesson in old["lessons"].items()):
                    raise legacy.APIError(409, "incompatible_release", "This revision replaces an existing lesson. Your saved release is still available.")
                enrollment.package_revision = payload.package_revision
            return {"enrollment_id": enrollment.id}

    @api.get(base + "/competency-connections", response_model=CompetencyConnections)
    def connections(enrollment_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            return {"connections": competency_connections.for_enrollment(db, enrollment)}

    def project_progress(db, enrollment, *, dashboard=False):
        enrollment_id = enrollment.id
        data = _material(enrollment)
        completed = set(db.scalars(select(Completion.lesson_id).where(Completion.enrollment_id == enrollment_id)))
        attempts = db.scalars(select(Attempt).where(Attempt.enrollment_id == enrollment_id)
                              .order_by(Attempt.started_at.desc(), Attempt.id.desc())).all()
        timestamp = legacy.now()
        history = []
        for a in attempts:
            elapsed = a.status == "in_progress" and timestamp >= a.deadline_at
            score = sum(legacy.answer_is_correct(a.responses, q) for q in a.snapshot) if elapsed else a.score
            history.append(dict(id=a.id, lesson_id=a.lesson_id, status="expired" if elapsed else a.status, score=score,
                                total=len(a.snapshot), deadline_at=legacy.iso(a.deadline_at)))
        lessons = [_summary(data, key, completed) for key in data["lessons"]]
        finals = db.scalars(select(CourseFinal).where(CourseFinal.enrollment_id == enrollment.id)
                            .order_by(CourseFinal.number.desc())).all() if data["edition"] == courses.CKA else []
        result = dict(course=courses.card(data, enrollment, None), lessons=lessons, study_path=data.get("study_path", []),
                    lessons_completed=sum(l["completed"] for l in lessons), attempts=history,
                    resume=_resume(db, enrollment, data, attempts, completed, finals))
        if dashboard:
            topics = _review_topics(data, attempts, history)
            result["latest_final"] = ({**course_final.summary(finals[0]), "number": finals[0].number} if finals else None)
            result.update(server_now=legacy.iso(timestamp), position_saved=db.get(CoursePosition, enrollment_id) is not None, review_topics=topics)
        return result

    @api.get("/v1/dashboard/courses", response_model=list[DashboardCourse])
    def dashboard_courses(request: Request):
        with Session(api.state.engine) as db:
            auth = legacy.session_from_request(db, request, required=True)
            enrolled = db.scalars(select(Enrollment).where(Enrollment.owner_id == auth.user_id)
                                  .order_by(Enrollment.vendor_id, Enrollment.certification_id, Enrollment.exam_version))
            return [project_progress(db, row, dashboard=True) for row in enrolled]

    @api.get(base + "/progress", response_model=EnrollmentProgress)
    def progress(enrollment_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            return project_progress(db, enrollment)

    @api.get(base + "/lessons/{lesson_id}", response_model=EnrolledLessonView)
    def lesson(enrollment_id: str, lesson_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            data = _material(enrollment)
            content = _lesson(data, lesson_id)
            studied = db.get(Completion, (enrollment_id, lesson_id)) is not None
            return {**content, **_summary(data, lesson_id, {lesson_id} if studied else set())}

    @api.put(base + "/position", response_model=EnrollmentLessonInput)
    def position(enrollment_id: str, payload: EnrollmentLessonInput, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            _lesson(_material(enrollment), payload.lesson_id)
            course.set_position(db, enrollment_id, "lesson", payload.lesson_id)
            return payload

    @api.put(base + "/lessons/{lesson_id}/completion", response_model=CompletionResponse)
    def completion(enrollment_id: str, lesson_id: str, payload: CompletionInput, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            _lesson(_material(enrollment), lesson_id)
            if lesson_id == courses.COURSE_PRACTICE:
                raise legacy.APIError(422, "practice_only", "This activity records practice through a checked prediction.")
            row = db.get(Completion, (enrollment_id, lesson_id))
            if payload.completed and row is None:
                row = Completion(enrollment_id=enrollment_id, lesson_id=lesson_id, completed_at=legacy.now())
                db.add(row)
            elif not payload.completed and row:
                db.delete(row)
                row = None
            if courses.enrollment_identity(enrollment) == courses.CKA:
                legacy.coach.activity_saved(db, enrollment_id, lesson_id, activity="lesson")
            return {"completed": row is not None, "completed_at": legacy.iso(row.completed_at) if row else None}

    @api.post(base + "/attempts", response_model=EnrollmentAttemptResponse)
    def start(enrollment_id: str, payload: EnrollmentLessonInput, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            key = legacy.request_key(request)
            timestamp = legacy.now()
            replay = db.scalar(select(IdempotencyRecord).where(IdempotencyRecord.enrollment_id == enrollment_id,
                                                               IdempotencyRecord.key == key))
            if replay:
                attempt = _select_attempt(db, enrollment, replay.attempt_id)
                if attempt.lesson_id != payload.lesson_id:
                    raise legacy.APIError(409, "idempotency_conflict", "This request key belongs to another lesson.")
                return _view(db, attempt, timestamp)
            data = _material(enrollment)
            lesson_id = payload.lesson_id
            content = _lesson(data, lesson_id)
            if not data["groups"][lesson_id]:
                raise legacy.APIError(409, "no_practice", "This lesson has no published practice questions.")
            attempt = legacy.start_lesson_attempt(db, enrollment_id, lesson_id, content["revision"], timestamp,
                                                  lambda: courses.snapshot(data, lesson_id))
            db.add(IdempotencyRecord(enrollment_id=enrollment_id, key=key, attempt_id=attempt.id))
            course.set_position(db, enrollment_id, "practice", lesson_id if data["edition"] == courses.CKA else attempt.id)
            return _view(db, attempt, timestamp)

    @api.get(base + "/attempts/{attempt_id}", response_model=EnrollmentAttemptResponse)
    def read_attempt(enrollment_id: str, attempt_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            return _view(db, _select_attempt(db, enrollment, attempt_id), legacy.now())

    @api.put(base + "/attempts/{attempt_id}/responses/{item_id}", response_model=EnrollmentAttemptResponse)
    def answer(enrollment_id: str, attempt_id: str, item_id: str, payload: ResponseInput | MultiSelectAnswer, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            attempt = _select_attempt(db, enrollment, attempt_id)
            timestamp = legacy.now()
            legacy.expire_if_due(attempt, timestamp)
            if attempt.status == "in_progress":
                legacy.update_answer(attempt, item_id, payload)
                return _view(db, attempt, timestamp)
        raise legacy.APIError(409, "attempt_closed", "This practice is closed. Reopen the saved result.")

    @api.post(base + "/attempts/{attempt_id}/submit", response_model=EnrollmentAttemptResponse)
    def submit(enrollment_id: str, attempt_id: str, payload: EnrollmentSubmit, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            attempt = _select_attempt(db, enrollment, attempt_id)
            timestamp = legacy.now()
            legacy.expire_if_due(attempt, timestamp)
            if attempt.status == "in_progress":
                if attempt.revision != payload.revision:
                    raise legacy.APIError(409, "stale_revision", "Answers changed. Reopen the attempt before submitting.")
                legacy.finalize(attempt, "submitted", timestamp)
                if courses.enrollment_identity(enrollment) == courses.CKA:
                    legacy.coach.activity_saved(db, enrollment_id, attempt.lesson_id, activity="diagnostic")
            return _view(db, attempt, timestamp)
