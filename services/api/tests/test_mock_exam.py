"""Synthetic operator receipts in disposable learner stores. No Kubernetes access."""
from concurrent.futures import ThreadPoolExecutor
import time

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from cloudforge import main
from cloudforge.database import write_session
from cloudforge.mock_exam import FORM_B_REVISION, B_TICKETS, REVISION, TICKETS, finish, state
from cloudforge.models import MockExam
from conftest import ORIGIN


PATH = "/v1/cka/mock-exams"


@pytest.mark.parametrize("form,revision,tickets", [("A", REVISION, TICKETS), ("B", FORM_B_REVISION, B_TICKETS)])
def test_lifecycle(app, client, form, revision, tickets):
    engine = app.state.engine
    if engine.dialect.name != "sqlite":
        pytest.skip("The terminal pilot requires file-backed SQLite.")
    options = client.get(PATH + "/availability").json()
    assert options["terminal_available"] and options["forms"] == [
        {"form": "A", "fixture_revision": REVISION}, {"form": "B", "fixture_revision": FORM_B_REVISION}]
    assert client.get(PATH).json() == []
    assert client.post(PATH, json={"form": "X"}).status_code == 422
    row = client.post(PATH, json={"form": form}).raise_for_status().json()
    assert (row["form"], row["fixture_revision"]) == (form, revision)
    other = "A" if form == "B" else "B"
    assert client.post(PATH, json={"form": other}).status_code == 409
    key = row["id"]
    assert row["state"] == "preparing" and row["result"] is None and row["deadline"] is None
    assert client.post(PATH, json={}).json()["id"] == key
    start = PATH + "/" + key + "/start"
    assert client.post(start, json={}).status_code == 409
    with write_session(engine) as db:
        db.get(MockExam, key).prepared_at = time.time()
    assert client.post(start, json={"points": 100}).status_code == 422
    assert client.post(start, json={}, headers={"X-CSRF-Token": "bad"}).status_code == 403
    with ThreadPoolExecutor(2) as pool:
        started = list(pool.map(lambda _: client.post(start, json={}).raise_for_status().json(), range(2)))
    assert started[0]["deadline"] == started[1]["deadline"]
    assert started[0]["state"] == "running" and "explanation" not in str(started[0])
    assert client.post(PATH + "/" + key + "/submit", json={"points": 100}).status_code == 404
    observations = {t.id: (i % 2 == 0, "Synthetic operator observation.") for i, t in enumerate(tickets)}
    with write_session(engine) as db:
        attempt = db.get(MockExam, key)
        assert 1795 < attempt.deadline_at - time.time() <= 1800
        with pytest.raises(ValueError):
            finish(attempt, {tickets[0].id: observations[tickets[0].id]}, time.time())
        with pytest.raises(ValueError, match="unavailable for every ticket"):
            finish(attempt, {key: (None, "Evidence unavailable.") for key in observations}, time.time())
        assert attempt.result is None
        observations[tickets[1].id] = (None, "Could not observe the route.")
        attempt.journal = {"sealed": True}
        assert state(attempt, time.time()) == "grading"
        assert attempt.result is None
        result = finish(attempt, observations, time.time())
        assert result["points"] == 50
        assert [f["points"] for f in result["findings"]] == [25, 0, 25, 0]
        assert [f["status"] for f in result["findings"]] == ["passed", "unavailable", "passed", "unmet"]
        assert finish(attempt, {}, time.time() + 2000) == result
    restored = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    with TestClient(restored) as browser:
        assert browser.get(PATH).status_code == 401
        browser.cookies.update(client.cookies)
        item, = browser.get(PATH).raise_for_status().json()
        assert (item["id"], item["deadline"], item["result"]) == (key, started[0]["deadline"], result)
    restored.state.engine.dispose()
    with write_session(engine) as db:
        db.get(MockExam, key).cleaned_at = time.time()
    new = client.post(PATH, json={"form": other}).json()
    assert new["form"] == other
    old = next(item for item in client.get(PATH).json() if item["id"] == key)
    assert (old["form"], old["result"], old["deadline"]) == (form, result, started[0]["deadline"])
    assert new["namespace"] != row["namespace"] and new["result"] is None


