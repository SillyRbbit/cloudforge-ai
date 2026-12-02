"""Authenticated local-first API. Run initialization explicitly before serving."""

import hashlib
import os
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, defer
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import evidence_export, objective_evidence, packages, snapshot_guides
from . import service_practice, policy_practice, storage_practice, practical_coach, live_lab, overlay, course, course_final, config, coach, coach_blocks, followups, outage, outage_reviews, service_case, result_explanations, selector_questions, selector_notes, note_practice, connection_comparisons
from .enrollment_scope import cka_edition_filter
from .exercise_registry import COACH_EXERCISE_IDS, GRADERS, load_exercises
from .catalog import CURRICULUM, DEFAULT_LESSON_ID, LESSONS, LESSON_BY_ID, get_pack, historical_lesson_title, objective_projection, snapshot_questions, answer_is_correct
from . import admin_center, beta_access, mock_exam
from .database import SCHEMA_VERSION, lock_owner, make_engine, write_session
from .models import Enrollment, CourseFinal, PolicyConnectionComparison, CoachBlock, CoachSession, FollowupReview, OutageReview, ExerciseDraft, ExerciseResult, Attempt, AuthSession, Completion, IdempotencyRecord, LoginLimit, SchemaVersion, StudyPlan, User, SelectorNote, NoteSuggestionDismissal, ServiceCaseProgress, NotePractice, NotePracticeResult
from .planning import generate_entries, plan_view
from .schemas import (
    LiveLabStart, LiveLabDiagnosis, LiveLabPrediction, LiveLabView, LiveLabList, LiveLabType, PracticalCoachView, PolicyPracticeView, ServicePracticeAccept, ServicePracticeView, StoragePracticeAccept, StoragePracticeView,
    OverlayStart, OverlayView, OverlayDraft, OverlayCheck, OverlayHint,
    CourseView, CourseResumeInput, CourseFinalView, FinalStart, FinalDraft, FinalSubmit,
    CoachBlockAccept, CoachBlockAttempt, CoachBlockList, CoachBlockProposal, CoachBlockRevision, CoachBlockSwitch, CoachBlockView,
    FollowupCommand, FollowupList, FollowupView, CoachResponse, CoachCommand, CoachStart, CoachScope, AttemptResponse, CompletionInput, CompletionResponse, EmptyInput,
    HealthResponse, LessonResponse, LoginInput, MultiSelectAnswer, ProgressResponse, ResponseInput,
    SessionResponse, SetupInput, RedeemBetaInvitation, RedeemBetaRecovery, CreateAttemptInput, LessonCatalogResponse,
    CertificationReleaseCatalog, ObjectiveEvidenceView, ObjectiveMapResponse, PlanInput, PlanEntryInput, StudyPlanResponse,
    ObjectiveExportSelection, ObjectiveExportDownload, ObjectiveExportPreview, ObjectiveExportDocument,
    PracticeHistoryResponse, ScheduleReviewInput,
    ExerciseWorkspaceResponse, ExerciseDraftView, SaveExerciseDraft, CheckExerciseDraft, ExerciseResultView,
    ServiceCaseView, InspectCase, RequestCaseHint, SavedResultExplanation, SelectorAnswer, SelectorQuestion,
    SaveSelectorNote, EditSelectorNote, SelectorNoteView, SelectorNotesList, NoteSuggestionResponse, NotePracticeView, NotePrediction, NoteRepairHandoff, NetworkPolicyComparison, NetworkPolicyDraftPreview,
    OutageStart, OutageWorkspace, OutageHistory, OutageResult, OutageInspection, OutageHintRequest, OutageDraft, OutageCheck,
)

COOKIE = "cf_session"
LESSON_ATTEMPT_SECONDS = 600
HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, type=Type.ID)
DUMMY_HASH = HASHER.hash("dummy-password-not-an-account")


def now() -> float:
    return time.time()


def iso(timestamp: float | None) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str, details=None):
        self.status, self.code, self.message, self.details = status, code, message, details


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def session_from_request(db, request: Request, required=False):
    value = request.cookies.get(COOKIE, "")
    record = db.get(AuthSession, token_hash(value)) if value and len(value) < 256 else None
    if record and record.user_id and record.expires_at > now():
        # Hold the invitation lock through any learner mutation, including
        # legacy GETs that settle timed work. Auth transitions lock separately.
        lock_access = required and db.info.get("write_transaction", False)
        invitation = beta_access.learner_invitation(db, record.user_id, lock=lock_access)
        if invitation:
            if invitation.revoked_at is not None or not request.app.state.beta_invites_enabled:
                record = None
            elif lock_access:
                # A password reset may have deleted the session while this request waited.
                record = db.get(AuthSession, record.token_hash, populate_existing=True)
    if record is None or record.expires_at <= now() or (required and not record.user_id):
        if required:
            raise APIError(401, "authentication_required", "Sign in to continue.")
        return None
    return record


def mutation_session(db, request: Request, required=True):
    origin = request.headers.get("origin", "")
    if origin not in request.app.state.allowed_origins:
        raise APIError(403, "origin_rejected", "This request origin is not permitted.")
    record = session_from_request(db, request, required=required)
    supplied = request.headers.get("x-csrf-token", "")
    if not record or not supplied or len(supplied) > 128 or not supplied.isascii() or not secrets.compare_digest(record.csrf_token, supplied):
        raise APIError(403, "csrf_rejected", "Refresh the session and retry.")
    return record


def require_operator_account(db, user_id):
    if beta_access.is_beta_learner(db, user_id):
        raise APIError(403, "operator_access_required", "Live lab and mock reservations are reserved for the operator.")


def request_cka_enrollment(db, request: Request, *, mutate=False, operator=False) -> str:
    session = mutation_session(db, request) if mutate else session_from_request(db, request, required=True)
    if operator:
        require_operator_account(db, session.user_id)
    enrollment_id = db.scalar(select(Enrollment.id).where(
        Enrollment.owner_id == session.user_id, *cka_edition_filter(),
    ))
    if enrollment_id is None:
        raise APIError(404, "enrollment_not_found", "Your CKA course enrollment could not be found.")
    return enrollment_id


def new_session(db, request: Request, response: Response, user_id=None, previous=None):
    if previous is not None:
        db.delete(previous)
        db.flush()
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= now()))
    value = secrets.token_urlsafe(32)
    lifetime = 43200 if user_id else 3600
    record = AuthSession(
        token_hash=token_hash(value), csrf_token=secrets.token_urlsafe(32),
        user_id=user_id, expires_at=now() + lifetime,
    )
    db.add(record)
    response.set_cookie(
        COOKIE, value, max_age=lifetime, httponly=True,
        secure=request.app.state.cookie_secure, samesite="strict", path="/",
    )
    return record


def session_view(db, record, *, beta_enabled):
    user = db.get(User, record.user_id) if record.user_id else None
    setup_required = db.scalar(select(User.id).limit(1)) is None
    return {
        "user": {"id": user.id, "email": user.email, "display_name": user.display_name,
                 "installation_owner": user.owner_slot == 1 or None,
                 "beta_learner": beta_access.is_beta_learner(db, user.id) or None} if user else None,
        "csrf_token": record.csrf_token,
        "setup_required": setup_required,
        "beta_invites_enabled": True if beta_enabled and user is None and not setup_required else None,
    }


def owned_attempt(db, enrollment_id: str, attempt_id: str):
    lock_owner(db, enrollment_id)
    attempt = db.scalar(select(Attempt).where(
        Attempt.id == attempt_id, Attempt.enrollment_id == enrollment_id,
    ).with_for_update())
    if attempt is None:
        raise APIError(404, "attempt_not_found", "Practice attempt not found.")
    return attempt


def finalize(attempt, status: str, timestamp: float):
    if attempt.status != "in_progress":
        return
    attempt.score = sum(
        answer_is_correct(attempt.responses, item)
        for item in attempt.snapshot
    )
    attempt.status = status
    attempt.submitted_at = timestamp
    attempt.revision += 1


def expire_if_due(attempt, timestamp: float):
    if attempt.status == "in_progress" and timestamp >= attempt.deadline_at:
        finalize(attempt, "expired", attempt.deadline_at)


def question_view(item, answer):
    public = {
        "id": item["id"], "item_id": item.get("item_id"), "item_revision": item.get("item_revision"),
        "prompt": item["prompt"], "options": [{"id": o["id"], "text": o["text"]} for o in item["options"]],
    }
    if item.get("strategy_id") == "multi-select-v1":
        if "source_passage" in item:
            public.update(source_passage=item["source_passage"], ai_reply=item["ai_reply"])
        return {**public, "strategy_id": item["strategy_id"], "selected_option_id": None, "selected_option_ids": answer or []}
    return {**public, "selected_option_id": answer}


def review_view(item, responses):
    result = {"item_id": item["id"], "correct": answer_is_correct(responses, item)}
    if item.get("review_lessons"):
        result["review_lessons"] = item["review_lessons"]
    if item.get("strategy_id") == "multi-select-v1":
        selected = set(responses.get(item["id"], []))
        correct = set(item["correct_option_ids"])
        feedback = []
        for option in item["options"]:
            key = option["id"]
            feedback.append({"option_id": key, "selected": key in selected, "supported": key in correct,
                             "explanation": item["option_explanations"][key]})
        return {**result, "correct_option_ids": item["correct_option_ids"], "option_feedback": feedback}
    return {**result, "correct_option_id": item["correct_option_id"], "explanation": item["explanation"]}


def attempt_view(attempt, timestamp: float, *, total=5):
    # Read-only scoped views can display deadline expiry without changing the row.
    elapsed = attempt.status == "in_progress" and timestamp >= attempt.deadline_at
    status = "expired" if elapsed else attempt.status
    closed = status != "in_progress"
    frozen = attempt.snapshot[0] if attempt.snapshot else {}
    return {
        "id": attempt.id, "status": status, "revision": attempt.revision,
        "pack_id": frozen.get("pack_id"), "pack_revision": frozen.get("pack_revision"),
        "curriculum_revision": frozen.get("curriculum_revision"),
        "lesson_id": attempt.lesson_id, "lesson_title": frozen.get("lesson_title") or historical_lesson_title(attempt.lesson_id, attempt.lesson_revision),
        "lesson_revision": attempt.lesson_revision,
        "started_at": iso(attempt.started_at), "deadline_at": iso(attempt.deadline_at),
        "server_now": iso(timestamp), "submitted_at": iso(attempt.deadline_at if elapsed else attempt.submitted_at),
        "questions": [question_view(item, attempt.responses.get(item["id"])) for item in attempt.snapshot],
        "score": sum(answer_is_correct(attempt.responses, q) for q in attempt.snapshot) if elapsed else attempt.score if closed else None,
        "total": total,
        "review": [review_view(item, attempt.responses) for item in attempt.snapshot] if closed else None,
    }


def request_key(request):
    key = request.headers.get("idempotency-key", "")
    if not key or len(key) > 128 or not key.isascii() or any(ord(c) < 33 for c in key):
        raise APIError(422, "invalid_idempotency_key", "Provide a nonempty Idempotency-Key of at most 128 printable ASCII characters.")
    return key


