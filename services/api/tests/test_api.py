import concurrent.futures
import json
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import cloudforge.main as main
from cloudforge.database import initialize, write_session
from cloudforge.models import Attempt, AuthSession, Completion, IdempotencyRecord, User
from conftest import ORIGIN, PASSWORD, anonymous_client


def start(client, key=None):
    response = client.post("/v1/attempts", json={}, headers={"Idempotency-Key": key or str(uuid.uuid4())})
    assert response.status_code == 200, response.text
    return response.json()


def private_snapshot(app, attempt_id):
    with Session(app.state.engine) as db:
        return db.get(Attempt, attempt_id).snapshot


def clone_client(app, client):
    clone = TestClient(app)
    clone.cookies.update(client.cookies)
    clone.headers.update({"Origin": ORIGIN, "X-CSRF-Token": client.headers["X-CSRF-Token"]})
    return clone


def test_explicit_initialization_and_openapi(tmp_path):
    path = tmp_path / "uninitialized.sqlite3"
    app = main.create_app(f"sqlite:///{path}", {ORIGIN})
    assert not path.exists()
    assert "AttemptResponse" in app.openapi()["components"]["schemas"]
    assert not path.exists()
    client = TestClient(app)
    assert client.get("/health").status_code == 503
    initialize(app.state.engine)
    initialize(app.state.engine)
    assert client.get("/health").json() == {"status": "ok"}
    assert path.stat().st_mode & 0o777 == 0o600
    assert client.get("/v1/nonexistent").json()["code"] == "route_not_found"
    app.state.engine.dispose()


def test_setup_password_hash_cookie_rotation_and_no_default(app):
    client = anonymous_client(app)
    anonymous_cookie = client.cookies[main.COOKIE]
    assert client.get("/v1/auth/session").json()["setup_required"] is True
    short = client.post("/v1/auth/setup", json={"email": "owner@example.com", "password": "short", "display_name": "Owner"})
    assert short.status_code == 422
    assert '"input"' not in short.text
    response = client.post("/v1/auth/setup", json={"email": " Owner@Example.com ", "password": PASSWORD, "display_name": "Owner"})
    assert response.status_code == 200
    assert response.json()["user"]["email"] == "owner@example.com"
    assert response.json()["setup_required"] is False
    assert client.cookies[main.COOKIE] != anonymous_cookie
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=strict" in response.headers["set-cookie"]
    with Session(app.state.engine) as db:
        user = db.scalar(select(User))
        assert user.password_hash.startswith("$argon2id$")
        assert PASSWORD not in user.password_hash
        assert db.get(AuthSession, main.token_hash(anonymous_cookie)) is None


def test_setup_race_allows_only_one_owner(app):
    clients = [anonymous_client(app), anonymous_client(app)]
    def configure(index):
        return clients[index].post("/v1/auth/setup", json={
            "email": f"owner{index}@example.com", "password": PASSWORD, "display_name": "Owner",
        }).status_code
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(configure, [0, 1]))
    assert sorted(statuses) == [200, 409]
    with Session(app.state.engine) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1


def test_origin_csrf_auth_and_private_cache(app, client):
    unauth = anonymous_client(app)
    for route in ["/v1/lesson", "/v1/progress", "/v1/attempts/not-real"]:
        response = unauth.get(route)
        assert response.status_code == 401
        assert response.headers["cache-control"] == "no-store"
    for headers in [
        {"Origin": "http://attacker.example"},
        {"Origin": "null"},
        {"Origin": ""},
        {"X-CSRF-Token": "wrong"},
        {"X-CSRF-Token": b"\xff"},
    ]:
        response = client.put("/v1/lesson/completion", json={"completed": True}, headers=headers)
        assert response.status_code == 403
    assert client.get("/v1/progress").json()["lesson_completed"] is False
    assert client.get("/v1/lesson").headers["cache-control"] == "no-store"