@pytest.mark.parametrize("form", ["A", "B"])
def test_expiry_and_interrupted_cleanup(app, client, form):
    engine = app.state.engine
    if engine.dialect.name != "sqlite":
        pytest.skip("The terminal pilot requires file-backed SQLite.")
    key = client.post(PATH, json={"form": form}).json()["id"]
    with write_session(engine) as db:
        row = db.get(MockExam, key)
        row.prepared_at = time.time() - 1850
        row.journal = {"closing": True}
    assert client.post(PATH + "/" + key + "/start", json={}).status_code == 409
    with write_session(engine) as db:
        row = db.get(MockExam, key)
        row.journal = {}
        row.deadline_at = time.time() - 1
        assert state(row, row.deadline_at) == "expired"
        with pytest.raises(ValueError):
            finish(row, {}, time.time())
    assert client.get(PATH).json()[0]["result"] is None
    assert client.get(PATH).json()[0]["state"] == "expired"


def test_upgrade_from_29(app):
    engine = app.state.engine
    from cloudforge.database import initialize, SCHEMA_VERSION
    with engine.begin() as db:
        db.execute(text("DROP TABLE cka_mock_exams"))
        db.execute(text("UPDATE schema_version SET version=29"))
    initialize(engine)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM cka_mock_exams")) == 0
        assert db.scalar(text("SELECT version FROM schema_version")) == SCHEMA_VERSION



def test_postgresql_preflight_keeps_history_readable_and_rejects_new_work(app, client, monkeypatch):
    engine = app.state.engine
    if engine.dialect.name == "sqlite":
        # Exercise the same URL-based preflight in the usual SQLite test suite.
        # With the disposable PostgreSQL fixture this uses the genuine engine.
        monkeypatch.setattr(engine, "url", make_url("postgresql://example.invalid/cloudforge"))
    assert client.get(PATH + "/availability").json()["terminal_available"] is False
    assert client.post(PATH, json={"form": "B"}).status_code == 409
    assert client.get(PATH).json() == []
    assert client.post(PATH, json={}).status_code == 409
    assert client.post(PATH + "/no-attempt/start", json={}).status_code == 409
    assert client.get(PATH).json() == []


def test_revision_one_results_are_still_readable(app, client):
    if app.state.engine.dialect.name != "sqlite":
        pytest.skip("The terminal pilot requires file-backed SQLite.")
    key = client.post(PATH, json={}).raise_for_status().json()["id"]
    with write_session(app.state.engine) as db:
        row = db.get(MockExam, key)
        row.fixture_revision = 1
        row.prepared_at = time.time()
    assert client.post(PATH + f"/{key}/start", json={}).status_code == 409
    with write_session(app.state.engine) as db:
        row = db.get(MockExam, key)
        row.result = {"checked_at": "2026-11-29T00:00:00Z", "points": 25,
                      "total": 100, "findings": [{"task": "capacity", "points": 25,
                                                 "observation": "Saved evidence.", "explanation": "Saved explanation."}]}
    item, = client.get(PATH).raise_for_status().json()
    assert item["form"] == "A" and item["fixture_revision"] == 1 and len(item["tasks"]) == 4
    assert item["result"]["findings"][0]["observation"] == "Saved evidence."


@pytest.mark.parametrize("future_history", [False, True], ids=["empty", "future-cleaned"])
def test_competing_forms_share_one_reservation(app, client, future_history):
    if app.state.engine.dialect.name != "sqlite":
        pytest.skip("Local reservations require file-backed SQLite.")
    if future_history:
        old_id = client.post(PATH, json={"form": "A"}).raise_for_status().json()["id"]
        future = time.time() + 86400
        with write_session(app.state.engine) as db:
            row = db.get(MockExam, old_id)
            row.created_at = future
            row.prepared_at = future + 1
            row.deadline_at = future + 1802
            finish(row, {t.id: (i == 0, "Historical observation.") for i, t in enumerate(TICKETS)}, future + 60)
            row.cleaned_at = future + 61
        previous, = client.get(PATH).raise_for_status().json()
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda form: client.post(PATH, json={"form": form}), ("A", "B")))
    assert sorted(r.status_code for r in responses) == [200, 409]
    history = client.get(PATH).raise_for_status().json()
    current, = [item for item in history if not item["cleaned"]]
    winner = next(r.json() for r in responses if r.is_success)
    assert (current["id"], current["form"]) == (winner["id"], winner["form"])
    for payload in ({"form": winner["form"]}, {}):
        assert client.post(PATH, json=payload).raise_for_status().json()["id"] == winner["id"]
    if future_history:
        old, = [item for item in history if item["cleaned"]]
        assert (old["id"], old["deadline"], old["result"]) == (old_id, previous["deadline"], previous["result"])
