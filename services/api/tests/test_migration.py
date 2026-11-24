"""A real v1 table definition, independent of current ORM metadata."""

import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Column, Float, ForeignKey, Integer, JSON, MetaData, String, Table, UniqueConstraint, event, inspect, select, text

import cloudforge.main as main
from cloudforge.content import snapshot_questions
from cloudforge.database import SCHEMA_VERSION, initialize
from cloudforge.models import Base
from conftest import ORIGIN, PASSWORD


def original_metadata():
    metadata = MetaData()
    Table("schema_version", metadata, Column("id", Integer, primary_key=True), Column("version", Integer, nullable=False))
    Table("users", metadata, Column("id", String(36), primary_key=True), Column("owner_slot", Integer, nullable=False, unique=True), Column("email", String(254), nullable=False, unique=True), Column("display_name", String(80), nullable=False), Column("password_hash", String(255), nullable=False))
    Table("auth_sessions", metadata, Column("token_hash", String(64), primary_key=True), Column("csrf_token", String(64), nullable=False), Column("user_id", ForeignKey("users.id")), Column("expires_at", Float, nullable=False))
    Table("login_limits", metadata, Column("key", String(255), primary_key=True), Column("failures", Integer, nullable=False), Column("window_started", Float, nullable=False), Column("blocked_until", Float, nullable=False))
    Table("completions", metadata, Column("owner_id", ForeignKey("users.id"), primary_key=True), Column("lesson_id", String(80), primary_key=True), Column("completed_at", Float, nullable=False))
    Table("attempts", metadata,
          Column("id", String(36), primary_key=True), Column("owner_id", ForeignKey("users.id"), nullable=False, index=True),
          Column("status", String(20), nullable=False), Column("revision", Integer, nullable=False),
          Column("started_at", Float, nullable=False), Column("deadline_at", Float, nullable=False), Column("submitted_at", Float),
          Column("snapshot", JSON, nullable=False), Column("responses", JSON, nullable=False), Column("score", Integer))
    Table("idempotency_records", metadata, Column("id", Integer, primary_key=True, autoincrement=True), Column("owner_id", ForeignKey("users.id"), nullable=False), Column("key", String(128), nullable=False), Column("attempt_id", ForeignKey("attempts.id"), nullable=False), UniqueConstraint("owner_id", "key"))
    return metadata


@pytest.fixture
def legacy(app):
    engine = app.state.engine
    Base.metadata.drop_all(engine)  # Disposable test database supplied by conftest.
    metadata = original_metadata()
    metadata.create_all(engine)
    timestamp = main.now()
    owner_id, active_id, closed_id = [str(uuid.uuid4()) for _ in range(3)]
    snapshot = snapshot_questions()
    password_hash = main.HASHER.hash(PASSWORD)
    with engine.begin() as connection:
        connection.execute(metadata.tables["schema_version"].insert(), {"id": 1, "version": 1})
        connection.execute(metadata.tables["users"].insert(), {"id": owner_id, "owner_slot": 1, "email": "legacy@example.com", "display_name": "Legacy owner", "password_hash": password_hash})
        connection.execute(metadata.tables["auth_sessions"].insert(), {"token_hash": main.token_hash("legacy-cookie"), "csrf_token": "legacy-csrf", "user_id": owner_id, "expires_at": timestamp + 3600})
        connection.execute(metadata.tables["login_limits"].insert(), {"key": "fixture-client", "failures": 2, "window_started": timestamp - 10, "blocked_until": 0})
        connection.execute(metadata.tables["completions"].insert(), {"owner_id": owner_id, "lesson_id": "cka-service-selectors", "completed_at": timestamp - 50})
        connection.execute(metadata.tables["attempts"].insert(), [
            {"id": active_id, "owner_id": owner_id, "status": "in_progress", "revision": 2, "started_at": timestamp - 60, "deadline_at": timestamp + 540, "submitted_at": None, "snapshot": snapshot, "responses": {item["id"]: item["correct_option_id"] for item in snapshot[:2]}, "score": None},
            {"id": closed_id, "owner_id": owner_id, "status": "submitted", "revision": 2, "started_at": timestamp - 900, "deadline_at": timestamp - 300, "submitted_at": timestamp - 800, "snapshot": snapshot, "responses": {snapshot[0]["id"]: snapshot[0]["correct_option_id"]}, "score": 1},
        ])
        connection.execute(metadata.tables["idempotency_records"].insert(), [
            {"owner_id": owner_id, "key": "legacy-active", "attempt_id": active_id},
            {"owner_id": owner_id, "key": "legacy-closed", "attempt_id": closed_id},
        ])
    return {"app": app, "engine": engine, "metadata": metadata, "active_id": active_id, "closed_id": closed_id, "snapshot": snapshot}