def update_answer(attempt, item_id, payload):
    if payload.revision != attempt.revision:
        raise APIError(409, "stale_revision", "Answers changed. Reload this attempt before saving.")
    item = next((q for q in attempt.snapshot if q["id"] == item_id), None)
    if item is None:
        raise APIError(422, "invalid_answer", "This question does not belong to the attempt.")
    options = {option["id"] for option in item["options"]}
    if isinstance(payload, MultiSelectAnswer):
        ids = set(payload.option_ids)
        if item.get("strategy_id") != "multi-select-v1" or len(ids) != len(payload.option_ids) or not ids <= options:
            raise APIError(422, "invalid_answer", "Select distinct options belonging to this multi-select question.")
        # Stable even if the client sends the same set in a different order.
        answer = [option["id"] for option in item["options"] if option["id"] in ids]
    else:
        if item.get("strategy_id") == "multi-select-v1" or (payload.option_id is not None and payload.option_id not in options):
            raise APIError(422, "invalid_answer", "Select an option belonging to this single-select question.")
        answer = payload.option_id
    attempt.responses = {**attempt.responses, item_id: answer}
    attempt.revision += 1


def start_lesson_attempt(db, owner, lesson_id, lesson_revision, timestamp, freeze):
    active = db.scalars(select(Attempt).where(
        Attempt.enrollment_id == owner, Attempt.status == "in_progress", Attempt.lesson_id == lesson_id,
    ).order_by(Attempt.started_at.desc(), Attempt.id.desc()).with_for_update()).all()
    for item in active:
        expire_if_due(item, timestamp)
    attempt = next((item for item in active if item.status == "in_progress"), None)
    if attempt is not None:
        return attempt
    return new_lesson_attempt(db, owner, lesson_id, lesson_revision, timestamp, freeze)


def new_lesson_attempt(db, owner, lesson_id, lesson_revision, timestamp, freeze):
    attempt = Attempt(id=str(uuid.uuid4()), enrollment_id=owner, status="in_progress", lesson_id=lesson_id,
                      lesson_revision=lesson_revision, revision=0, started_at=timestamp, deadline_at=timestamp + LESSON_ATTEMPT_SECONDS,
                      snapshot=freeze(), responses={})
    db.add(attempt)
    db.flush()
    return attempt


def content_for(lesson_id, lesson_by_id=None):
    content = (LESSON_BY_ID if lesson_by_id is None else lesson_by_id).get(lesson_id)
    if content is None:
        raise APIError(404, "lesson_not_found", "Lesson not found.")
    return content


def learning_state(db, enrollment_id, timestamp, *, projected=False):
    completions = {record.lesson_id: record for record in db.scalars(select(Completion).where(Completion.enrollment_id == enrollment_id))}
    attempts = list(db.scalars(select(Attempt).where(Attempt.enrollment_id == enrollment_id).order_by(Attempt.started_at.desc(), Attempt.id.desc())))
    for attempt in attempts:
        if projected:
            db.expunge(attempt)
        expire_if_due(attempt, timestamp)
    return completions, attempts


def completed_activity_ids(db, enrollment_id):
    studied = set(db.scalars(select(Completion.lesson_id).where(Completion.enrollment_id == enrollment_id)))
    submitted = set(db.scalars(select(Attempt.lesson_id).where(Attempt.enrollment_id == enrollment_id, Attempt.status == "submitted")))
    return studied & submitted


def exercise_draft_view(row, case_state=None):
    return {"manifest": row.manifest, "revision": row.revision, "exercise_revision": row.exercise_revision,
            "diagnosis": case_state.diagnosis if case_state else None,
            "updated_at": iso(row.updated_at)}


def exercise_summary(row):
    return {"id": row.id, "exercise_id": row.exercise_id, "title": row.title, "checked_at": iso(row.checked_at),
            "exercise_revision": row.exercise_revision, "grader_revision": row.grader_revision,
            "label": "manifest checked", "score": row.score, "total": row.total}


