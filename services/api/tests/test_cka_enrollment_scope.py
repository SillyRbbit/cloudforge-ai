"""Legacy CKA routes and the terminal verifier select exactly one enrollment per account."""
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from cloudforge.database import write_session
from cloudforge.enrollment_edges import validate_legacy_edges
from cloudforge.live_lab import LiveLabError, operator_row
from cloudforge.models import (
    Attempt, CoachSession, Completion, CourseFinal, CoursePosition, Enrollment, ExerciseDraft, ExerciseResult,
    IdempotencyRecord, LiveLabRun, StudyPlan, User,
)
from test_connection_comparisons import check, path, policy_with_miss
from test_course_final import start
from test_exercises import URL


def second_enrollment(db):
    owner = db.scalar(select(User.id))
    other = Enrollment(id=str(uuid4()), owner_id=owner, vendor_id="fixture", certification_id="other",
                       exam_version="1", package_revision=1)
    db.add(other)
    db.flush()
    return other.id


def test_other_enrollment_under_same_login_isolated_from_cka(client, app):
    # Use authentic stored shapes and identical activity keys in both enrollments.
    engine = app.state.engine
    key = {"Idempotency-Key": "same-key-in-each-enrollment"}
    foreign_quiz = client.post("/v1/attempts", json={}, headers=key).raise_for_status().json()["id"]
    foreign_final = start(client)["id"]
    foreign_lab = client.post("/v1/live-lab/runs", json={}).raise_for_status().json()["id"]
    result = check(client, policy_with_miss("worker"))
    client.post(path(result)).raise_for_status()
    client.put("/v1/lesson/completion", json={"completed": True}).raise_for_status()
    with write_session(engine) as db:
        second = second_enrollment(db)
        for model in (Attempt, IdempotencyRecord, Completion, CourseFinal, CoursePosition,
                      ExerciseResult, ExerciseDraft, LiveLabRun):
            db.execute(update(model).values(enrollment_id=second))
        db.get(Attempt, foreign_quiz).deadline_at = 1

    for url in (f"/v1/attempts/{foreign_quiz}", f"/v1/course/finals/{foreign_final}",
                f"/v1/live-lab/runs/{foreign_lab}", f"/v1/exercise-results/{result['id']}", path(result)):
        assert client.get(url).status_code == 404, url
    assert client.get("/v1/course").json()["lessons_read"] == 0
    assert client.get("/v1/practice-history").json()["attempts"] == []
    assert client.get("/v1/live-lab/runs").json()["runs"] == []
    workspace = client.get(URL).json()
    assert workspace["draft"] is None and workspace["results"] == []

    cka_quiz = client.post("/v1/attempts", json={}, headers=key).raise_for_status().json()["id"]
    cka_lab = client.post("/v1/live-lab/runs", json={}).raise_for_status().json()["id"]
    assert cka_quiz != foreign_quiz
    assert start(client)["id"] != foreign_final
    assert check(client, policy_with_miss("worker"))["id"] != result["id"]
    with write_session(engine) as db:
        account_id = db.scalar(select(User.id))
        assert db.get(Attempt, cka_quiz).enrollment_id == account_id
        assert db.get(Attempt, foreign_quiz).status == "in_progress"
        assert db.get(Attempt, foreign_quiz).deadline_at == 1
        assert operator_row(db, cka_lab).number == db.get(LiveLabRun, foreign_lab).number == 1
        with pytest.raises(LiveLabError) as exc:
            operator_row(db, foreign_lab)
        assert exc.value.status == 404


def test_conflicting_owned_link_refused_before_replay(client, app):
    original = client.post("/v1/attempts", json={}, headers={"Idempotency-Key": "retained-key"})
    attempt_id = original.raise_for_status().json()["id"]
    with write_session(app.state.engine) as db:
        db.get(Attempt, attempt_id).enrollment_id = second_enrollment(db)
        db.flush()
        with pytest.raises(RuntimeError, match="idempotency_records.attempt_id"):
            validate_legacy_edges(db.connection())
    response = client.post("/v1/attempts", json={}, headers={"Idempotency-Key": "retained-key"})
    assert response.status_code == 404

@pytest.mark.parametrize("source", ["coach_sessions.state", "study_plans.entries"])
def test_cross_enrollment_json_evidence_is_rejected(client, app, source):
    attempt_id = client.post("/v1/attempts", json={}, headers={"Idempotency-Key": "quiz"}).json()["id"]
    with write_session(app.state.engine) as db:
        account = db.scalar(select(User.id))
        second = second_enrollment(db)
        db.execute(update(Attempt).values(enrollment_id=second))
        db.execute(update(IdempotencyRecord).values(enrollment_id=second))
        if source == "coach_sessions.state":
            db.add(CoachSession(id=str(uuid4()), enrollment_id=account, started_at=1, status="ended", revision=3,
                                state={"activity_candidate": {"evidence": [{"kind": "quiz", "result_id": attempt_id}]}}))
        else:
            db.add(StudyPlan(enrollment_id=account, revision=1, weekly_minutes=90, start_date="2026-11-25",
                             entries=[{"source_attempt_id": attempt_id}]))
        db.flush()
        with pytest.raises(RuntimeError, match=f"Inconsistent learner link in {source} to attempts"):
            validate_legacy_edges(db.connection())
