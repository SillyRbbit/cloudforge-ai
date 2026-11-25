"""Account-owned selector predictions use frozen snapshots and separate grading."""
from concurrent.futures import ThreadPoolExecutor
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from cloudforge import main, note_practice
from cloudforge.database import SCHEMA_VERSION, initialize, write_session
from cloudforge.models import AuthSession, NotePractice, NotePracticeResult, User
from conftest import ORIGIN, anonymous_client
from test_selector_notes import check, result_url, save
from test_service_case import URL


def start(client, note):
    return client.post("/v1/notes/" + note["id"] + "/practice").raise_for_status().json()


def url(practice):
    return "/v1/note-practices/" + practice["id"]


def choice(practice, pods, *, no=False):
    return {"revision": practice["revision"], "selected_pod_ids": pods, "no_pods_match": no}


def submit(client, practice, pods):
    return client.post(url(practice) + "/checks", json=choice(practice, pods, no=not pods)).raise_for_status().json()


@pytest.mark.parametrize(("selector", "finding", "expected", "opposite"), [
    ({"tier": "backend"}, "none", [], ["ledger-a", "ledger-b", "settlement-writer", "ledger-preview"]),
    ({"tier": "api", "track": "green"}, "subset", ["charts-east"], ["charts-west", "renderer", "charts-sandbox"]),
    ({"app": "inventory"}, "unintended", ["forecast-v1", "forecast-v2", "index-builder"], ["forecast-stage"]),
])
def test_frozen_exercises_selection_grading_and_repair(client, selector, finding, expected, opposite):
    miss = check(client, selector)
    note = save(client, miss)
    assert note["failure_type"] == finding
    client.patch("/v1/notes/" + note["id"], json={"revision": 1, "text": "An unrelated thought."}).raise_for_status()
    coach = client.post("/v1/coach/start", json={"scope": "dashboard"}).raise_for_status().json()
    before = client.get(URL).json()
    reviews = client.get("/v1/coach/followups").json()
    practice = start(client, note)
    assert practice["source_result_id"] == miss["id"] and practice["note_id"] == note["id"]
    assert practice["fixture"]["revision"] == 1 and practice["results"] == []
    assert set(practice["fixture"]) == {"id", "revision", "service_name", "namespace", "selector", "pods"}
    assert all(set(pod) == {"id", "name", "namespace", "labels"} for pod in practice["fixture"]["pods"])
    assert set(expected+opposite) == {pod["id"] for pod in practice["fixture"]["pods"]}
    wrong = submit(client, practice, opposite)
    result = wrong["results"][0]
    assert result["correct"] is False and result["outcome"] == "incorrect"
    assert {row["pod_id"] for row in result["feedback"]} == set(expected+opposite)
    for row in result["feedback"]:
        assert row["matched"] == (row["pod_id"] in expected)
        assert row["selected"] == (row["pod_id"] in opposite)
        assert row["name"] in row["explanation"] and row["namespace"] in row["explanation"]
        for key, value in practice["fixture"]["selector"].items():
            assert f'{key}="{value}"' in row["explanation"]
    repaired = submit(client, wrong, expected)
    success, original = repaired["results"]
    assert success["correct"] and success["outcome"] == "retry" and not success["feedback"]
    assert original == result
    assert submit(client, repaired, expected)["results"][0]["outcome"] == "repeat"
    assert client.get(URL).json() == before and client.get(result_url(miss)).json() == miss
    assert client.get("/v1/coach?scope=dashboard").json()["session"] == coach["session"]
    assert client.get("/v1/coach/followups").json() == reviews


def test_repeated_start_draft_and_check_and_stale_concurrent_choices(client):
    note = save(client, check(client, {"tier":"backend"}))
    with ThreadPoolExecutor(max_workers=2) as pool:
        a,b = list(pool.map(lambda _: start(client, note), range(2)))
    assert a == b
    path = url(a)
    first = choice(a, ["ledger-preview"])
    draft = client.put(path + "/draft", json=first).raise_for_status().json()
    assert draft["revision"] == a["revision"]+1 and start(client, note) == draft
    assert client.put(path+"/draft", json=first).json() == draft
    stale = choice(a, [], no=True)
    for method, suffix in [("PUT", "/draft"), ("POST", "/checks")]:
        assert client.request(method,path+suffix,json=stale).status_code == 409
    for invalid in [choice(draft, ["ledger-a"], no=True), choice(draft, ["unknown"]), choice(draft, ["ledger-a","ledger-a"])]:
        assert client.post(path+"/checks", json=invalid).status_code == 422
    assert client.post(path+"/checks", json=choice(draft, [])).status_code == 422
    with ThreadPoolExecutor(max_workers=2) as pool:
        copies = list(pool.map(lambda _: submit(client, draft, []), range(2)))
    assert copies[0] == copies[1] and len(copies[0]["results"]) == 1
    assert copies[0]["results"][0]["outcome"] == "fresh_first"
    # A delayed replay resurfaces its own stable result even after another check.
    later = submit(client, copies[0], ["ledger-b"])
    replay = submit(client, draft, [])
    assert replay == later
    original = next(row for row in replay["results"] if row["submitted_revision"] == draft["revision"])
    assert original == copies[0]["results"][0]