def test_login_generic_errors_durable_rate_limit_logout(app, client):
    old_cookie = client.cookies[main.COOKIE]
    response = client.post("/v1/auth/logout")
    assert response.status_code == 200
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    assert client.get("/v1/lesson").status_code == 401
    stale = TestClient(app)
    stale.cookies.set(main.COOKIE, old_cookie)
    assert stale.get("/v1/lesson").status_code == 401
    unknown = client.post("/v1/auth/login", json={"email": "nobody@example.com", "password": "not the real password"})
    wrong = client.post("/v1/auth/login", json={"email": "owner@example.com", "password": "not the real password"})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()
    for _ in range(3):
        assert client.post("/v1/auth/login", json={"email": "owner@example.com", "password": "not the real password"}).status_code == 401
    # New app instance uses the same stored limiter rather than resetting memory.
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    retry = clone_client(restarted, client)
    assert retry.post("/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}).status_code == 429
    restarted.state.engine.dispose()


def test_valid_login_rotates_cookie(app, client):
    response = client.post("/v1/auth/logout")
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    previous = client.cookies[main.COOKIE]
    response = client.post("/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["user"]["email"] == "owner@example.com"
    assert client.cookies[main.COOKIE] != previous
    assert response.json()["csrf_token"] != client.headers["X-CSRF-Token"]


def test_completion_idempotence_zero_progress_and_restart(app, client):
    progress = client.get("/v1/progress").json()
    assert progress["attempt_count"] == 0
    assert progress["best_score"] is None
    assert progress["practical_evidence"] == "not_assessed"
    first = client.put("/v1/lesson/completion", json={"completed": True}).json()
    assert first["completed"] is True
    assert client.put("/v1/lesson/completion", json={"completed": True}).json() == first
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    after = clone_client(restarted, client)
    assert after.get("/v1/lesson").json()["completed_at"] == first["completed_at"]
    assert after.get("/v1/progress").json()["lesson_completed"] is True
    cleared = after.put("/v1/lesson/completion", json={"completed": False}).json()
    assert cleared == {"completed": False, "completed_at": None}
    restarted.state.engine.dispose()


def test_attempt_requires_key_no_leaks_resume_and_idempotence(app, client):
    assert client.post("/v1/attempts", json={}).status_code == 422
    first = start(client, "original-key")
    assert first["score"] is first["review"] is None
    assert len(first["questions"]) == first["total"] == 5
    text = json.dumps(first)
    assert "correct_option_id" not in text
    assert "explanation" not in text
    assert start(client, "original-key")["id"] == first["id"]
    assert start(client, "different-key")["id"] == first["id"]
    active = client.get("/v1/progress").json()
    assert active["active_attempt_id"] == first["id"]
    assert active["attempt_count"] == 0
    assert "correct_option_id" not in json.dumps(active)
    final = client.post(f"/v1/attempts/{first['id']}/submit", json={}).json()
    assert final["score"] == 0
    assert start(client, "original-key")["id"] == first["id"]
    assert start(client, "third-key")["id"] != first["id"]


def test_save_validation_revision_scoring_frozen_snapshot(app, client, monkeypatch):
    attempt = start(client)
    original = private_snapshot(app, attempt["id"])
    route = f"/v1/attempts/{attempt['id']}"
    assert client.put(f"{route}/responses/not-real", json={"option_id": None, "revision": 0}).status_code == 422
    assert client.put(f"{route}/responses/{original[0]['id']}", json={"option_id": "not-real", "revision": 0}).status_code == 422
    for item in original[:3]:
        response = client.put(f"{route}/responses/{item['id']}", json={"option_id": item["correct_option_id"], "revision": attempt["revision"]})
        assert response.status_code == 200
        attempt = response.json()
    stale = client.put(f"{route}/responses/{original[0]['id']}", json={"option_id": None, "revision": 0})
    assert stale.status_code == 409
    assert stale.json()["code"] == "stale_revision"
    # Future source edits do not mutate a saved attempt's server grading snapshot.
    monkeypatch.setattr(main, "snapshot_questions", lambda: [])
    assert client.post(f"{route}/submit", json={"score": 5}).status_code == 422
    final = client.post(f"{route}/submit", json={}).json()
    assert final["status"] == "submitted"
    assert final["score"] == 3
    assert sum(item["correct"] for item in final["review"]) == 3
    again = client.post(f"{route}/submit", json={}).json()
    for key in ["status", "score", "review", "revision", "submitted_at"]:
        assert again[key] == final[key]
    assert client.put(f"{route}/responses/{original[0]['id']}", json={"option_id": None, "revision": final["revision"]}).status_code == 409
    progress = client.get("/v1/progress").json()
    assert progress["attempt_count"] == 1
    assert progress["best_score"] == 3


def test_exact_deadline_rejects_write_and_commits_expiry(app, client, monkeypatch):
    attempt = start(client)
    item = private_snapshot(app, attempt["id"])[0]
    with Session(app.state.engine) as db:
        deadline = db.get(Attempt, attempt["id"]).deadline_at
    monkeypatch.setattr(main, "now", lambda: deadline)
    route = f"/v1/attempts/{attempt['id']}"
    rejected = client.put(f"{route}/responses/{item['id']}", json={"option_id": item["correct_option_id"], "revision": 0})
    assert rejected.status_code == 409
    # Assert directly before any GET can lazily expire it.
    with Session(app.state.engine) as db:
        persisted = db.get(Attempt, attempt["id"])
        assert persisted.status == "expired"
        assert persisted.score == 0
        assert persisted.responses == {}
    result = client.get(route).json()
    assert result["submitted_at"] == result["deadline_at"]
    assert client.post(f"{route}/submit", json={}).json()["status"] == "expired"


def test_get_and_progress_expire_lazily(app, client, monkeypatch):
    attempt = start(client)
    with Session(app.state.engine) as db:
        deadline = db.get(Attempt, attempt["id"]).deadline_at
    monkeypatch.setattr(main, "now", lambda: deadline + 1)
    progress = client.get("/v1/progress").json()
    assert progress["active_attempt_id"] is None
    assert progress["attempt_count"] == 1
    assert progress["latest_attempt"]["status"] == "expired"


def test_foreign_attempt_and_progress_isolation(app, client):
    owned = start(client)
    with write_session(app.state.engine) as db:
        second = User(id=str(uuid.uuid4()), owner_slot=2, email="test-only@example.com", display_name="Test fixture", password_hash=main.HASHER.hash(PASSWORD))
        db.add(second)
        db.flush()
        opaque = "test-only-opaque-session"
        db.add(AuthSession(token_hash=main.token_hash(opaque), csrf_token="test-csrf", user_id=second.id, expires_at=main.now() + 3600))
    foreign = TestClient(app)
    foreign.cookies.set(main.COOKIE, opaque)
    foreign.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "test-csrf"})
    route = f"/v1/attempts/{owned['id']}"
    assert foreign.get(route).status_code == 404
    assert foreign.post(f"{route}/submit", json={}).status_code == 404
    assert foreign.put(f"{route}/responses/{owned['questions'][0]['id']}", json={"option_id": None, "revision": 0}).status_code == 404
    assert foreign.get("/v1/progress").json()["latest_attempt"] is None
    assert foreign.get("/v1/lesson").json()["completed"] is False