def create_app(url: str | None = None, origins: set[str] | None = None, pack_revision: int | None = None) -> FastAPI:
    selected_pack = get_pack(pack_revision)
    exercises = load_exercises(selected_pack, CURRICULUM)
    checkpoint_cases = outage.load_cases() if selected_pack["revision"] >= 3 else {}
    recheck_cases = outage.load_cases(outage.RECHECK_CATALOG) if checkpoint_cases and outage.RECHECK_CATALOG.is_dir() else {}
    # Keep the independent check out of the lesson practice catalog.
    review_sources = {source for source, objective in followups.SOURCE_OBJECTIVES.items()
                      if source in exercises and followups.TEMPLATES[objective] in exercises}
    catalog_exercises = [task for key, task in exercises.items() if key not in COACH_EXERCISE_IDS]
    catalog_lessons = selected_pack["lessons"]
    lesson_by_id = {lesson["id"]: lesson for lesson in catalog_lessons}
    api = FastAPI(title="CloudForge AI local learning API", version="0.5.0")
    export_signing_key = secrets.token_bytes(32)
    api.state.content_pack = selected_pack
    api.state.engine = make_engine(url or config.database_url())
    api.state.allowed_origins = origins if origins is not None else config.allowed_origins()
    api.state.beta_invites_enabled = config.beta_invites_enabled()
    api.state.cookie_secure = os.getenv("CLOUDFORGE_COOKIE_SECURE", "false").lower() == "true"

    def request_cka_operator_enrollment(db, request, *, mutate=False):
        return request_cka_enrollment(db, request, mutate=mutate, operator=True)

    admin_center.register(api, session_from_request, APIError, lambda: now(), iso)
    mock_exam.register(api, request_cka_operator_enrollment, APIError)

    def coach_transaction():
        # Coaches must only offer cases installed in this app's published catalog.
        return write_session(api.state.engine, info={"service_case": exercises.get(service_case.ID)})

    def render_study_plan(db, plan, completed_ids, reservations=None):
        source_ids = {entry["source_attempt_id"] for entry in plan.entries if entry.get("source_attempt_id")}
        review_titles = {}
        if source_ids:
            rows = db.execute(select(Attempt.id, Attempt.lesson_id, Attempt.lesson_revision).where(
                Attempt.enrollment_id == plan.enrollment_id, Attempt.id.in_(source_ids),
            )).all()
            review_titles = {row.id: historical_lesson_title(row.lesson_id, row.lesson_revision) for row in rows}
        if reservations is None:
            reservations = list(coach_blocks.reservations(db, plan.enrollment_id))
        return plan_view(plan, completed_ids, catalog_lessons, review_titles, reservations)

    @api.middleware("http")
    async def private_responses(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = (
            "private, no-store" if "/export/" in request.url.path else "no-store"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @api.exception_handler(live_lab.LiveLabError)
    @api.exception_handler(overlay.OverlayError)
    @api.exception_handler(APIError)
    async def api_error(_request, exc):
        body = {"code": exc.code, "message": exc.message}
        if exc.details is not None:
            body["details"] = exc.details
        return JSONResponse(body, status_code=exc.status)

    @api.exception_handler(RequestValidationError)
    async def validation_error(_request, exc):
        # Never echo invalid password or other submitted field values.
        details = [{"location": list(e["loc"]), "message": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse({"code": "invalid_request", "message": "Check the request fields.", "details": details}, status_code=422)

    @api.exception_handler(StarletteHTTPException)
    async def http_error(_request, exc):
        code = "route_not_found" if exc.status_code == 404 else "http_error"
        return JSONResponse({"code": code, "message": str(exc.detail)}, status_code=exc.status_code, headers=exc.headers)

    @api.exception_handler(IntegrityError)
    async def integrity_error(_request, _exc):
        return JSONResponse({"code": "conflict", "message": "State changed. Refresh and retry."}, status_code=409)

    @api.exception_handler(DBAPIError)
    async def database_error(_request, _exc):
        return JSONResponse({"code": "database_unavailable", "message": "The database is unavailable or needs initialization."}, status_code=503)

    @api.get("/health", response_model=HealthResponse)
    def health():
        with Session(api.state.engine) as db:
            version = db.get(SchemaVersion, 1)
            if not version or version.version != SCHEMA_VERSION:
                raise APIError(503, "schema_unavailable", "Initialize the supported database schema.")
        return {"status": "ok"}

    @api.get("/v1/auth/session", response_model=SessionResponse)
    def get_session(request: Request, response: Response):
        with write_session(api.state.engine) as db:
            record = session_from_request(db, request)
            if record is None:
                record = new_session(db, request, response)
            return session_view(db, record, beta_enabled=api.state.beta_invites_enabled)

    @api.post("/v1/auth/setup", response_model=SessionResponse)
    def setup(payload: SetupInput, request: Request, response: Response):
        with write_session(api.state.engine) as db:
            record = mutation_session(db, request, required=False)
            # Lock an existing singleton row even before the first owner exists.
            db.scalar(select(SchemaVersion).where(SchemaVersion.id == 1).with_for_update())
            if db.scalar(select(User.id).limit(1)) is not None:
                raise APIError(409, "already_configured", "The owner account already exists. Sign in instead.")
            user = User(
                id=str(uuid.uuid4()), owner_slot=1, email=payload.email,
                display_name=payload.display_name, password_hash=HASHER.hash(payload.password),
            )
            user._cka_package_revision = selected_pack["revision"]
            db.add(user)
            db.flush()
            record = new_session(db, request, response, user.id, record)
            return session_view(db, record, beta_enabled=api.state.beta_invites_enabled)

    @api.post("/v1/auth/beta-invitations/redeem", status_code=204)
    def redeem_beta_invitation(payload: RedeemBetaInvitation, request: Request):
        if not api.state.beta_invites_enabled:
            raise APIError(404, "beta_unavailable", "Beta invitations are unavailable.")
        with write_session(api.state.engine) as db:
            visitor = mutation_session(db, request, required=False)
            if visitor.user_id:
                raise APIError(409, "sign_out_required", "Sign out before redeeming an invitation.")
            client = request.client.host if request.client else "local"
            outcome = beta_access.redeem(db, payload, client, clock=now, pack_revision=selected_pack["revision"],
                                         hash_password=HASHER.hash)
        if outcome == "limited":
            raise APIError(429, "invitation_limited", "Too many invitation attempts. Try again in a minute.")
        if outcome != "redeemed":
            raise APIError(400, "invitation_invalid", "This invitation could not be used. Check the email and code or contact the operator.")
        return Response(status_code=204)

    @api.post("/v1/auth/beta-recovery/redeem", status_code=204)
    def redeem_beta_recovery(payload: RedeemBetaRecovery, request: Request):
        if not api.state.beta_invites_enabled:
            raise APIError(404, "beta_unavailable", "Beta password recovery is unavailable.")
        with write_session(api.state.engine) as db:
            visitor = mutation_session(db, request, required=False)
            if visitor.user_id:
                raise APIError(409, "sign_out_required", "Sign out before using a recovery code.")
            client = request.client.host if request.client else "local"
            outcome = beta_access.redeem_recovery(db, payload, client, clock=now, hash_password=HASHER.hash)
        if outcome == "limited":
            raise APIError(429, "recovery_limited", "Too many recovery attempts. Try again in a minute.")
        if outcome != "redeemed":
            raise APIError(400, "recovery_invalid", "This recovery code could not be used. Check the email and code or contact the operator.")
        return Response(status_code=204)

    @api.post("/v1/auth/login", response_model=SessionResponse)
    def login(payload: LoginInput, request: Request, response: Response):
        denied = None
        result = None
        with write_session(api.state.engine) as db:
            record = mutation_session(db, request, required=False)
            db.scalar(select(SchemaVersion).where(SchemaVersion.id == 1).with_for_update())
            timestamp = now()
            key = request.client.host if request.client else "local"
            limit = db.get(LoginLimit, key)
            if limit is None:
                limit = LoginLimit(key=key, failures=0, window_started=timestamp, blocked_until=0)
                db.add(limit)
            if limit.blocked_until > timestamp:
                denied = APIError(429, "login_limited", "Too many sign-in attempts. Try again in a minute.")
            else:
                if timestamp - limit.window_started >= 60:
                    limit.failures, limit.window_started, limit.blocked_until = 0, timestamp, 0
                user = db.scalar(select(User).where(User.email == payload.email))
                if user:
                    invitation = beta_access.learner_invitation(db, user.id, lock=True)
                    if invitation and (invitation.revoked_at is not None or not api.state.beta_invites_enabled):
                        user = None
                try:
                    valid = HASHER.verify(user.password_hash if user else DUMMY_HASH, payload.password)
                except (VerificationError, InvalidHashError):
                    valid = False
                if not user or not valid:
                    limit.failures += 1
                    if limit.failures >= 5:
                        limit.blocked_until = timestamp + 60
                    denied = APIError(401, "invalid_credentials", "Email or password is incorrect.")
                else:
                    limit.failures, limit.blocked_until = 0, 0
                    if HASHER.check_needs_rehash(user.password_hash):
                        user.password_hash = HASHER.hash(payload.password)
                    record = new_session(db, request, response, user.id, record)
                    result = session_view(db, record, beta_enabled=api.state.beta_invites_enabled)
        if denied:
            raise denied
        return result

    @api.post("/v1/auth/logout", response_model=SessionResponse)
    def logout(request: Request, response: Response):
        with write_session(api.state.engine) as db:
            record = mutation_session(db, request, required=False)
            return session_view(db, new_session(db, request, response, previous=record),
                                beta_enabled=api.state.beta_invites_enabled)

    @api.get("/v1/lesson", response_model=LessonResponse)
    def lesson(request: Request):
        return lesson_detail(DEFAULT_LESSON_ID, request)

    @api.get("/v1/lessons", response_model=LessonCatalogResponse)
    def catalog(request: Request, projected: bool = False):
        with (Session(api.state.engine) if projected else write_session(api.state.engine)) as db:
            enrollment_id = request_cka_enrollment(db, request)
            if not projected:
                lock_owner(db, enrollment_id)
            completions, attempts = learning_state(db, enrollment_id, now(), projected=projected)
            summaries = []
            for content in catalog_lessons:
                record = completions.get(content["id"])
                lesson_attempts = [attempt for attempt in attempts if attempt.lesson_id == content["id"]]
                closed = [attempt for attempt in lesson_attempts if attempt.status != "in_progress"]
                active = next((attempt for attempt in lesson_attempts if attempt.status == "in_progress"), None)
                summaries.append({
                    **{key: content[key] for key in ("id", "revision", "title", "subtitle", "minutes", "domain", "domain_id", "objective_ids", "supporting_objective_ids", "mapping_note", "prerequisite_ids")},
                    "completed": record is not None, "completed_at": iso(record.completed_at) if record else None,
                    "question_count": 5, "best_score": max((attempt.score for attempt in closed), default=None),
                    "attempt_count": len(closed), "active_attempt_id": active.id if active else None,
                })
            return {"lessons": summaries}

    @api.get("/v1/cka/snapshots/{lab_id}/walkthrough", response_class=PlainTextResponse)
    def snapshot_walkthrough(lab_id: str, request: Request):
        with Session(api.state.engine) as db:
            request_cka_enrollment(db, request)
        if lab_id not in snapshot_guides.REVIEW_HEADINGS:
            raise APIError(404, "unknown_snapshot", "This snapshot exercise is unavailable.")
        instructions = snapshot_guides.read_walkthrough(lab_id)
        if instructions is None:
            raise APIError(404, "missing_walkthrough", "The learner walkthrough is unavailable.")
        return instructions

    @api.get("/v1/lessons/{lesson_id}", response_model=LessonResponse)
    def lesson_detail(lesson_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            content = content_for(lesson_id, lesson_by_id)
            completion = db.get(Completion, (enrollment_id, lesson_id))
            links = [{"id": task["id"], "title": task["title"]} for task in catalog_exercises
                     if task["lesson_id"] == lesson_id or task["id"] in content.get("exercise_ids", ())]
            return {**content, "exercises": links, "completed": completion is not None, "completed_at": iso(completion.completed_at) if completion else None}

    @api.put("/v1/lesson/completion", response_model=CompletionResponse)
    def completion(payload: CompletionInput, request: Request):
        return lesson_completion(DEFAULT_LESSON_ID, payload, request)

    @api.put("/v1/lessons/{lesson_id}/completion", response_model=CompletionResponse)
    def lesson_completion(lesson_id: str, payload: CompletionInput, request: Request):
        with coach_transaction() as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            content_for(lesson_id, lesson_by_id)
            lock_owner(db, enrollment_id)
            record = db.get(Completion, (enrollment_id, lesson_id))
            if payload.completed and record is None:
                record = Completion(enrollment_id=enrollment_id, lesson_id=lesson_id, completed_at=now())
                db.add(record)
            elif not payload.completed and record is not None:
                db.delete(record)
                record = None
            coach.activity_saved(db, enrollment_id, lesson_id, activity="lesson")
            return {"completed": record is not None, "completed_at": iso(record.completed_at) if record else None}

    def resume_or_create_attempt(db, owner, lesson_id, content, timestamp):
        return start_lesson_attempt(db, owner, lesson_id, content["revision"], timestamp,
                                    lambda: snapshot_questions(lesson_id, selected_pack["revision"]))

    @api.post("/v1/attempts", response_model=AttemptResponse)
    def create_attempt(payload: CreateAttemptInput, request: Request):
        key = request_key(request)
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            content = content_for(payload.lesson_id, lesson_by_id)
            lock_owner(db, enrollment_id)
            timestamp = now()
            existing = db.scalar(select(IdempotencyRecord).where(
                IdempotencyRecord.enrollment_id == enrollment_id, IdempotencyRecord.key == key,
            ))
            if existing:
                attempt = owned_attempt(db, enrollment_id, existing.attempt_id)
                if attempt.lesson_id != payload.lesson_id:
                    raise APIError(409, "idempotency_conflict", "This request key belongs to a different lesson.")
                expire_if_due(attempt, timestamp)
                return attempt_view(attempt, timestamp)
            attempt = resume_or_create_attempt(db, enrollment_id, payload.lesson_id, content, timestamp)
            db.add(IdempotencyRecord(enrollment_id=enrollment_id, key=key, attempt_id=attempt.id))
            return attempt_view(attempt, timestamp)

    @api.get("/v1/attempts/{attempt_id}", response_model=AttemptResponse)
    def get_attempt(attempt_id: str, request: Request, projected: bool = False):
        with (Session(api.state.engine) if projected else write_session(api.state.engine)) as db:
            enrollment_id = request_cka_enrollment(db, request)
            if projected:
                attempt = db.scalar(select(Attempt).where(Attempt.enrollment_id == enrollment_id, Attempt.id == attempt_id))
                if attempt is None:
                    raise APIError(404, "attempt_not_found", "Practice attempt not found.")
                return attempt_view(attempt, now())
            attempt = owned_attempt(db, enrollment_id, attempt_id)
            timestamp = now()
            expire_if_due(attempt, timestamp)
            return attempt_view(attempt, timestamp)

    @api.put("/v1/attempts/{attempt_id}/responses/{item_id}", response_model=AttemptResponse)
    def save_response(attempt_id: str, item_id: str, payload: ResponseInput, request: Request):
        closed = False
        result = None
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            attempt = owned_attempt(db, enrollment_id, attempt_id)
            timestamp = now()
            expire_if_due(attempt, timestamp)
            if attempt.status != "in_progress":
                closed = True
            else:
                update_answer(attempt, item_id, payload)
                result = attempt_view(attempt, timestamp)
        # Expiration must commit even when the rejected write returns an error.
        if closed:
            raise APIError(409, "attempt_closed", "This attempt is closed. View the saved result.")
        return result

    @api.post("/v1/attempts/{attempt_id}/submit", response_model=AttemptResponse)
    def submit(attempt_id: str, _payload: EmptyInput, request: Request):
        with coach_transaction() as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            attempt = owned_attempt(db, enrollment_id, attempt_id)
            timestamp = now()
            expire_if_due(attempt, timestamp)
            finalize(attempt, "submitted", timestamp)
            coach.activity_saved(db, enrollment_id, attempt.lesson_id, activity="diagnostic")
            return attempt_view(attempt, timestamp)

    @api.get("/v1/live-lab/runs", response_model=LiveLabList, response_model_exclude_unset=True)
    def list_live_labs(request: Request, lab_type: LiveLabType = "service"):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request)
            lock_owner(db, enrollment_id)
            return {"runs": [live_lab.current_view(db, row) for row in live_lab.runs(db, enrollment_id, lab_type)]}

    @api.post("/v1/live-lab/runs", response_model=LiveLabView, response_model_exclude_unset=True)
    def start_live_lab(payload: LiveLabStart, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request, mutate=True)
            return live_lab.current_view(db, live_lab.start(db, enrollment_id, payload.previous_run_id, payload.lab_type))

    @api.get("/v1/live-lab/runs/{run_id}", response_model=LiveLabView, response_model_exclude_unset=True)
    def get_live_lab(run_id: str, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request)
            lock_owner(db, enrollment_id)
            return live_lab.current_view(db, live_lab.owned(db, enrollment_id, run_id))

    @api.get("/v1/live-lab/runs/{run_id}/coach", response_model=PracticalCoachView)
    def coach_live_practical(run_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request)
            return practical_coach.recommendation(db, enrollment_id, run_id)

    practice_path = "/v1/live-lab/runs/{run_id}/results/{event_id}/storage-practice"

    @api.get(practice_path, response_model=StoragePracticeView)
    def get_storage_practice(run_id: str, event_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request)
            return storage_practice.view(db, enrollment_id, run_id, event_id)

    @api.post(practice_path, response_model=StoragePracticeView)
    def link_storage_practice(run_id: str, event_id: str, payload: StoragePracticeAccept, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request, mutate=True)
            return storage_practice.accept(db, enrollment_id, run_id, event_id, payload.expected_storage_run_id)

    service_path = "/v1/live-lab/runs/{run_id}/results/{event_id}/service-practice"

    @api.get(service_path, response_model=ServicePracticeView)
    def get_service_practice(run_id: str, event_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request)
            return service_practice.view(db, enrollment_id, run_id, event_id)

    @api.post(service_path, response_model=ServicePracticeView)
    def accept_service_practice(run_id: str, event_id: str, payload: ServicePracticeAccept, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request, mutate=True)
            return service_practice.accept(db, enrollment_id, run_id, event_id, payload)

    policy_path = "/v1/live-lab/runs/{run_id}/results/{event_id}/policy-practice"

    @api.get(policy_path, response_model=PolicyPracticeView)
    def get_policy_practice(run_id: str, event_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request)
            return policy_practice.view(db, enrollment_id, run_id, event_id, exercise_summary)

    @api.post(policy_path, response_model=PolicyPracticeView)
    def accept_policy_practice(run_id: str, event_id: str, _payload: EmptyInput, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            return policy_practice.view(db, enrollment_id, run_id, event_id, exercise_summary, accept_at=now())

    @api.post("/v1/live-lab/runs/{run_id}/hint", response_model=LiveLabView, response_model_exclude_unset=True)
    def hint_live_practical(run_id: str, _payload: EmptyInput, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request, mutate=True)
            return live_lab.hint(db, enrollment_id, run_id)

    @api.post("/v1/live-lab/runs/{run_id}/prediction", response_model=LiveLabView, response_model_exclude_unset=True)
    def predict_pod_incident(run_id: str, payload: LiveLabPrediction, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request, mutate=True)
            return live_lab.predict(db, enrollment_id, run_id, payload)

    @api.post("/v1/live-lab/runs/{run_id}/diagnosis", response_model=LiveLabView, response_model_exclude_unset=True)
    def diagnose_live_lab(run_id: str, payload: LiveLabDiagnosis, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_operator_enrollment(db, request, mutate=True)
            return live_lab.view(db, live_lab.diagnose(db, enrollment_id, run_id, payload))

    @api.post("/v1/overlay/runs", response_model=OverlayView)
    def start_overlay(payload: OverlayStart, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            row = overlay.start(db, enrollment_id, payload.variant, lesson_by_id)
            return overlay.view(db, row)

    @api.get("/v1/overlay/runs/{run_id}", response_model=OverlayView)
    def get_overlay(run_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            return overlay.view(db, overlay.get_run(db, enrollment_id, run_id))

    @api.put("/v1/overlay/runs/{run_id}/draft", response_model=OverlayView)
    def save_overlay(run_id: str, payload: OverlayDraft, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            row = overlay.get_run(db, enrollment_id, run_id)
            overlay.save_draft(db, row, payload)
            return overlay.view(db, row)

    @api.post("/v1/overlay/runs/{run_id}/check", response_model=OverlayView)
    def check_overlay(run_id: str, payload: OverlayCheck, request: Request):
        # A slow/missing client must not hold a database write lock or consume an attempt.
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            row = overlay.get_run(db, enrollment_id, run_id)
            overlay.ready(row, payload.revision)
            previous = overlay.history(db, row)
            if previous and previous[-1].draft_revision == row.revision:
                return overlay.view(db, row)
            inputs, fixture_revision, variant = row.inputs, row.fixture_revision, row.variant
        evidence = overlay.render(inputs, fixture_revision, variant)
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            row = overlay.get_run(db, enrollment_id, run_id)
            overlay.ready(row, payload.revision)
            previous = overlay.history(db, row)
            if not previous or previous[-1].draft_revision != row.revision:
                overlay.record(db, row, evidence, previous)
            return overlay.view(db, row)

    @api.post("/v1/overlay/runs/{run_id}/hint", response_model=OverlayView)
    def hint_overlay(run_id: str, payload: OverlayHint, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            row = overlay.get_run(db, enrollment_id, run_id)
            overlay.give_hint(db, row, payload.result_id)
            return overlay.view(db, row)

    def course_history(db, owner):
        return list(db.scalars(select(CourseFinal).where(CourseFinal.enrollment_id == owner)
                               .order_by(CourseFinal.number.desc())))

    def owned_final(db, owner, attempt_id):
        row = db.scalar(select(CourseFinal).where(CourseFinal.enrollment_id == owner, CourseFinal.id == attempt_id))
        if row is None:
            raise APIError(404, "final_not_found", "Course final attempt not found.")
        return row

    @api.get("/v1/course", response_model=CourseView)
    def course_view(request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            lock_owner(db, enrollment_id)
            completions, attempts = learning_state(db, enrollment_id, now())
            return course.outline(db, enrollment_id, selected_pack, CURRICULUM, completions, attempts,
                                  course_history(db, enrollment_id))

    @api.put("/v1/course/resume", status_code=204)
    def save_course_position(payload: CourseResumeInput, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            content_for(payload.lesson_id, lesson_by_id)
            course.set_position(db, enrollment_id, payload.kind, payload.lesson_id)
            return Response(status_code=204)

    @api.post("/v1/course/finals", response_model=CourseFinalView)
    def start_course_final(payload: FinalStart, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            finals = course_history(db, enrollment_id)
            latest = finals[0] if finals else None
            if latest and latest.result is None:
                course.set_position(db, enrollment_id, "final", latest.id)
                return course_final.view(latest)
            if payload.previous_attempt_id != (latest.id if latest else None):
                raise APIError(409, "final_changed", "Reopen the course to retry from your latest final.")
            bank = course_final.load_bank(selected_pack, CURRICULUM)
            row = CourseFinal(id=str(uuid.uuid4()), enrollment_id=enrollment_id, number=len(finals) + 1, revision=0,
                              snapshot=course_final.assignment(bank, selected_pack, finals), responses={}, manifests={})
            db.add(row)
            course.set_position(db, enrollment_id, "final", row.id)
            return course_final.view(row)

    @api.get("/v1/course/finals/{attempt_id}", response_model=CourseFinalView)
    def get_course_final(attempt_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            return course_final.view(owned_final(db, enrollment_id, attempt_id))

    @api.put("/v1/course/finals/{attempt_id}/draft", response_model=CourseFinalView)
    def save_course_final(attempt_id: str, payload: FinalDraft, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            row = owned_final(db, enrollment_id, attempt_id)
            if row.result is not None or payload.revision != row.revision:
                raise APIError(409, "final_changed", "Reopen this final before saving changes.")
            try:
                course_final.save_draft(row, payload)
            except ValueError as exc:
                raise APIError(422, "invalid_final_draft", str(exc))
            course.set_position(db, enrollment_id, "final", row.id)
            return course_final.view(row)

    @api.post("/v1/course/finals/{attempt_id}/submit", response_model=CourseFinalView)
    def submit_course_final(attempt_id: str, payload: FinalSubmit, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            row = owned_final(db, enrollment_id, attempt_id)
            if row.result is None:
                if payload.revision != row.revision:
                    raise APIError(409, "final_changed", "Reopen this final before submitting the saved draft.")
                course_final.grade(row)
                course.set_position(db, enrollment_id, "final", row.id)
            return course_final.view(row)

    @api.get("/v1/progress", response_model=ProgressResponse)
    def progress(request: Request, projected: bool = False):
        with (Session(api.state.engine) if projected else write_session(api.state.engine)) as db:
            enrollment_id = request_cka_enrollment(db, request)
            if not projected:
                lock_owner(db, enrollment_id)
            timestamp = now()
            completions, attempts = learning_state(db, enrollment_id, timestamp, projected=projected)
            completion = completions.get(DEFAULT_LESSON_ID)
            closed = [a for a in attempts if a.status != "in_progress"]
            active = next((a for a in attempts if a.status == "in_progress"), None)
            return {
                "lesson_completed": completion is not None,
                "completed_at": iso(completion.completed_at) if completion else None,
                "attempt_count": len(closed), "best_score": max((a.score for a in closed), default=None),
                "total_questions": 5,
                "latest_attempt": attempt_view(attempts[0], timestamp) if attempts else None,
                "active_attempt_id": active.id if active else None,
                "practical_evidence": "not_assessed",
                "completed_lessons": len(set(completions) & set(lesson_by_id)),
                "total_lessons": len(catalog_lessons), "available_questions": len(selected_pack["questions"]),
            }

    def history_summary(attempt):
        return {
            "id": attempt.id, "lesson_id": attempt.lesson_id,
            "lesson_title": historical_lesson_title(attempt.lesson_id, attempt.lesson_revision),
            "status": attempt.status, "submitted_at": iso(attempt.submitted_at),
            "score": attempt.score, "total": 5,
        }

    @api.get("/v1/practice-history", response_model=PracticeHistoryResponse)
    def practice_history(request: Request, projected: bool = False):
        with (Session(api.state.engine) if projected else write_session(api.state.engine)) as db:
            enrollment_id = request_cka_enrollment(db, request)
            if not projected:
                lock_owner(db, enrollment_id)
            timestamp = now()
            overdue_query = select(Attempt).where(
                Attempt.enrollment_id == enrollment_id, Attempt.status == "in_progress", Attempt.deadline_at <= timestamp)
            extra = []
            for attempt in db.scalars(overdue_query if projected else overdue_query.with_for_update()):
                if projected:
                    db.expunge(attempt)
                expire_if_due(attempt, timestamp)
                if projected:
                    extra.append(attempt)
            if not projected:
                db.flush()
            # History needs metadata only, not a lifetime of private grading snapshots.
            closed = db.execute(select(
                Attempt.id, Attempt.lesson_id, Attempt.lesson_revision, Attempt.status, Attempt.submitted_at, Attempt.score,
            ).where(
                Attempt.enrollment_id == enrollment_id, Attempt.status.in_(("submitted", "expired")),
            ).order_by(Attempt.submitted_at.desc(), Attempt.id.desc())).all()
            if extra:
                closed = sorted([*closed, *extra], key=lambda row: (row.submitted_at, row.id), reverse=True)
            return {"attempts": [history_summary(row) for row in closed]}

    @api.get("/v1/objectives", response_model=ObjectiveMapResponse)
    def objectives(request: Request, projected: bool = False):
        with (Session(api.state.engine) if projected else write_session(api.state.engine)) as db:
            enrollment_id = request_cka_enrollment(db, request)
            if not projected:
                lock_owner(db, enrollment_id)
            completions, attempts = learning_state(db, enrollment_id, now(), projected=projected)
            started = {attempt.lesson_id for attempt in attempts}
            objective_map = objective_projection(selected_pack, completions, started)
            for domain in objective_map["domains"]:
                for outcome in domain["objectives"]:
                    links = [{"id": task["id"], "title": task["title"]} for task in catalog_exercises if task["objective_id"] == outcome["id"]]
                    outcome.update(exercises=links, exercise_count=len(links))
            return objective_map

    @api.get("/v1/certifications/releases", response_model=CertificationReleaseCatalog)
    def list_certification_releases(request: Request):
        with Session(api.state.engine) as db:
            session_from_request(db, request, required=True)
        try:
            return packages.catalog(packages.registry_path())
        except (OSError, ValueError, KeyError, sqlite3.Error):
            raise APIError(503, "catalog_unavailable", "The certification release catalog could not be read.")

    @api.get("/v1/objectives/{objective_id}/evidence", response_model=ObjectiveEvidenceView)
    def read_objective_evidence(objective_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            if objective_id not in objective_evidence.OBJECTIVES:
                raise APIError(404, "objective_evidence_not_found", "Evidence detail is unavailable for this objective.")
            return objective_evidence.project(db, enrollment_id, objective_id, selected_pack, catalog_exercises, now())

    def selected_export(objective_id, payload, request):
        with Session(api.state.engine) as db:
            # Both requests are explicit owner actions and require same-origin
            # CSRF protection. Resolution and preview binding are read-only.
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            enrollment = db.get(Enrollment, enrollment_id)
            if enrollment is None:
                raise APIError(404, "export_pair_unavailable", "This evidence pair is unavailable.")
            try:
                text = evidence_export.selected_text(db, enrollment, objective_id, payload)
            except evidence_export.PairUnavailable:
                raise APIError(404, "export_pair_unavailable", "This evidence pair is unavailable.") from None
            return text, evidence_export.token(export_signing_key, enrollment, [objective_id, payload.miss_id, payload.resolution_id], text)

    @api.post("/v1/objectives/{objective_id}/evidence/export/preview", response_model=ObjectiveExportPreview)
    def preview_objective_export(objective_id: str, payload: ObjectiveExportSelection, request: Request):
        text, token = selected_export(objective_id, payload, request)
        return {"json_text": text, "preview_token": token}

    @api.post("/v1/objectives/{objective_id}/evidence/export/download", response_model=ObjectiveExportDocument)
    def download_objective_export(objective_id: str, payload: ObjectiveExportDownload, request: Request):
        text, token = selected_export(objective_id, payload, request)
        return evidence_export.attachment(text, payload.preview_token, token, evidence_export.FILENAME)

    def owned_followup(db, owner, review_id):
        row = db.get(FollowupReview, review_id)
        if row is None or row.enrollment_id != owner or row.source_exercise_id not in review_sources:
            raise APIError(404, "review_not_found", "This follow-up review could not be found.")
        return row

    def scheduled_review(db, owner, review_id):
        delayed = db.get(OutageReview, review_id)
        if delayed and delayed.enrollment_id == owner:
            return delayed
        return owned_followup(db, owner, review_id)

    def current_exercise(db, owner, exercise_id, *, read_only=False):
        if exercise_id.startswith(followups.PREFIX):
            row = owned_followup(db, owner, exercise_id[len(followups.PREFIX):])
            try:
                followups.expose(row, followups.today(now()), read_only=read_only)
            except ValueError as error:
                raise APIError(409, "review_unavailable", str(error)) from error
            template = followups.TEMPLATES[followups.SOURCE_OBJECTIVES[row.source_exercise_id]]
            return {**exercises[template], "id": exercise_id}
        exercise = exercises.get(exercise_id)
        if exercise is None or exercise_id in followups.TEMPLATES.values():
            raise APIError(404, "exercise_not_found", "The exercise could not be found.")
        return exercise

    @api.get("/v1/exercises/{exercise_id}", response_model=ExerciseWorkspaceResponse)
    def exercise_workspace(exercise_id: str, request: Request):
        tracked = exercise_id.startswith(followups.PREFIX)
        with (write_session(api.state.engine) if tracked else Session(api.state.engine)) as db:
            enrollment_id = request_cka_enrollment(db, request)
            if tracked:
                lock_owner(db, enrollment_id)
            exercise = current_exercise(db, enrollment_id, exercise_id, read_only=True)
            draft = db.get(ExerciseDraft, (enrollment_id, exercise_id))
            history = db.scalars(select(ExerciseResult).options(defer(ExerciseResult.snapshot)).where(
                ExerciseResult.enrollment_id == enrollment_id, ExerciseResult.exercise_id == exercise_id,
            ).order_by(ExerciseResult.draft_revision.desc()))
            state = service_case.progress(db, enrollment_id, exercise) if "fixture" in exercise else None
            draft_state = state
            if draft and "fixture" in exercise and draft.exercise_revision != exercise["revision"]:
                draft_state = service_case.progress(db, enrollment_id, {**exercise, "revision": draft.exercise_revision})
            return {"exercise": exercise, "draft": exercise_draft_view(draft, draft_state) if draft else None,
                    "case": service_case.view(exercise["fixture"], state) if "fixture" in exercise else None,
                    "results": [exercise_summary(row) for row in history]}

    def writable_case(db, request, exercise_id, revision):
        enrollment_id = request_cka_enrollment(db, request, mutate=True)
        lock_owner(db, enrollment_id)
        exercise = current_exercise(db, enrollment_id, exercise_id)
        if "fixture" not in exercise:
            raise APIError(404, "case_not_found", "The troubleshooting case could not be found.")
        if exercise["revision"] != revision:
            raise APIError(409, "exercise_changed", "Reload the updated case before continuing.")
        return exercise, service_case.progress(db, enrollment_id, exercise, create=True)

    @api.post("/v1/exercises/{exercise_id}/inspect", response_model=ServiceCaseView)
    def inspect_case(exercise_id: str, payload: InspectCase, request: Request):
        with write_session(api.state.engine) as db:
            exercise, state = writable_case(db, request, exercise_id, payload.exercise_revision)
            if payload.evidence_id not in state.inspected:
                state.inspected = [*state.inspected, payload.evidence_id]
            return service_case.view(exercise["fixture"], state)

    @api.post("/v1/exercises/{exercise_id}/hint", response_model=ServiceCaseView)
    def hint_for_case(exercise_id: str, payload: RequestCaseHint, request: Request):
        with write_session(api.state.engine) as db:
            exercise, state = writable_case(db, request, exercise_id, payload.exercise_revision)
            try:
                service_case.record_hint(db, state, exercise, payload.result_id)
            except ValueError as error:
                raise APIError(409, "case_hint_unavailable", str(error)) from error
            return service_case.view(exercise["fixture"], state)

    @api.put("/v1/exercises/{exercise_id}/draft", response_model=ExerciseDraftView)
    def save_exercise_draft(exercise_id: str, payload: SaveExerciseDraft, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            exercise = current_exercise(db, enrollment_id, exercise_id)
            draft = db.get(ExerciseDraft, (enrollment_id, exercise_id))
            if payload.exercise_revision != exercise["revision"]:
                raise APIError(409, "exercise_changed", "The exercise changed. Reload its instructions before saving.")
            if payload.revision != (draft.revision if draft else 0):
                raise APIError(409, "draft_changed", "This draft changed. Reload the saved revision before editing.")
            state = None
            diagnosis_changed = False
            if "fixture" in exercise:
                state = service_case.progress(db, enrollment_id, exercise, create=True)
                if "diagnosis" in payload.model_fields_set:
                    diagnosis_changed = state.diagnosis != payload.diagnosis
                    state.diagnosis = payload.diagnosis
            elif payload.diagnosis is not None:
                raise APIError(422, "unexpected_diagnosis", "A diagnosis belongs to a troubleshooting case.")
            if draft is None:
                draft = ExerciseDraft(enrollment_id=enrollment_id, exercise_id=exercise_id, revision=0)
                db.add(draft)
            if draft.manifest != payload.manifest or draft.exercise_revision != exercise["revision"] or diagnosis_changed:
                draft.manifest = payload.manifest
                draft.exercise_revision = exercise["revision"]
                draft.revision += 1
                draft.updated_at = now()
            return exercise_draft_view(draft, state)

    @api.post("/v1/exercises/{exercise_id}/check", response_model=ExerciseResultView)
    def check_exercise(exercise_id: str, payload: CheckExerciseDraft, request: Request):
        with coach_transaction() as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            practice_source = payload.policy_practice_source
            if practice_source:
                policy_practice.require_accepted(db, enrollment_id, exercise_id, practice_source)
            # An identical retry returns its original snapshot even after an edit or update.
            existing = db.scalar(select(ExerciseResult).where(
                ExerciseResult.enrollment_id == enrollment_id, ExerciseResult.exercise_id == exercise_id,
                ExerciseResult.draft_revision == payload.draft_revision,
            ))
            if existing is not None and existing.exercise_revision == payload.exercise_revision:
                if practice_source:
                    policy_practice.attach(db, practice_source, existing, reused=True, at=now(),
                                           current_revision=exercises.get(exercise_id, {}).get("revision"))
                return {**exercise_summary(existing), **existing.snapshot}
            exercise = current_exercise(db, enrollment_id, exercise_id)
            draft = db.get(ExerciseDraft, (enrollment_id, exercise_id))
            if (draft is None or draft.revision != payload.draft_revision
                    or payload.exercise_revision != exercise["revision"] or draft.exercise_revision != exercise["revision"]):
                raise APIError(409, "draft_changed", "Review and save your draft for the current exercise before checking.")
            is_followup = exercise_id.startswith(followups.PREFIX)
            grader_id = followups.TEMPLATES[exercise["objective_id"]] if is_followup else exercise_id
            grader = GRADERS[grader_id, exercise["grader_revision"]]
            review = owned_followup(db, enrollment_id, exercise_id[len(followups.PREFIX):]) if is_followup else None
            case_snapshot = {}
            if "fixture" in exercise:
                state = service_case.progress(db, enrollment_id, exercise)
                feedback, diagnostic = grader.check(draft.manifest, exercise["requirements"],
                    fixture=exercise["fixture"], diagnosis=state.diagnosis if state else None)
                passed = all(row["passed"] for row in feedback)
                outcome = followups.service_pass(db, review) if review and passed else None
                case_snapshot["case"] = service_case.result_view(db, enrollment_id, exercise, state, passed, review_outcome=outcome)
            else:
                feedback, diagnostic = grader.check(draft.manifest, exercise["requirements"])
            instructions = exercise["instructions"]
            if exercise.get("input_notice"):
                instructions = exercise["input_notice"] + "\n\n" + instructions
            result = ExerciseResult(
                id=str(uuid.uuid4()), enrollment_id=enrollment_id, exercise_id=exercise_id,
                draft_revision=draft.revision, exercise_revision=exercise["revision"],
                grader_revision=exercise["grader_revision"], title=exercise["title"], checked_at=now(),
                score=sum(row["passed"] for row in feedback), total=len(feedback),
                snapshot={**case_snapshot, "manifest": draft.manifest, "instructions": instructions,
                          "feedback": feedback, "diagnostic": diagnostic},
            )
            db.add(result)
            if practice_source:
                db.flush()
                policy_practice.attach(db, practice_source, result, reused=False, at=result.checked_at,
                                       current_revision=exercise["revision"])
            elif review:
                db.flush()
                followups.record_check(db, review, result)
                coach.sync_all_reviews(db, enrollment_id, followups.today(result.checked_at), review_sources)
            else:
                coach.activity_saved(db, enrollment_id, exercise_id, result, review_sources=review_sources)
            return {**exercise_summary(result), **result.snapshot}

    def owned_exercise_result(db, owner, result_id):
        result = db.scalar(select(ExerciseResult).where(
            ExerciseResult.id == result_id, ExerciseResult.enrollment_id == owner,
        ))
        if result is None:
            raise APIError(404, "result_not_found", "The saved exercise result could not be found.")
        return result

    @api.get("/v1/exercise-results/{result_id}", response_model=ExerciseResultView)
    def read_exercise_result(result_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            result = owned_exercise_result(db, enrollment_id, result_id)
            return {**exercise_summary(result), **result.snapshot}

    @api.get("/v1/exercise-results/{result_id}/connection-comparison", response_model=NetworkPolicyComparison)
    def saved_connection_comparison(result_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            owned_exercise_result(db, enrollment_id, result_id)
            saved = db.get(PolicyConnectionComparison, result_id)
            if saved is None:
                raise APIError(404, "comparison_not_found", "No connection comparison has been requested for this check.")
            return saved.answer

    @api.get("/v1/exercise-results/{result_id}/connection-comparison/draft-preview", response_model=NetworkPolicyDraftPreview)
    def preview_draft_connection(result_id: str, request: Request, draft_revision: int = Query(ge=1)):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            result = owned_exercise_result(db, enrollment_id, result_id)
            saved = db.get(PolicyConnectionComparison, result.id)
            if saved is None:
                raise APIError(404, "comparison_not_found", "No connection comparison has been requested for this check.")
            comparison = NetworkPolicyComparison.model_validate(saved.answer)
            if comparison.status != "demonstrated" or comparison.connection is None:
                raise APIError(409, "no_connection", "The saved comparison has no concrete connection to preview.")
            draft = db.get(ExerciseDraft, (enrollment_id, result.exercise_id))
            if draft is None or draft.revision != draft_revision:
                raise APIError(409, "draft_conflict", "Reopen the current saved draft to preview its latest revision.")
            return connection_comparisons.preview_draft(comparison, draft)

    @api.post("/v1/exercise-results/{result_id}/connection-comparison", response_model=NetworkPolicyComparison)
    def request_connection_comparison(result_id: str, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            result = owned_exercise_result(db, enrollment_id, result_id)
            saved = db.get(PolicyConnectionComparison, result.id)
            if saved is not None:
                return saved.answer
            if not connection_comparisons.eligible(result):
                raise APIError(409, "ineligible_comparison", "This check needs a source or port miss with passing destination and ingress direction.")
            answer = connection_comparisons.compare(result)
            repair_miss_id = None
            if answer.status == "demonstrated":
                latest = db.scalar(select(ExerciseResult).where(
                    ExerciseResult.enrollment_id == enrollment_id, ExerciseResult.exercise_id == result.exercise_id
                ).order_by(ExerciseResult.draft_revision.desc()).limit(1))
                if latest.score < latest.total:
                    repair_miss_id = latest.id
            db.add(PolicyConnectionComparison(result_id=result.id, repair_miss_id=repair_miss_id,
                                              answer=answer.model_dump()))
            return answer

    @api.post("/v1/exercise-results/{result_id}/explanation/{requirement_id}", response_model=SavedResultExplanation)
    def explain_exercise_result(result_id: str, requirement_id: str, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            result = owned_exercise_result(db, enrollment_id, result_id)
            failed = next((row for row in result.snapshot["feedback"]
                           if row["id"] == requirement_id and row["passed"] is False), None)
            if failed is None:
                raise APIError(404, "finding_not_found", "This saved check has no missed requirement with that ID.")
            answer = result_explanations.explain(result, failed)
            if answer["status"] == "explained":
                result_explanations.record_assistance(db, result, answer["action"])
            return answer

    @api.post("/v1/exercise-results/{result_id}/selector-questions/{question}", response_model=SelectorAnswer)
    def ask_about_selector(result_id: str, question: SelectorQuestion, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            result = owned_exercise_result(db, enrollment_id, result_id)
            failed = selector_notes.selector_miss(result)
            if failed is None:
                raise APIError(404, "finding_not_found", "This saved check has no eligible inventory Service selector miss.")
            answer = selector_questions.answer(result, failed, question)
            if answer.status == "explained":
                result_explanations.record_assistance(db, result, service_case.HINTS[failed["finding"]])
            return answer

    def note_view(note):
        return {"id": note.id, "text": note.text, "result_id": note.result_id, "exercise_id": service_case.ID,
                "question": note.question, "failure_type": note.failure_type, "evidence": note.evidence,
                "citation": note.evidence["citation"], "created_at": iso(note.created_at),
                "updated_at": iso(note.updated_at), "revision": note.revision}

    def owned_note(db, enrollment_id, note_id):
        note = db.scalar(select(SelectorNote).where(SelectorNote.id == note_id, SelectorNote.enrollment_id == enrollment_id))
        if note is None:
            raise APIError(404, "note_not_found", "This note could not be found.")
        return note

    @api.post("/v1/exercise-results/{result_id}/selector-questions/{question}/note", response_model=SelectorNoteView)
    def save_selector_note(result_id: str, question: SelectorQuestion, payload: SaveSelectorNote, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            result = owned_exercise_result(db, enrollment_id, result_id)
            existing = db.scalar(select(SelectorNote).where(SelectorNote.enrollment_id == enrollment_id,
                                 SelectorNote.result_id == result_id, SelectorNote.question == question))
            if existing:
                return note_view(existing)
            failed = selector_notes.selector_miss(result)
            if not failed:
                raise APIError(404, "finding_not_found", "This check has no inventory Service selector miss.")
            answer = selector_questions.answer(result, failed, question)
            if answer.status != "explained":
                raise APIError(409, "insufficient_evidence", answer.explanation)
            # The save endpoint must not become a way to obtain a supported
            # answer while the learner's repair still appears unassisted.
            progress = db.get(ServiceCaseProgress, (enrollment_id, result.exercise_id, result.exercise_revision))
            if not progress or not any(hint["result_id"] == result_id for hint in progress.hints):
                raise APIError(409, "ask_first", "Ask the selector question before saving its takeaway.")
            timestamp = now()
            note = SelectorNote(id=str(uuid.uuid4()), enrollment_id=enrollment_id, result_id=result_id,
                                question=question, failure_type=failed["finding"], text=payload.text,
                                evidence=answer.model_dump(), created_at=timestamp, updated_at=timestamp, revision=1)
            db.add(note)
            return note_view(note)

    @api.get("/v1/notes", response_model=SelectorNotesList)
    def list_selector_notes(request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            notes = db.scalars(select(SelectorNote).where(SelectorNote.enrollment_id == enrollment_id)
                               .order_by(SelectorNote.created_at.desc(), SelectorNote.id.asc()))
            return {"notes": [note_view(note) for note in notes]}

    @api.get("/v1/notes/{note_id}", response_model=SelectorNoteView)
    def read_selector_note(note_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            return note_view(owned_note(db, enrollment_id, note_id))

    def owned_note_practice(db, enrollment_id, practice_id):
        practice = db.scalar(select(NotePractice).where(NotePractice.id == practice_id, NotePractice.enrollment_id == enrollment_id))
        if practice is None:
            raise APIError(404, "practice_not_found", "This note practice could not be found.")
        return practice

    @api.post("/v1/notes/{note_id}/practice", response_model=NotePracticeView)
    def open_note_practice(note_id: str, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            note = owned_note(db, enrollment_id, note_id)
            return note_practice.view(db, note_practice.open_for_note(db, note))

    @api.get("/v1/note-practices/{practice_id}", response_model=NotePracticeView)
    def get_note_practice(practice_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            return note_practice.view(db, owned_note_practice(db, enrollment_id, practice_id))

    @api.get("/v1/note-practices/{practice_id}/results/{prediction_id}/handoff", response_model=NoteRepairHandoff)
    def prediction_repair_handoff(practice_id: str, prediction_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            practice = owned_note_practice(db, enrollment_id, practice_id)
            prediction = db.scalar(select(NotePracticeResult).where(
                NotePracticeResult.id == prediction_id, NotePracticeResult.practice_id == practice.id))
            if prediction is None:
                raise APIError(404, "prediction_not_found", "This checked prediction could not be found.")
            return note_practice.repair_handoff(db, practice, prediction)

    def write_note_prediction(practice_id, payload, request, *, check):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            practice = owned_note_practice(db, enrollment_id, practice_id)
            pod_ids = {pod["id"] for pod in practice.fixture["pods"]}
            selected = sorted(payload.selected_pod_ids)
            if not pod_ids.issuperset(selected):
                raise APIError(422, "unknown_pod", "Choose Pods shown in this saved snapshot.")
            if check and not selected and not payload.no_pods_match:
                raise APIError(422, "empty_prediction", "Select at least one Pod or choose No Pods match.")
            same = selected == practice.selected_pod_ids and payload.no_pods_match == practice.no_pods_match
            if payload.revision != practice.revision:
                # A retried POST is only a replay if it contains the original
                # checked prediction. Never let a stale tab submit a new one.
                if check:
                    prior = db.scalar(select(NotePracticeResult.snapshot).where(
                        NotePracticeResult.practice_id == practice_id,
                        NotePracticeResult.submitted_revision == payload.revision))
                    if prior and prior["selected_pod_ids"] == selected and prior["no_pods_match"] == payload.no_pods_match:
                        return note_practice.view(db, practice)
                if not check and same:
                    return note_practice.view(db, practice)
                raise APIError(409, "prediction_changed", "This practice changed. Reopen it before saving or checking.")
            if check:
                feedback = note_practice.compare_choices(practice.fixture, selected)
                timestamp = now()
                result_id = str(uuid.uuid4())
                result = {"id": result_id, "checked_at": iso(timestamp), "selected_pod_ids": selected,
                          "no_pods_match": payload.no_pods_match, "correct": not feedback,
                          "outcome": note_practice.outcome(db, practice, not feedback), "feedback": feedback}
                db.add(NotePracticeResult(id=result_id, practice_id=practice_id, submitted_revision=practice.revision,
                                          checked_at=timestamp, snapshot=result))
            if check or not same:
                practice.revision += 1
                practice.selected_pod_ids = selected
                practice.no_pods_match = payload.no_pods_match
            return note_practice.view(db, practice)

    @api.put("/v1/note-practices/{practice_id}/draft", response_model=NotePracticeView)
    def save_note_prediction(practice_id: str, payload: NotePrediction, request: Request):
        return write_note_prediction(practice_id, payload, request, check=False)

    @api.post("/v1/note-practices/{practice_id}/checks", response_model=NotePracticeView)
    def check_note_prediction(practice_id: str, payload: NotePrediction, request: Request):
        return write_note_prediction(practice_id, payload, request, check=True)

    @api.patch("/v1/notes/{note_id}", response_model=SelectorNoteView)
    def edit_selector_note(note_id: str, payload: EditSelectorNote, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            note = owned_note(db, enrollment_id, note_id)
            if note.text != payload.text:
                if payload.revision != note.revision:
                    raise APIError(409, "note_changed", "This note changed. Reopen it before saving your edit.")
                note.text = payload.text
                note.revision += 1
                note.updated_at = now()
            return note_view(note)

    @api.delete("/v1/notes/{note_id}", status_code=204)
    def delete_selector_note(note_id: str, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            db.delete(owned_note(db, enrollment_id, note_id))
        return Response(status_code=204)

    @api.get("/v1/exercise-results/{result_id}/note-suggestion", response_model=NoteSuggestionResponse)
    def read_note_suggestion(result_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            result = owned_exercise_result(db, enrollment_id, result_id)
            match = selector_notes.suggestion(db, result)
            return {"suggestion": {"note": note_view(match[0]), "reason": match[1]} if match else None}

    @api.post("/v1/exercise-results/{result_id}/note-suggestion/dismiss", response_model=NoteSuggestionResponse)
    def dismiss_note_suggestion(result_id: str, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            result = owned_exercise_result(db, enrollment_id, result_id)
            if selector_notes.suggestion(db, result):
                db.add(NoteSuggestionDismissal(enrollment_id=enrollment_id, result_id=result_id))
            return {"suggestion": None}

    @api.get("/v1/coach/followups", response_model=FollowupList)
    def list_followups(request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            rows = list(db.scalars(select(FollowupReview).where(FollowupReview.enrollment_id == enrollment_id,
                                                                 FollowupReview.source_exercise_id.in_(review_sources))))
            rows.extend(db.scalars(select(OutageReview).where(OutageReview.enrollment_id == enrollment_id)))
            rows.sort(key=lambda row: row.id)
            rows.sort(key=lambda row: row.repaired_on, reverse=True)
            day = followups.today(now())
            return {"reviews": [followups.view(row, day) for row in rows]}

    @api.get("/v1/coach/followups/{review_id}", response_model=FollowupView)
    def read_followup(review_id: str, request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            return followups.view(scheduled_review(db, enrollment_id, review_id), followups.today(now()))

    @api.post("/v1/coach/followups/{review_id}", response_model=FollowupView)
    def edit_followup(review_id: str, payload: FollowupCommand, request: Request):
        with coach_transaction() as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            row = scheduled_review(db, enrollment_id, review_id)
            day = followups.today(now())
            try:
                followups.command(row, payload, day)
                coach.sync_all_reviews(db, enrollment_id, day, review_sources)
            except ValueError as error:
                raise APIError(409, "review_changed", str(error)) from error
            return followups.view(row, day)

    def expire_due_coach_attempts(db, owner):
        timestamp = now()
        overdue = select(Attempt).where(Attempt.enrollment_id == owner, Attempt.lesson_id.in_(coach.OBJECTIVE_LESSONS.values()),
                                        Attempt.status == "in_progress", Attempt.deadline_at <= timestamp)
        for attempt in db.scalars(overdue):
            expire_if_due(attempt, timestamp)

    def require_coach_pack(scope=None):
        if scope == coach.TROUBLE and service_case.ID not in exercises:
            raise APIError(404, "coach_unavailable", "The Service troubleshooting case is unavailable in this installation.")
        if coach.LESSON not in lesson_by_id or coach.TRANSFER not in exercises:
            raise APIError(404, "coach_unavailable", "This content pack does not include the configuration coach.")

    @api.get("/v1/coach", response_model=CoachResponse)
    def read_coach(request: Request, scope: CoachScope = coach.WORKLOADS, session_id: str | None = None, projected: bool = False):
        with (Session(api.state.engine) if projected else coach_transaction()) as db:
            enrollment_id = request_cka_enrollment(db, request)
            require_coach_pack(scope if not session_id else None)
            if not projected:
                lock_owner(db, enrollment_id)
                expire_due_coach_attempts(db, enrollment_id)
            if session_id:
                row = db.get(CoachSession, session_id)
                if row is None or row.enrollment_id != enrollment_id:
                    raise APIError(404, "coach_not_found", "This coaching session is unavailable.")
            else:
                row = coach.latest_session(db, enrollment_id, scope)
            if projected:
                return coach.view(row)
            if row and row.status == "active":
                coach.refresh(db, row)
            coach.sync_reviews(db, row, followups.today(now()), review_sources)
            return coach.view(row)

    @api.post("/v1/coach/start", response_model=CoachResponse)
    def start_coach(payload: CoachStart, request: Request):
        with coach_transaction() as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            require_coach_pack(payload.scope)
            lock_owner(db, enrollment_id)
            expire_due_coach_attempts(db, enrollment_id)
            return coach.view(coach.start(db, enrollment_id, now(), review_sources, payload.scope,
                                          legacy_progression="scope" not in payload.model_fields_set))

    @api.post("/v1/coach/session", response_model=CoachResponse)
    def update_coach(payload: CoachCommand, request: Request):
        with coach_transaction() as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            require_coach_pack()
            lock_owner(db, enrollment_id)
            expire_due_coach_attempts(db, enrollment_id)
            row = db.get(CoachSession, payload.session_id)
            if row is None or row.enrollment_id != enrollment_id:
                raise APIError(404, "coach_not_found", "This coaching session is unavailable.")
            day = followups.today(now())
            if row.status == "active":
                coach.refresh(db, row)
            coach.sync_reviews(db, row, day, review_sources)
            if row.revision != payload.revision or row.status != "active":
                raise APIError(409, "coach_changed", "Your coaching session changed. Reopen the saved decision.")
            try:
                coach.command(db, row, payload, now())
                coach.sync_reviews(db, row, day, review_sources)
            except ValueError as exc:
                raise APIError(409, "coach_action_unavailable", str(exc)) from exc
            return coach.view(row)

    @contextmanager
    def block_session(request, *, mutate=False):
        with coach_transaction() as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=mutate)
            lock_owner(db, enrollment_id)
            expire_due_coach_attempts(db, enrollment_id)
            yield db, enrollment_id, followups.today(now())

    def owned_block(db, owner, block_id):
        row = db.get(CoachBlock, block_id)
        if row is None or row.enrollment_id != owner:
            raise APIError(404, "block_not_found", "This study block could not be found.")
        return row

    def dashboard_session(db, owner, session_id):
        session = db.get(CoachSession, session_id)
        if session is None or session.enrollment_id != owner or session.state.get("scope") != coach.DASHBOARD:
            raise APIError(404, "coach_not_found", "This dashboard coaching session could not be found.")
        return session

    def block_decision(db, owner, session, day):
        return coach_blocks.decision_now(db, owner, session, day, review_sources)

    def block_detail(db, owner, row, day):
        session = dashboard_session(db, owner, row.session_id)
        current = block_decision(db, owner, session, day) if row.status == "scheduled" else None
        return coach_blocks.view(row, current)

    def block_proposal(db, owner, session, day):
        require_coach_pack()
        if session.status != "active":
            raise APIError(409, "coach_changed", "Open an active dashboard recommendation to plan a block.")
        coach.refresh(db, session)
        coach.sync_reviews(db, session, day, review_sources)
        state = session.state
        decision = coach_blocks.activity(state)
        if state.get("due_review") or decision["action"] in ("complete", "followup"):
            raise APIError(409, "activity_unavailable", "Open the due review or select another dashboard activity before planning a block.")
        key = coach_blocks.decision_key(decision)
        booked = booked_decision(db, owner, session.id, key)
        plan = db.get(StudyPlan, owner)
        reserved = list(coach_blocks.reservations(db, owner))
        rendered = render_study_plan(db, plan, completed_activity_ids(db, owner), reserved) if plan else None
        dates, reason = coach_blocks.available_dates(rendered, reserved, day)
        return {"plan_required": plan is None, "session_id": session.id, "session_revision": session.revision, "decision_key": key,
                "activity": decision, "available_dates": list(dates), "suggested_date": next(iter(dates), None),
                "date_reason": reason, "date_reasons": dates, "block": coach_blocks.view(booked) if booked else None}

    def booked_decision(db, owner, session_id, key):
        return db.scalar(select(CoachBlock).where(CoachBlock.enrollment_id == owner, CoachBlock.session_id == session_id,
                                                  CoachBlock.booking_key == key))

    @api.get("/v1/coach/blocks/proposal", response_model=CoachBlockProposal)
    def propose_block(request: Request, session_id: str):
        with block_session(request) as (db, owner, day):
            return block_proposal(db, owner, dashboard_session(db, owner, session_id), day)

    @api.get("/v1/coach/blocks", response_model=CoachBlockList)
    def list_blocks(request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            rows = db.scalars(select(CoachBlock).where(CoachBlock.enrollment_id == enrollment_id)
                              .order_by(CoachBlock.scheduled_date, CoachBlock.id))
            return {"blocks": [coach_blocks.view(row) for row in rows]}

    @api.post("/v1/coach/blocks", response_model=CoachBlockView)
    def accept_block(payload: CoachBlockAccept, request: Request):
        with block_session(request, mutate=True) as (db, owner, day):
            session = dashboard_session(db, owner, payload.session_id)
            # Booking is replayable after the horizon passes, the activity changes, or the session ends.
            existing = booked_decision(db, owner, session.id, payload.decision_key)
            if existing:
                if existing.scheduled_date != payload.scheduled_date:
                    raise APIError(409, "block_booked", "This recommendation already has a block on a different date.")
                return block_detail(db, owner, existing, day)
            proposal = block_proposal(db, owner, session, day)
            if proposal["decision_key"] != payload.decision_key:
                raise APIError(409, "coach_changed", "The activity changed. Reopen the proposed block.")
            reason = proposal["date_reasons"].get(payload.scheduled_date)
            if reason is None:
                raise APIError(409, "date_unavailable", "That date is unavailable. Reopen the proposal to see the available dates.")
            activity = proposal["activity"]
            current = block_decision(db, owner, session, day)
            baseline = activity if session.state.get("activity_candidate") else current
            row = CoachBlock(id=str(uuid.uuid4()), enrollment_id=owner, session_id=session.id, revision=1,
                             status="scheduled", scheduled_date=payload.scheduled_date, date_reason=reason,
                             booking_key=payload.decision_key, baseline_key=coach_blocks.decision_key(baseline),
                             activity=activity, attempt_id=coach_blocks.pinned_attempt(db, owner, activity))
            db.add(row)
            return coach_blocks.view(row, current)

    @api.get("/v1/coach/blocks/{block_id}", response_model=CoachBlockView)
    def read_block(block_id: str, request: Request, projected: bool = False):
        if projected:
            with Session(api.state.engine) as db:
                return coach_blocks.view(owned_block(db, request_cka_enrollment(db, request), block_id))
        with block_session(request) as (db, owner, day):
            return block_detail(db, owner, owned_block(db, owner, block_id), day)

    @api.post("/v1/coach/blocks/{block_id}/switch", response_model=CoachBlockView)
    def switch_block(block_id: str, payload: CoachBlockSwitch, request: Request):
        with block_session(request, mutate=True) as (db, owner, day):
            row = owned_block(db, owner, block_id)
            detail = block_detail(db, owner, row, day)
            candidate = detail["candidate"]
            if (row.revision != payload.revision or not candidate or detail["candidate_key"] != payload.decision_key
                    or candidate["action"] == "followup"):
                raise APIError(409, "block_changed", "Reopen this block before switching activities. Due reviews keep their own date.")
            row.activity = candidate
            row.baseline_key = payload.decision_key
            row.attempt_id = coach_blocks.pinned_attempt(db, owner, candidate)
            row.revision += 1
            return coach_blocks.view(row)

    @api.post("/v1/coach/blocks/{block_id}/finish", response_model=CoachBlockView)
    def finish_block(block_id: str, payload: CoachBlockRevision, request: Request):
        with block_session(request, mutate=True) as (db, owner, day):
            row = owned_block(db, owner, block_id)
            if row.status != "finished":
                if row.revision != payload.revision:
                    raise APIError(409, "block_changed", "Reopen this block before finishing it.")
                row.status = "finished"
                row.revision += 1
            return coach_blocks.view(row)

    @api.post("/v1/coach/blocks/{block_id}/attempt", response_model=AttemptResponse)
    def open_block_attempt(block_id: str, payload: CoachBlockAttempt, request: Request):
        with block_session(request, mutate=True) as (db, owner, day):
            row = owned_block(db, owner, block_id)
            if payload.revision is not None and row.revision != payload.revision:
                raise APIError(409, "block_changed", "Reopen this block before starting its practice.")
            if row.activity["action"] != "diagnostic":
                raise APIError(409, "activity_changed", "This block does not have a practice attempt.")
            timestamp = now()
            if row.attempt_id:
                attempt = owned_attempt(db, owner, row.attempt_id)
                expire_if_due(attempt, timestamp)
            else:
                lesson = row.activity["target_id"]
                attempt = resume_or_create_attempt(db, owner, lesson, content_for(lesson, lesson_by_id), timestamp)
                row.attempt_id = attempt.id
            return attempt_view(attempt, timestamp)

    @api.get("/v1/study-plan", response_model=StudyPlanResponse)
    def get_plan(request: Request):
        with Session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request)
            plan = db.get(StudyPlan, enrollment_id)
            return {"plan": render_study_plan(db, plan, completed_activity_ids(db, enrollment_id)) if plan else None}

    @api.put("/v1/study-plan", response_model=StudyPlanResponse)
    def save_plan(payload: PlanInput, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            plan = db.get(StudyPlan, enrollment_id)
            if (plan is None and payload.revision is not None) or (plan is not None and payload.revision != plan.revision):
                raise APIError(409, "stale_plan", "The plan changed. Refresh before creating or regenerating it.")
            completed = completed_activity_ids(db, enrollment_id)
            reviews = [dict(entry) for entry in plan.entries if entry.get("source_attempt_id") is not None] if plan else []
            if any(entry["scheduled_date"] < payload.start_date for entry in reviews):
                raise APIError(422, "review_before_start", "The new start date would exclude a saved review. Move that review first or keep an earlier start date.")
            try:
                reserved = [*reviews, *coach_blocks.reservations(db, enrollment_id)]
                entries = generate_entries(enrollment_id, payload.start_date, payload.weekly_minutes, completed, reserved, catalog_lessons) + reviews
            except OverflowError:
                raise APIError(422, "invalid_schedule", "Choose a start date with enough remaining calendar days for all lessons.")
            if plan is None:
                plan = StudyPlan(enrollment_id=enrollment_id, revision=1, weekly_minutes=payload.weekly_minutes, start_date=payload.start_date, entries=entries)
                db.add(plan)
            else:
                plan.revision += 1
                plan.weekly_minutes, plan.start_date, plan.entries = payload.weekly_minutes, payload.start_date, entries
            return {"plan": render_study_plan(db, plan, completed)}

    @api.post("/v1/study-plan/reviews", response_model=StudyPlanResponse)
    def schedule_review(payload: ScheduleReviewInput, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            attempt = owned_attempt(db, enrollment_id, payload.attempt_id)
            expire_if_due(attempt, now())
            if attempt.status == "in_progress":
                raise APIError(409, "attempt_not_finalized", "Finish this practice before scheduling a review.")
            plan = db.get(StudyPlan, enrollment_id)
            if plan is None:
                raise APIError(409, "plan_required", "Create a study plan before scheduling a review.")
            if payload.revision != plan.revision:
                raise APIError(409, "stale_plan", "The plan changed. Refresh before scheduling a review.")
            if any(entry.get("source_attempt_id") == attempt.id for entry in plan.entries):
                raise APIError(409, "review_already_scheduled", "This practice already has a review in your plan. Edit the existing review instead.")
            if payload.scheduled_date < plan.start_date:
                raise APIError(422, "invalid_schedule", "Schedule reviews on or after the plan's start date.")
            review = {
                "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"cloudforge-review:{enrollment_id}:{attempt.id}")),
                "lesson_id": attempt.lesson_id, "source_attempt_id": attempt.id,
                "source_lesson_revision": attempt.lesson_revision,
                "source_lesson_title": historical_lesson_title(attempt.lesson_id, attempt.lesson_revision),
                "scheduled_date": payload.scheduled_date, "skipped": False, "completed": False,
            }
            plan.entries = [dict(entry) for entry in plan.entries] + [review]
            plan.revision += 1
            return {"plan": render_study_plan(db, plan, completed_activity_ids(db, enrollment_id))}

    @api.patch("/v1/study-plan/entries/{entry_id}", response_model=StudyPlanResponse)
    def edit_plan_entry(entry_id: str, payload: PlanEntryInput, request: Request):
        with write_session(api.state.engine) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=True)
            lock_owner(db, enrollment_id)
            plan = db.get(StudyPlan, enrollment_id)
            if plan is None or not any(entry["id"] == entry_id for entry in plan.entries):
                raise APIError(404, "plan_entry_not_found", "Study plan entry not found.")
            if payload.revision != plan.revision:
                raise APIError(409, "stale_plan", "The plan changed. Refresh before editing it.")
            if payload.scheduled_date is not None and payload.scheduled_date < plan.start_date:
                raise APIError(422, "invalid_schedule", "Schedule entries on or after the plan's start date.")
            current = next(entry for entry in plan.entries if entry["id"] == entry_id)
            if "completed" in payload.model_fields_set and current.get("source_attempt_id") is None:
                raise APIError(422, "lesson_completion_derived", "Lesson activity completion comes from the lesson and submitted practice. Only review completion can be edited here.")
            changes = payload.model_dump(exclude_unset=True, exclude={"revision"})
            plan.entries = [{**entry, **changes} if entry["id"] == entry_id else dict(entry) for entry in plan.entries]
            plan.revision += 1
            return {"plan": render_study_plan(db, plan, completed_activity_ids(db, enrollment_id))}

    @contextmanager
    def checkpoint_session(request, *, mutate=False):
        with (coach_transaction() if mutate else Session(api.state.engine)) as db:
            enrollment_id = request_cka_enrollment(db, request, mutate=mutate)
            if mutate:
                lock_owner(db, enrollment_id)
            yield db, enrollment_id

    @api.post("/v1/coach/followups/{review_id}/checkpoint", response_model=OutageWorkspace)
    def open_outage_review(review_id: str, request: Request):
        with checkpoint_session(request, mutate=True) as (db, owner):
            review = db.get(OutageReview, review_id)
            if not review or review.enrollment_id != owner:
                raise APIError(404, "review_not_found", "This outage recheck could not be found.")
            try:
                run = outage_reviews.open_run(db, review, recheck_cases, followups.today(now()))
            except ValueError as error:
                raise APIError(409, "review_unavailable", str(error)) from error
            return outage.workspace(db, run, review)

    def accessible_run(db, owner, run_id):
        run = outage.owned_run(db, owner, run_id)
        review = outage_reviews.for_run(db, run)
        if review and review.status != "completed" and not followups.available(review, followups.today(now())):
            raise APIError(409, "review_unavailable", "This recheck opens on its scheduled date.")
        return run, review

    @api.get("/v1/checkpoints/outage", response_model=OutageHistory)
    def checkpoint_history(request: Request):
        with checkpoint_session(request) as (db, owner):
            records = outage.history(db, owner)
            if not checkpoint_cases and not records["runs"]:
                raise APIError(404, "checkpoint_unavailable", "The checkpoint is unavailable in this installation.")
            return {**records, "can_assign": bool(checkpoint_cases)}

    @api.post("/v1/checkpoints/outage/start", response_model=OutageWorkspace)
    def start_checkpoint(payload: OutageStart, request: Request):
        with checkpoint_session(request, mutate=True) as (db, owner):
            run = outage.start(db, owner, checkpoint_cases, payload.after_run_id)
            return outage.workspace(db, run)

    @api.get("/v1/checkpoints/outage/{run_id}", response_model=OutageWorkspace)
    def read_checkpoint(run_id: str, request: Request):
        with checkpoint_session(request) as (db, owner):
            run, review = accessible_run(db, owner, run_id)
            return outage.workspace(db, run, review)

    @api.post("/v1/checkpoints/outage/{run_id}/inspect", response_model=OutageWorkspace)
    def inspect_checkpoint(run_id: str, payload: OutageInspection, request: Request):
        with checkpoint_session(request, mutate=True) as (db, owner):
            run, review = accessible_run(db, owner, run_id)
            outage.inspect_snapshot(run, payload.snapshot_id)
            return outage.workspace(db, run, review)

    @api.put("/v1/checkpoints/outage/{run_id}/draft", response_model=OutageWorkspace)
    def save_checkpoint(run_id: str, payload: OutageDraft, request: Request):
        with checkpoint_session(request, mutate=True) as (db, owner):
            run, review = accessible_run(db, owner, run_id)
            outage.save(run, payload)
            return outage.workspace(db, run, review)

    @api.post("/v1/checkpoints/outage/{run_id}/check", response_model=OutageResult)
    def check_checkpoint(run_id: str, payload: OutageCheck, request: Request):
        with checkpoint_session(request, mutate=True) as (db, owner):
            run, review = accessible_run(db, owner, run_id)
            checked_at = now()
            result, created = outage.check(db, run, payload.draft_revision, review, checked_at=checked_at)
            if created:
                db.flush()  # The review stores a foreign key to this new frozen result.
                day = followups.today(checked_at)
                if review:
                    outage_reviews.record(review, result)
                    coach.sync_all_reviews(db, owner, day, review_sources)
                else:
                    if recheck_cases:
                        outage_reviews.offer(db, run, result, day)
                    coach.checkpoint_checked(db, owner, run_id)
            return result

    @api.post("/v1/checkpoints/outage/{run_id}/hint", response_model=OutageWorkspace)
    def hint_checkpoint(run_id: str, payload: OutageHintRequest, request: Request):
        with checkpoint_session(request, mutate=True) as (db, owner):
            run, review = accessible_run(db, owner, run_id)
            outage.hint(db, run, payload.result_id)
            return outage.workspace(db, run, review)

    @api.get("/v1/checkpoints/outage/{run_id}/results/{result_id}", response_model=OutageResult)
    def checkpoint_result(run_id: str, result_id: str, request: Request):
        with checkpoint_session(request) as (db, owner):
            run = outage.owned_run(db, owner, run_id)
            result = db.scalar(outage.result_query(run).where(outage.OutageCheckedResult.id == result_id))
            if result is None:
                raise APIError(404, "result_not_found", "Checkpoint result not found.")
            return result.snapshot

    from .foundry_routes import attach_foundry_routes
    from .enrollment_routes import attach_enrollment_routes
    from .enrollment_plan import attach_plan_routes
    from .ai103_coach import attach_routes as attach_ai103_coach
    from .criterion_export import attach_routes as attach_criterion_export
    from .criterion_evidence import attach_routes as attach_criterion_evidence
    from .criterion_practice import attach_routes as attach_criterion_practice
    attach_enrollment_routes(api)
    attach_foundry_routes(api, review_sources)
    attach_plan_routes(api)
    attach_ai103_coach(api)
    attach_criterion_practice(api)
    attach_criterion_evidence(api)
    attach_criterion_export(api, export_signing_key)
    return api


app = create_app()
