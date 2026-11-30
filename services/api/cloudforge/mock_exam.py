"""Local CKA mock. Only the operator terminal can journal setup and observations."""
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
from .schemas import EmptyInput, StrictInput

REVISION = 2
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


# Revisions are immutable across forms. Rows written before form selection used 1 or 2.
FormId = Literal["A", "B"]
FORM_B_REVISION = 3
CURRENT = {"A": REVISION, "B": FORM_B_REVISION}
FORM_BY_REVISION = {1: "A", REVISION: "A", FORM_B_REVISION: "B"}

B_TICKETS = [
    MockTicket(id="changeover", title="Plan a seamless changeover", request="The continuity Deployment must keep its one replica available during updates. Use absolute replica counts to configure rolling updates with zero unavailable and one extra replica. Leave one updated replica available."),
    MockTicket(id="talkback", title="Register the talkback port", request="The fixed talkback Service sends to a named target port. Update the talkback-server Deployment so its server container advertises the matching TCP port on 8080. Leave the Service with one ready endpoint for that port."),
    MockTicket(id="handoff", title="Share a scratch handoff", request="The writer and reader in the handoff Deployment need the same Pod-local scratch directory at /handoff. Give the writer a writable mount and the reader a read-only mount of the same whole disk-backed emptyDir. Leave one updated replica ready."),
    MockTicket(id="dispatch", title="Recover the dispatch worker", request="The dispatch-worker Deployment has a Pod waiting for a node. Inspect the Pod conditions and scheduling constraints. Remove its obsolete booth placement requirement and let the default scheduler place one ready worker. Keep cluster nodes unchanged."),
]
B_EXPLANATIONS = [
    "The verifier checks the current Deployment policy and replica availability. Zero unavailable and one surge allow a replacement to become available before the old replica is removed.",
    "For this named target to resolve, the ready server Pod must advertise the expected name and its Service-owned EndpointSlice must record TCP 8080.",
    "Separate emptyDir volumes cannot exchange files. The writer and reader need mounts of one volume with the requested access. That volume has the lifetime of the Pod.",
    "The obsolete selector prevents placement on this cluster. Recovery requires a current Ready Pod placed by the default scheduler after the constraint is removed.",
]
RUBRICS = {1: (TICKETS, EXPLANATIONS), REVISION: (TICKETS, EXPLANATIONS), FORM_B_REVISION: (B_TICKETS, B_EXPLANATIONS)}


class Reservation(StrictInput):
    form: FormId = "A"


class FormOption(BaseModel):
    form: FormId
    fixture_revision: int


class MockFinding(BaseModel):
    task: str
    points: int
    observation: str
    explanation: str
    status: Literal["passed", "unmet", "unavailable"] | None = None


class MockResult(BaseModel):
    checked_at: str
    points: int
    total: int
    findings: list[MockFinding]


class MockAvailability(BaseModel):
    forms: list[FormOption]
    terminal_available: bool
    fixture_revision: int


class MockView(BaseModel):
    form: FormId | None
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
    form = FORM_BY_REVISION.get(row.fixture_revision)
    return MockView(form=form, observed_at=timestamp(time.time()), id=row.id, state=state(row, time.time()), namespace=managed_namespace(row.id),
                fixture_revision=row.fixture_revision, deadline=timestamp(row.deadline_at) if row.deadline_at else None,
                cleaned=row.cleaned_at is not None, tasks=RUBRICS[row.fixture_revision][0] if form else [], result=row.result)


def finish(row, observations, now):
    if row.result is not None:
        return row.result
    form = FORM_BY_REVISION.get(row.fixture_revision)
    if form is None or CURRENT[form] != row.fixture_revision:
        raise ValueError("Unknown or retired mock revision.")
    tickets, explanations = RUBRICS[row.fixture_revision]
    if state(row, now) not in {"running", "grading"} or set(observations) != {t.id for t in tickets}:
        raise ValueError("The observations must belong to an open attempt at the current fixture revision.")
    findings = []
    for ticket, explanation in zip(tickets, explanations, strict=True):
        passed, observation = observations[ticket.id]
        if (passed is not None and type(passed) is not bool) or not observation:
            raise ValueError("Incomplete mock observation.")
        status = "unavailable" if passed is None else "passed" if passed else "unmet"
        findings.append(MockFinding(task=ticket.id, points=ticket.points if passed else 0,
                                    observation=observation, explanation=explanation, status=status))
    if all(f.status == "unavailable" for f in findings):
        raise ValueError("Grading is unavailable for every ticket. Retry before the deadline.")
    row.result = MockResult(checked_at=timestamp(now), points=sum(f.points for f in findings),
                        total=sum(t.points for t in tickets), findings=findings).model_dump()
    return row.result


def register(api, enrollment, error):
    path = "/v1/cka/mock-exams"

    def availability():
        url = api.state.engine.url
        local_file = url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:")
        return MockAvailability(terminal_available=local_file, fixture_revision=REVISION,
                                forms=[FormOption(form=f, fixture_revision=r) for f, r in CURRENT.items()])

    def require_local_terminal():
        if not availability().terminal_available:
            raise error(409, "mock_sqlite_required", "The local CKA mock requires a file-backed SQLite learner database.")

    @api.get(path + "/availability", response_model=MockAvailability)
    def mock_availability(request: Request):
        with Session(api.state.engine) as db:
            enrollment(db, request)
            return availability()

    @api.get(path, response_model=list[MockView])
    def mock_history(request: Request):
        with Session(api.state.engine) as db:
            owner = enrollment(db, request)
            rows = db.scalars(select(MockExam).where(MockExam.enrollment_id == owner).order_by(MockExam.created_at.desc(), MockExam.id))
            return [view(row) for row in rows]

    @api.post(path, response_model=MockView)
    def reserve_mock(request: Request, payload: Reservation):
        with write_session(api.state.engine) as db:
            owner = enrollment(db, request, mutate=True)
            require_local_terminal()
            lock_owner(db, owner)
            row = db.scalar(select(MockExam).where(
                MockExam.enrollment_id == owner, MockExam.cleaned_at.is_(None)
            ).order_by(MockExam.created_at.desc(), MockExam.id).limit(1))
            if row is None:
                row = MockExam(id=str(uuid4()), enrollment_id=owner, fixture_revision=CURRENT[payload.form], created_at=time.time())
                db.add(row)
                db.flush()
            elif "form" in payload.model_fields_set and FORM_BY_REVISION.get(row.fixture_revision) != payload.form:
                raise error(409, "mock_in_use", "Open your current mock attempt and complete cleanup before choosing another form.")
            return view(row)

    @api.post(path + "/{attempt_id}/start", response_model=MockView)
    def start_mock(attempt_id: str, request: Request, payload: EmptyInput):
        with write_session(api.state.engine) as db:
            owner = enrollment(db, request, mutate=True)
            require_local_terminal()
            row = db.scalar(select(MockExam).where(MockExam.id == attempt_id, MockExam.enrollment_id == owner).with_for_update())
            if row is None:
                raise error(404, "mock_missing", "Mock attempt not found.")
            now = time.time()
            if row.fixture_revision not in CURRENT.values() or state(row, now) not in {"prepared", "running"}:
                raise error(409, "mock_unavailable", "Confirm terminal setup before starting an unused attempt.")
            if row.deadline_at is None:
                row.deadline_at = now + DURATION
            return view(row)