def test_concurrent_create_and_save_submit_are_serialized(app, client):
    clients = [clone_client(app, client), clone_client(app, client)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        created = list(pool.map(lambda i: start(clients[i], f"concurrent-{i}"), [0, 1]))
    assert created[0]["id"] == created[1]["id"]
    attempt = created[0]
    item = private_snapshot(app, attempt["id"])[0]
    route = f"/v1/attempts/{attempt['id']}"
    def mutate(index):
        if index == 0:
            return clients[0].put(f"{route}/responses/{item['id']}", json={"option_id": item["correct_option_id"], "revision": 0})
        return clients[1].post(f"{route}/submit", json={})
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(mutate, [0, 1]))
    assert outcomes[0].status_code in {200, 409}
    assert outcomes[1].status_code == 200
    final = client.get(route).json()
    assert final["status"] == "submitted"
    assert final["score"] == (1 if outcomes[0].status_code == 200 else 0)
    with Session(app.state.engine) as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == 1


def test_session_expiry_and_validation_never_echo_secrets(app, client, monkeypatch):
    current = main.now()
    monkeypatch.setattr(main, "now", lambda: current + 43201)
    assert client.get("/v1/progress").status_code == 401
    response = client.get("/v1/auth/session")
    assert response.json()["user"] is None
    assert response.json()["setup_required"] is False
    secret = "a" * 129
    response = client.post("/v1/auth/login", json={"email": "owner@example.com", "password": secret})
    assert response.status_code == 422
    assert secret not in response.text


def test_answer_and_scored_attempt_survive_app_restart(app, client):
    attempt = start(client)
    item = private_snapshot(app, attempt["id"])[0]
    route = f"/v1/attempts/{attempt['id']}"
    saved = client.put(f"{route}/responses/{item['id']}", json={"option_id": item["correct_option_id"], "revision": 0})
    assert saved.status_code == 200
    url = app.state.engine.url.render_as_string(hide_password=False)
    restarted = main.create_app(url, {ORIGIN})
    resumed = clone_client(restarted, client)
    persisted = resumed.get(route).json()
    assert persisted["questions"][0]["selected_option_id"] == item["correct_option_id"]
    assert persisted["revision"] == 1
    assert persisted["score"] is None
    assert resumed.post(f"{route}/submit", json={}).json()["score"] == 1
    restarted.state.engine.dispose()
    restarted_again = main.create_app(url, {ORIGIN})
    after = clone_client(restarted_again, client)
    assert after.get("/v1/progress").json()["best_score"] == 1
    assert after.get(route).json()["status"] == "submitted"
    restarted_again.state.engine.dispose()


def test_concurrent_saves_reject_one_stale_revision(app, client):
    attempt = start(client)
    item = attempt["questions"][0]
    clients = [clone_client(app, client), clone_client(app, client)]
    route = f"/v1/attempts/{attempt['id']}/responses/{item['id']}"
    def save(index):
        return clients[index].put(route, json={"option_id": item["options"][index]["id"], "revision": 0})
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, [0, 1]))
    assert sorted(result.status_code for result in results) == [200, 409]
    winner = next(result.json() for result in results if result.status_code == 200)
    persisted = client.get(f"/v1/attempts/{attempt['id']}").json()
    assert persisted["revision"] == 1
    assert persisted["questions"][0]["selected_option_id"] == winner["questions"][0]["selected_option_id"]
