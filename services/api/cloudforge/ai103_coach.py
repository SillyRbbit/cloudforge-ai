"""Enrollment-owned coaching sessions and calendar reservations for AI-103 release 3."""
from datetime import date, datetime, timedelta
from typing import Literal
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import coach_blocks, criterion_practice, delayed_claim, followups
from .models import CoachBlock, CoachSession, Completion, StudyPlan
from .schemas import StrictInput


class AI103Activity(BaseModel):
    kind: str
    title: str
    reason: str
    href: str
    evidence_href: str | None
    deadline_at: str | None
    criterion_practice_href: str | None = Field(default=None, exclude_if=lambda value: value is None)


class AI103Scope(BaseModel):
    id: str
    title: str


class AI103PlannedBlock(BaseModel):
    id: str
    scheduled_date: str
    activity: AI103Activity


class AI103CoachView(BaseModel):
    recommendation: AI103Activity
    unfinished: AI103Activity | None
    active: AI103Activity | None
    scopes: list[AI103Scope]
    decision_key: str
    session_revision: int
    can_defer: bool
    has_deferrals: bool
    weekly_minutes: int
    dates: dict[str, str]
    date_reason: str
    blocks: list[AI103PlannedBlock]


class AI103CoachCommand(StrictInput):
    command: Literal["start", "switch", "end", "plan", "budget", "finish_block", "defer"]
    decision_key: str = Field(pattern="^[0-9a-f]{64}$")
    session_revision: int = Field(strict=True, ge=0)
    scheduled_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    weekly_minutes: int | None = Field(default=None, strict=True, ge=15, le=600)
    block_id: str | None = Field(default=None, max_length=36)


def _session_id(enrollment_id):
    return str(uuid5(NAMESPACE_URL, "cloudforge:ai103-course-coach:" + enrollment_id))


def _target(activity):
    return activity["kind"], activity["href"], activity["evidence_href"]


def planned_blocks(db, enrollment_id):
    return db.scalars(select(CoachBlock).where(
        CoachBlock.enrollment_id == enrollment_id, CoachBlock.session_id == _session_id(enrollment_id),
        CoachBlock.status == "scheduled").order_by(CoachBlock.scheduled_date, CoachBlock.id)).all()


def _dates(db, enrollment_id, plan, blocks, day, activity):
    existing = next((b for b in blocks if _target(b.activity) == _target(activity)), None)
    if existing:
        return {}, f"This activity is already planned for {existing.scheduled_date}."
    if activity["kind"] == "finish_recheck":
        return {}, "You can finish this recheck."
    if activity["kind"] == "complete":
        return {}, "This scope is complete."
    if not plan or not plan.weekly_minutes:
        return {}, "Choose a weekly study budget to plan a 15-minute activity."
    completed = set(db.scalars(select(Completion.lesson_id).where(Completion.enrollment_id == enrollment_id)))
    # Portable course dates have no duration. Reserve one 15-minute block for each pending entry.
    reservations = [entry for entry in plan.entries if entry["lesson_id"] not in completed]
    reservations.extend(r for r in delayed_claim.enrolled_reviews(db, enrollment_id, day)
                        if r["status"] in delayed_claim.PENDING and r["scheduled_date"])
    reservations.extend(r for r in criterion_practice.enrolled_reviews(db, enrollment_id, day)
                        if r["status"] in ("scheduled", "needs_repair"))
    reservations.extend({"scheduled_date": b.scheduled_date} for b in blocks)
    today = date.fromisoformat(day)
    week_start = (today - timedelta(days=today.weekday())).isoformat()
    calendar = dict(start_date=week_start, weekly_minutes=plan.weekly_minutes, entries=[])
    dates, reason = coach_blocks.available_dates(calendar, [
        {"scheduled_date": r["scheduled_date"], "estimated_minutes": coach_blocks.MINUTES} for r in reservations
    ], day)
    if activity["deadline_at"] and dates:
        last_day = followups.today(datetime.fromisoformat(activity["deadline_at"]).timestamp())
        dates = {d: why for d, why in dates.items() if d <= last_day}
        reason = next(iter(dates.values()), "No open date fits before the saved deadline.")
    return dates, reason