def test_same_fixture_exposure_across_notes_and_deletion(client):
    miss = check(client, {"tier":"backend"})
    first_note = save(client, miss)
    second_note = save(client, miss, "matched")
    first = start(client, first_note)
    second = start(client, second_note)
    assert second["id"] != first["id"] and second["fixture"] == first["fixture"]
    assert submit(client, second, [])["results"][0]["outcome"] == "repeat"
    assert submit(client, first, [])["results"][0]["outcome"] == "repeat"
    assert client.delete("/v1/notes/" + first_note["id"]).status_code == 204
    assert client.delete("/v1/notes/" + second_note["id"]).status_code == 204
    reopened = start(client, save(client, miss))
    assert submit(client, reopened, [])["results"][0]["outcome"] == "repeat"


def test_migration_and_restart_pin_exact_draft_note_grade_and_history(client, app, monkeypatch):
    miss = check(client, {"tier":"backend"})
    note = save(client, miss)
    with app.state.engine.begin() as connection:
        NotePracticeResult.__table__.drop(connection)
        NotePractice.__table__.drop(connection)
        connection.execute(text("UPDATE schema_version SET version=10 WHERE id=1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    with app.state.engine.connect() as connection:
        assert connection.execute(text("SELECT version FROM schema_version WHERE id=1")).scalar_one() == SCHEMA_VERSION
    practice = start(client, note)
    checked = submit(client, practice, ["ledger-a"])
    with write_session(app.state.engine) as db:
        persisted = db.get(NotePracticeResult, checked["results"][0]["id"])
        assert "submitted_revision" not in persisted.snapshot
        assert checked["results"][0]["submitted_revision"] == persisted.submitted_revision
    changed = client.put(url(checked)+"/draft", json=choice(checked, [], no=True)).raise_for_status().json()
    monkeypatch.setattr(note_practice, "FIXTURE_FILE", note_practice.FIXTURE_FILE.with_suffix(".missing"))
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert start(viewer, note) == changed == viewer.get(url(checked)).json()
            repaired = submit(viewer, changed, [])
            assert repaired["results"][1] == checked["results"][0] and repaired["results"][0]["outcome"] == "retry"
            assert viewer.get("/v1/notes/" + note["id"]).json() == note
            assert viewer.get(result_url(miss)).json() == miss
    finally:
        restarted.state.engine.dispose()


def test_authentication_csrf_ownership_and_fixture_exposure_are_account_scoped(client, app):
    note = save(client, check(client, {"tier":"backend"}))
    practice = start(client, note)
    source = "/v1/notes/" + note["id"] + "/practice"
    path = url(practice)
    with write_session(app.state.engine) as db:
        db.add(User(id="other-owner", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-session"), csrf_token="csrf",
                           user_id="other-owner", expires_at=main.now()+600))
    with anonymous_client(app) as anonymous, TestClient(app) as foreign:
        foreign.cookies.set(main.COOKIE, "other-session")
        foreign.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "csrf"})
        assert anonymous.get(path).status_code == 401 and foreign.get(path).status_code == 404
        for method, route, body in [("POST", source, None), ("PUT", path+"/draft", choice(practice, [])),
                                    ("POST", path+"/checks", choice(practice, [], no=True))]:
            assert foreign.request(method, route, json=body).status_code == 404
            assert client.request(method, route, headers={"X-CSRF-Token":"wrong"}, json=body).status_code == 403
        own = start(foreign, save(foreign, check(foreign, {"tier":"backend"})))
        assert own["fixture"] == practice["fixture"]
        assert submit(foreign, own, [])["results"][0]["outcome"] == "fresh_first"
    assert start(client, note) == practice and submit(client, practice, [])["results"][0]["outcome"] == "fresh_first"


def test_invalid_finding_fixture_fails_validation(tmp_path, monkeypatch):
    fixtures = json.loads(note_practice.FIXTURE_FILE.read_text())
    fixtures[0]["fixture"]["pods"][0]["labels"]["release"] = "candidate"
    changed = tmp_path/"changed.json"
    changed.write_text(json.dumps(fixtures))
    monkeypatch.setattr(note_practice, "FIXTURE_FILE", changed)
    with pytest.raises(ValueError, match="does not demonstrate none"):
        note_practice.load_fixtures()


def test_reviewed_fixture_cannot_silently_change_within_a_revision(tmp_path, monkeypatch):
    fixtures = json.loads(note_practice.FIXTURE_FILE.read_text())
    fixtures[0]["fixture"]["service_name"] = "different-name"
    changed = tmp_path / "changed.json"
    changed.write_text(json.dumps(fixtures))
    monkeypatch.setattr(note_practice, "FIXTURE_FILE", changed)
    with pytest.raises(ValueError, match="digest changed"):
        note_practice.load_fixtures()
