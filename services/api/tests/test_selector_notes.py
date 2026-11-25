"""Acceptance, privacy, and recall of immutable selector evidence in personal notes."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from cloudforge import main, result_explanations
from cloudforge.database import write_session
from cloudforge.models import AuthSession, User
from conftest import ORIGIN, anonymous_client
from test_service_case import URL, document, saved_check
from test_selector_questions import ask, path, update_result


def result_url(result):
    return "/v1/exercise-results/" + result["id"]


def note_path(result, question="worker"):
    return path(result, question) + "/note"


def suggestion_url(result):
    return result_url(result) + "/note-suggestion"


def suggest(client, result):
    return client.get(suggestion_url(result)).raise_for_status().json()["suggestion"]


def save(client, result, question="worker"):
    answer = ask(client, result, question)
    return client.post(note_path(result, question), json={"text": answer["suggested_takeaway"]}).raise_for_status().json()


def check(client, selector):
    draft = client.get(URL).raise_for_status().json()["draft"]
    return saved_check(client, document(selector), "selector", draft["revision"] if draft else 0)[1]


@pytest.mark.parametrize(("selector", "question", "pod", "comparison"), [
    ({"tier": "backend"}, "matched", "api-blue", 'tier="backend"'),
    ({"tier": "api", "track": "green"}, "missed", "api-blue", 'track="green"'),
    ({"app": "inventory"}, "worker", "worker-blue", 'app="inventory"'),
])
def test_proposed_takeaway_uses_submitted_selector_and_frozen_pod(client, selector, question, pod, comparison):
    miss = check(client, selector)
    proposed = ask(client, miss, question)["suggested_takeaway"]
    assert pod in proposed and comparison in proposed and len(proposed) <= 600
    assert client.get("/v1/notes").json()["notes"] == []


def test_accept_only_once_freezes_evidence_and_preserves_grades_and_assistance(client, app, monkeypatch):
    miss = check(client, {"app": "inventory"})
    url = note_path(miss)
    assert client.post(url, json={"text": "Before I ask"}).status_code == 409
    answer = ask(client, miss, "worker")
    assert 'app="inventory"' in answer["suggested_takeaway"] and "worker-blue" in answer["suggested_takeaway"]
    assert client.get("/v1/notes").json()["notes"] == []
    learning = client.get(URL).json()
    with ThreadPoolExecutor(max_workers=2) as pool:
        copies = list(pool.map(lambda _: client.post(url, json={"text": "  My takeaway.  "}).raise_for_status().json(), range(2)))
    note = copies[0]
    assert copies[1] == note
    assert note["evidence"] == answer and note["citation"] == answer["citation"] and note["text"] == "My takeaway."
    assert note["result_id"] == miss["id"] and note["failure_type"] == "unintended"
    assert client.get("/v1/notes").json()["notes"] == [note]
    detail = "/v1/notes/" + note["id"]
    edited = client.patch(detail, json={"text": "The worker also had the app label.", "revision": 1}).raise_for_status().json()
    assert edited["revision"] == 2 and edited["created_at"] == note["created_at"] and edited["evidence"] == answer
    assert client.patch(detail, json={"text": "Stale edit", "revision": 1}).status_code == 409
    assert client.post(url, json={"text": "Old retry"}).json() == edited
    assert client.get(URL).json() == learning
    assert client.get(result_url(miss)).json() == miss

    monkeypatch.setattr(result_explanations, "SOURCE_FILE", result_explanations.SOURCE_FILE.with_suffix(".missing"))
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert viewer.get(detail).json() == edited
            assert viewer.get(result_url(miss)).json() == miss
            assert viewer.post(url, json={"text": "Retry after restart"}).json() == edited
            assert viewer.get(URL).json() == learning
    finally:
        restarted.state.engine.dispose()


def test_most_recent_same_failure_deletion_and_dismissal_leave_activity_intact(client):
    active = client.post("/v1/coach/start", json={"scope": "dashboard"}).raise_for_status().json()["session"]["id"]
    first = check(client, {"app": "inventory"})
    first_note = save(client, first)
    assert suggest(client, first) is None
    second = check(client, {"tier": "worker"})
    assert suggest(client, second)["note"] == first_note
    second_note = save(client, second, "matched")
    zero = check(client, {"tier": "backend"})
    save(client, zero, "missed")
    assert suggest(client, zero) is None
    later = check(client, {"track": "blue"})
    suggested = suggest(client, later)
    assert suggested["note"] == second_note and "worker" in suggested["reason"]
    assert client.delete("/v1/notes/" + second_note["id"]).status_code == 204
    assert client.get("/v1/notes/" + second_note["id"]).status_code == 404
    assert suggest(client, later)["note"] == first_note
    before = client.get(URL).json()
    for _ in range(2):
        assert client.post(suggestion_url(later) + "/dismiss").raise_for_status().json()["suggestion"] is None
    assert suggest(client, later) is None
    assert client.get(URL).json() == before
    assert client.get("/v1/coach?scope=dashboard").json()["session"]["id"] == active
    next_miss = check(client, {"app": "inventory"})
    assert suggest(client, next_miss)["note"] == first_note
    assert client.delete("/v1/notes/" + first_note["id"]).status_code == 204
    assert suggest(client, next_miss) is None
    assert client.get(result_url(first)).json() == first


def test_notes_accepted_after_a_check_cannot_appear_on_that_check(client, monkeypatch):
    first = check(client, {"app": "inventory"})
    second = check(client, {"tier": "worker"})
    save(client, first)
    assert suggest(client, second) is None
    third = check(client, {"app": "inventory"})
    assert suggest(client, third)["note"]["result_id"] == first["id"]
    # The ID breaks exact timestamp ties repeatably, regardless of query order.
    timestamp = main.now()
    monkeypatch.setattr(main, "now", lambda: timestamp)
    one = save(client, second)
    two = save(client, second, "matched")
    latest = check(client, {"tier": "worker"})
    assert suggest(client, latest)["note"]["id"] == min(one["id"], two["id"])


@pytest.mark.parametrize("bad", [" ", "a" * 601, "bad\x00text"])
def test_private_note_text_is_validated(client, bad):
    miss = check(client, {"tier": "worker"})
    ask(client, miss, "worker")
    assert client.post(note_path(miss), json={"text": bad}).status_code == 422
    assert client.get("/v1/notes").json()["notes"] == []


def test_unsupported_answer_and_nonselector_misses_cannot_create_notes(client, app):
    miss = check(client, {"tier": "worker"})
    ask(client, miss, "worker")
    update_result(app, miss, lambda snapshot: snapshot.update(manifest="!"))
    assert ask(client, miss, "worker")["suggested_takeaway"] is None
    assert client.post(note_path(miss), json={"text": "Missing evidence"}).status_code == 409
    ok = check(client, {"tier": "api"})
    assert client.post(note_path(ok), json={"text": "No selector miss"}).status_code == 404
    assert suggest(client, ok) is None
    assert client.get("/v1/notes").json()["notes"] == []


def test_other_owner_cannot_read_or_mutate_notes_evidence_or_suggestions(client, app):
    miss = check(client, {"tier": "worker"})
    note = save(client, miss)
    newer = check(client, {"app": "inventory"})
    detail = "/v1/notes/" + note["id"]
    with write_session(app.state.engine) as db:
        db.add(User(id="other-owner", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-session"), csrf_token="other-csrf",
                           user_id="other-owner", expires_at=main.now() + 300))
    with TestClient(app) as foreign:
        foreign.cookies.set(main.COOKIE, "other-session")
        foreign.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "other-csrf"})
        assert foreign.get("/v1/notes").json() == {"notes": []}
        assert foreign.get(detail).json() == foreign.get("/v1/notes/unknown").json()
        assert foreign.get(detail).status_code == 404
        assert foreign.patch(detail, json={"text": "Changed", "revision": 1}).status_code == 404
        assert foreign.delete(detail).status_code == 404
        assert foreign.post(note_path(miss), json={"text": "Keep"}).status_code == 404
        assert foreign.get(result_url(miss)).status_code == 404
        assert foreign.get(suggestion_url(newer)).status_code == 404
        assert foreign.post(suggestion_url(newer) + "/dismiss").status_code == 404
        own_miss = check(foreign, {"app": "inventory"})
        assert suggest(foreign, own_miss) is None
    for verb, route, data in [("POST", note_path(miss), {"text": "Bad"}),
                              ("PATCH", detail, {"text": "Bad", "revision": 1}),
                              ("DELETE", detail, None), ("POST", suggestion_url(newer) + "/dismiss", None)]:
        assert client.request(verb, route, headers={"X-CSRF-Token": "invalid"}, json=data).status_code == 403
    with anonymous_client(app) as anonymous:
        assert anonymous.get("/v1/notes").status_code == 401
        assert anonymous.get(detail).status_code == 401
    assert client.get(detail).json() == note
    assert suggest(client, newer)["note"] == note