def _project(db, enrollment, scope, at, recheck=None):
    from .ai103_decisions import decide
    session = db.get(CoachSession, _session_id(enrollment.id))
    deferred = session.state.get("deferred_review_ids", []) if session and session.status == "active" else []
    decision = decide(db, enrollment, scope, at, deferred, recheck)
    active = session.state.get("activity") if session and session.status == "active" else None
    blocks = planned_blocks(db, enrollment.id)
    plan = db.get(StudyPlan, enrollment.id)
    dates, reason = _dates(db, enrollment.id, plan, blocks, followups.today(at), decision["recommendation"])
    revision = session.revision if session else 0
    key = coach_blocks.decision_key({k: decision[k] for k in ("recommendation", "unfinished", "due_id")} |
                                    {"scope": scope, "session_revision": revision, **({"recheck": recheck} if recheck else {})})
    return dict(**decision, can_defer=bool(decision["due_id"]), has_deferrals=bool(deferred), active=active, decision_key=key, session_revision=revision,
                weekly_minutes=plan.weekly_minutes if plan else 0, dates=dates, date_reason=reason,
                blocks=[dict(id=b.id, scheduled_date=b.scheduled_date, activity=b.activity) for b in blocks])


def _apply(db, enrollment, scope, at, view, command):
    from .main import APIError
    def conflict(message):
        return APIError(409, "coach_changed", message)

    owner = enrollment.id
    activity = view["recommendation"]
    sid = _session_id(owner)
    session = db.get(CoachSession, sid)
    if command.command == "plan":
        # A replay may arrive after newer evidence has changed the current recommendation.
        existing = db.scalar(select(CoachBlock).where(CoachBlock.enrollment_id == owner, CoachBlock.session_id == sid,
                                                     CoachBlock.booking_key == command.decision_key))
        if existing:
            if existing.scheduled_date != command.scheduled_date:
                raise conflict("This recommendation already has a saved date.")
            return
    if command.decision_key != view["decision_key"] or command.session_revision != view["session_revision"]:
        raise conflict("Your saved work changed. Reopen the coach before choosing.")
    if command.command == "start":
        active, unfinished = view["active"], view["unfinished"]
        if ((active and _target(active) != _target(activity)) or
                (unfinished and unfinished["href"] != activity["href"])):
            raise conflict("Choose whether to switch from your unfinished work.")
    if not session:
        session = CoachSession(id=sid, enrollment_id=owner, started_at=at, status="ended", revision=0, state={})
        db.add(session)
        db.flush()
    if command.command in ("start", "switch"):
        if activity["kind"] in ("complete", "finish_recheck"):
            raise conflict("Open the course overview to see your results.")
        previous = session.state if session.status == "active" else {}
        session.state = {**previous, "scope": scope, "activity": activity}
        session.status = "active"
    elif command.command == "defer":
        if not view["due_id"]:
            raise conflict("Only a currently due review can be deferred.")
        previous = session.state if session.status == "active" else {}
        session.state = {**previous, "deferred_review_ids": [*previous.get("deferred_review_ids", []), view["due_id"]]}
        session.status = "active"
    elif command.command == "end":
        session.status = "ended"
    elif command.command == "budget":
        if command.weekly_minutes is None:
            raise APIError(422, "budget_required", "Choose a weekly budget in minutes.")
        plan = db.get(StudyPlan, owner)
        if not plan:
            plan = StudyPlan(enrollment_id=owner, start_date=followups.today(at), revision=0, entries=[])
            db.add(plan)
        plan.weekly_minutes = command.weekly_minutes
        plan.revision += 1
    elif command.command == "plan":
        reason = view["dates"].get(command.scheduled_date)
        if reason is None:
            raise conflict("That date is unavailable. Review the available dates.")
        db.add(CoachBlock(id=str(uuid4()), enrollment_id=owner, session_id=sid, status="scheduled", revision=1,
                          scheduled_date=command.scheduled_date, activity=activity, date_reason=reason,
                          baseline_key=command.decision_key, booking_key=command.decision_key))
    else:
        block = db.get(CoachBlock, command.block_id) if command.block_id else None
        if not block or block.enrollment_id != owner or block.session_id != sid:
            raise APIError(404, "block_not_found", "This study block is unavailable.")
        block.status = "completed"
        block.revision += 1
    session.revision += 1
    db.flush()


def attach_routes(api):
    from .enrollment_routes import scoped_session
    from . import main
    path = "/v1/enrollments/{enrollment_id}/coach"

    @api.get(path, response_model=AI103CoachView)
    def read_coach(enrollment_id: str, request: Request, scope: str = "course", recheck: str | None = None):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            return _project(db, enrollment, scope, main.now(), recheck)

    @api.post(path, response_model=AI103CoachView)
    def choose(enrollment_id: str, command: AI103CoachCommand, request: Request, scope: str = "course", recheck: str | None = None):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            at = main.now()
            view = _project(db, enrollment, scope, at, recheck)
            _apply(db, enrollment, scope, at, view, command)
            return _project(db, enrollment, scope, at, recheck)