def old_values(legacy, include_version=False):
    with legacy["engine"].connect() as connection:
        return {
            name: sorted((dict(row) for row in connection.execute(select(table)).mappings()), key=lambda value: str(value))
            for name, table in legacy["metadata"].tables.items()
            if include_version or name != "schema_version"
        }


def schema_shape(engine):
    inspection = inspect(engine)
    return {table: [column["name"] for column in inspection.get_columns(table)] for table in inspection.get_table_names()}


def test_real_v1_migration_preserves_values_and_active_session(legacy):
    before = old_values(legacy)
    assert "lesson_id" not in schema_shape(legacy["engine"])["attempts"]
    assert "study_plans" not in schema_shape(legacy["engine"])
    initialize(legacy["engine"])
    initialize(legacy["engine"])
    assert old_values(legacy) == before
    with legacy["engine"].connect() as connection:
        assert connection.execute(text("SELECT version FROM schema_version WHERE id = 1")).scalar_one() == SCHEMA_VERSION
        assert set(connection.execute(text("SELECT lesson_id, lesson_revision FROM attempts")).all()) == {("cka-service-selectors", 1)}
    restarted = main.create_app(legacy["engine"].url.render_as_string(hide_password=False), {ORIGIN})
    client = TestClient(restarted)
    client.cookies.set(main.COOKIE, "legacy-cookie")
    client.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "legacy-csrf"})
    assert client.get("/v1/auth/session").json()["user"]["email"] == "legacy@example.com"
    assert client.get("/v1/lesson").json()["completed"] is True
    assert client.get("/v1/study-plan").json() == {"plan": None}
    replay = client.post("/v1/attempts", json={}, headers={"Idempotency-Key": "legacy-active"}).json()
    assert replay["id"] == legacy["active_id"] and replay["revision"] == 2
    assert replay["score"] is None and replay["review"] is None
    item = legacy["snapshot"][2]
    saved = client.put(f"/v1/attempts/{legacy['active_id']}/responses/{item['id']}", json={"option_id": item["correct_option_id"], "revision": 2})
    assert saved.status_code == 200
    assert client.post(f"/v1/attempts/{legacy['active_id']}/submit", json={}).json()["score"] == 3
    old_result = client.post("/v1/attempts", json={}, headers={"Idempotency-Key": "legacy-closed"}).json()
    assert old_result["id"] == legacy["closed_id"] and old_result["score"] == 1
    restarted.state.engine.dispose()


def test_future_schema_is_rejected_before_any_ddl_or_data_change(legacy):
    with legacy["engine"].begin() as connection:
        connection.execute(text("UPDATE schema_version SET version = 999 WHERE id = 1"))
    data, shape = old_values(legacy, include_version=True), schema_shape(legacy["engine"])
    with pytest.raises(RuntimeError, match="Unsupported schema"):
        initialize(legacy["engine"])
    assert old_values(legacy, include_version=True) == data
    assert schema_shape(legacy["engine"]) == shape


def test_failed_migration_rolls_back_ddl_and_data_then_can_retry(legacy):
    before, shape = old_values(legacy, include_version=True), schema_shape(legacy["engine"])
    altered = []
    def fail_after_alter(_conn, _cursor, statement, _parameters, _context, _executemany):
        normalized = statement.strip().upper()
        if normalized.startswith("ALTER TABLE ATTEMPTS"):
            altered.append(normalized)
        if normalized.startswith("CREATE TABLE STUDY_PLANS"):
            raise RuntimeError("Injected failure after ALTER")
    event.listen(legacy["engine"], "before_cursor_execute", fail_after_alter)
    try:
        with pytest.raises(RuntimeError, match="Injected failure"):
            initialize(legacy["engine"])
    finally:
        event.remove(legacy["engine"], "before_cursor_execute", fail_after_alter)
    assert len(altered) == 2
    assert schema_shape(legacy["engine"]) == shape
    assert old_values(legacy, include_version=True) == before
    initialize(legacy["engine"])
    assert "study_plans" in schema_shape(legacy["engine"])
