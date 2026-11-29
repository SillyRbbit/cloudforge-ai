"""Version-one local CKA mock. Only the operator terminal can journal setup and observations."""
import time
from typing import Literal
from uuid import uuid4

from fastapi import Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import lock_owner, write_session
from .live_lab import managed_namespace, timestamp
from .models import MockExam
from .schemas import EmptyInput

REVISION = 1
DURATION = 1800


class MockTicket(BaseModel):
    id: str
    title: str
    request: str
    points: int = 25


TICKETS = [
    MockTicket(id="capacity", title="Bring the mixing desk online", request="Set Deployment mixing-desk to two replicas. Both should be available."),
    MockTicket(id="route", title="Route cue requests", request="Register the ready cue-receiver Pod behind the existing read-only cue Service using Pod labels. The internal Service should deliver cue requests to TCP 8080."),
    MockTicket(id="archive", title="Mount the take archive", request="Update Deployment take-reader so its reader container mounts the existing marker-claim at /archive, read-only. Leave one updated replica ready."),
    MockTicket(id="meter", title="Recover the level meter", request="The level-meter Pod is running but unready. Inspect its readiness probe and the mounted meter-settings ConfigMap. Restore the requested input mode without replacing the Pod."),
]
EXPLANATIONS = [
    "The desired replica count and available replica count must agree on the current deployment generation.",
    "A ready EndpointSlice target identifies the intended Pod and port. A request through the ClusterIP must also return the cue response.",
    "A ready replica must mount the original bound claim at the requested read-only path. Scratch storage cannot retain the archive.",
    "The meter probe reads its projected configuration. Updating the input mode lets the original Pod become Ready.",
]


class MockFinding(BaseModel):
    task: str
    points: int
    observation: str
    explanation: str


class MockResult(BaseModel):
    checked_at: str
    points: int
    total: int
    findings: list[MockFinding]


class MockView(BaseModel):
    id: str
    state: Literal["preparing", "prepared", "running", "grading", "submitted", "expired", "closed"]
    namespace: str
    fixture_revision: int
    observed_at: str
    deadline: str | None
    cleaned: bool
    tasks: list[MockTicket]
    result: MockResult | None


def state(row, now):
    if row.result is not None:
        return "submitted"
    if row.deadline_at is not None:
        if now >= row.deadline_at:
            return "expired"
        return "grading" if row.journal.get("sealed") else "running"
    if row.cleaned_at or row.journal.get("closing"):
        return "closed"
    return "prepared" if row.prepared_at else "preparing"


def view(row):
    return MockView(observed_at=timestamp(time.time()), id=row.id, state=state(row, time.time()), namespace=managed_namespace(row.id),
                fixture_revision=row.fixture_revision, deadline=timestamp(row.deadline_at) if row.deadline_at else None,
                cleaned=row.cleaned_at is not None, tasks=TICKETS if row.fixture_revision == REVISION else [], result=row.result)


def finish(row, observations, now):
    if row.result is not None:
        return row.result
    if row.fixture_revision != REVISION or state(row, now) not in {"running", "grading"} or set(observations) != {t.id for t in TICKETS}:
        raise ValueError("The complete observation must belong to an open revision-one attempt.")
    findings = []
    for ticket, explanation in zip(TICKETS, EXPLANATIONS, strict=True):
        passed, observation = observations[ticket.id]
        if type(passed) is not bool or not observation:
            raise ValueError("Incomplete mock observation.")
        findings.append(MockFinding(task=ticket.id, points=ticket.points if passed else 0,
                                observation=observation, explanation=explanation))
    row.result = MockResult(checked_at=timestamp(now), points=sum(f.points for f in findings),
                        total=sum(t.points for t in TICKETS), findings=findings).model_dump()
    return row.result


def register(api, enrollment, error):
    path = "/v1/cka/mock-exams"

    @api.get(path, response_model=list[MockView])
    def mock_history(request: Request):
        with Session(api.state.engine) as db:
            owner = enrollment(db, request)
            rows = db.scalars(select(MockExam).where(MockExam.enrollment_id == owner).order_by(MockExam.created_at.desc(), MockExam.id))
            return [view(row) for row in rows]

    @api.post(path, response_model=MockView)
    def reserve_mock(request: Request, payload: EmptyInput):
        with write_session(api.state.engine) as db:
            owner = enrollment(db, request, mutate=True)
            lock_owner(db, owner)
            row = db.scalar(select(MockExam).where(MockExam.enrollment_id == owner).order_by(MockExam.created_at.desc()).limit(1))
            if row is None or row.cleaned_at is not None:
                row = MockExam(id=str(uuid4()), enrollment_id=owner, fixture_revision=REVISION, created_at=time.time())
                db.add(row)
                db.flush()
            return view(row)

    @api.post(path + "/{attempt_id}/start", response_model=MockView)
    def start_mock(attempt_id: str, request: Request, payload: EmptyInput):
        with write_session(api.state.engine) as db:
            owner = enrollment(db, request, mutate=True)
            row = db.scalar(select(MockExam).where(MockExam.id == attempt_id, MockExam.enrollment_id == owner).with_for_update())
            if row is None:
                raise error(404, "mock_missing", "Mock attempt not found.")
            now = time.time()
            if row.fixture_revision != REVISION or state(row, now) not in {"prepared", "running"}:
                raise error(409, "mock_unavailable", "Confirm terminal setup before starting an unused attempt.")
            if row.deadline_at is None:
                row.deadline_at = now + DURATION
            return view(row)
