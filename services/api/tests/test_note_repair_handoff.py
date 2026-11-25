"""Optional recommendations for one frozen Pod prediction and the current Service repair."""
from fastapi.testclient import TestClient
import pytest
import yaml

from cloudforge import followups, main, note_practice
from cloudforge.database import write_session
from cloudforge.models import AuthSession, User
from conftest import ORIGIN, anonymous_client
from test_followups import make_offer, schedule
from test_note_practice import start, submit, url
from test_selector_notes import check, result_url, save
from test_service_case import URL, document, saved_check


def handoff_path(practice, result):
    return url(practice) + "/results/" + result["id"] + "/handoff"


def handoff(client, practice, result):
    return client.get(handoff_path(practice, result)).raise_for_status().json()


@pytest.mark.parametrize(("source_selector", "picks", "focus_id", "terms"), [
    ({"tier": "backend"}, ["ledger-a", "ledger-preview"], "ledger-preview", ["namespace preview", "namespace finance"]),
    ({"tier": "backend"}, ["ledger-b", "ledger-a"], "ledger-a", ['release="stable"', 'release="candidate"']),
    ({"tier": "backend"}, ["ledger-b"], "ledger-b", ["lacks the release label", 'release="candidate"']),
    ({"app": "inventory"}, [], "forecast-v1", ['cycle="daily"', "namespace weather"]),
])
def test_wrong_handoff_uses_exact_saved_result_and_stable_pod_and_label(client, source_selector, picks, focus_id, terms):
    source = check(client, source_selector)
    practice = start(client, save(client, source))
    wrong = submit(client, practice, picks)
    original = wrong["results"][0]
    # The learner changes their prediction. The old handoff still describes the old discrepancy.
    updated = submit(client, wrong, ["forecast-stage"] if not picks else [])
    result = handoff(client, updated, original)
    assert result["action"] == "retry_prediction" and result["prediction_id"] == original["id"]
    assert result["service_result_id"] is None and result["draft_revision"] is None
    assert result["focus"] == next(f for f in original["feedback"] if f["pod_id"] == focus_id)
    assert result["source_result_id"] == source["id"] and result["reason"].count(".") == 1
    assert all(term in result["reason"] for term in terms)
    assert client.get(url(practice)).json() == updated


def test_correct_handoff_uses_submitted_selector_and_preserves_current_draft(client, app, monkeypatch):
    source = check(client, {"tier": "backend"})
    practice = start(client, save(client, source))
    first = submit(client, practice, [])
    correct = first["results"][0]
    target = handoff(client, practice, correct)
    assert target["action"] == "repair_selector" and target["service_result_id"] == source["id"]
    assert "correct first prediction on an unseen fixture" in target["reason"] and "3/4" in target["reason"]

    # A correct saved but unchecked YAML edit cannot establish a manifest repair.
    manifest = "# working edit\n" + yaml.safe_dump(document({"tier": "api"}))
    draft = client.put(URL + "/draft", json={"manifest": manifest, "revision": target["draft_revision"],
                       "exercise_revision": 1, "diagnosis": "readiness"}).raise_for_status().json()
    before = client.get(URL).json()
    still_unresolved = handoff(client, practice, correct)
    assert still_unresolved == {**target, "draft_revision": draft["revision"]}
    assert client.get(URL).json() == before

    # The diagnosis is wrong, but the submitted selector itself passed.
    partial = client.post(URL + "/check", json={"draft_revision": draft["revision"], "exercise_revision": 1}).json()
    assert partial["score"] == 3
    resolved = handoff(client, practice, correct)
    assert resolved["action"] == "view_resolution" and resolved["service_result_id"] == partial["id"]
    assert resolved["draft_revision"] is None and resolved["source_result_id"] == source["id"]
    assert "3/4" in resolved["reason"] and "matched both" in resolved["reason"]

    confirmed = check(client, {"tier": "api", "app": "inventory"})
    assert confirmed["score"] == 4 and handoff(client, practice, correct) == resolved

    latest = check(client, {"tier": "api", "track": "green"})
    target = handoff(client, practice, correct)
    assert target["action"] == "repair_selector" and target["service_result_id"] == latest["id"]
    assert "missed an intended API Pod" in target["reason"] and target["source_result_id"] == source["id"]
    recovered = check(client, {"tier": "api"})
    check(client, {"tier": "api", "app": "inventory"})
    resolution = handoff(client, practice, correct)
    assert resolution["service_result_id"] == recovered["id"] and "4/4" in resolution["reason"]
    revision = client.get(URL).json()["draft"]["revision"]
    bad_draft, unreadable = saved_check(client, "bad", "selector", revision)
    unresolved = handoff(client, practice, correct)
    assert unresolved["action"] == "repair_selector" and unresolved["service_result_id"] == unreadable["id"]
    assert "could not be checked" in unresolved["reason"] and unresolved["draft_revision"] == bad_draft["revision"]
    assert client.get(result_url(source)).json() == source

    monkeypatch.setattr(note_practice, "FIXTURE_FILE", note_practice.FIXTURE_FILE.with_suffix(".missing"))
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert handoff(viewer, practice, correct) == unresolved
            assert viewer.get(URL).json()["draft"] == bad_draft
            assert viewer.get(result_url(partial)).json() == partial
    finally:
        restarted.state.engine.dispose()


def test_handoff_keeps_due_date_unfinished_session_assistance_and_prediction_history(client):
    # An accepted review for today remains available while the learner uses the handoff.
    offer = make_offer(client)
    accepted = schedule(client, offer, scheduled_date=followups.today(main.now())).raise_for_status().json()
    assert accepted["available"]
    source = check(client, {"tier": "backend"})
    practice = start(client, save(client, source))
    checked = submit(client, practice, ["ledger-a"])
    repaired = submit(client, checked, [])
    repeated = submit(client, repaired, [])
    active = client.post("/v1/coach/start", json={"scope": "dashboard"}).raise_for_status().json()["session"]
    assert active["target_id"] == accepted["id"]
    before = {path: client.get(path).raise_for_status().json() for path in (
        URL, result_url(source), url(practice), "/v1/coach/followups", "/v1/coach?scope=dashboard")}
    reasons = [handoff(client, practice, prediction)["reason"] for prediction in repeated["results"]]
    assert "repeat prediction" in reasons[0] and "on retry" in reasons[1] and "extra Pod" in reasons[2]
    assert {path: client.get(path).json() for path in before} == before


def test_handoff_rejects_foreign_accounts_and_mismatched_result_ids(client, app):
    source = check(client, {"tier": "backend"})
    practice = start(client, save(client, source))
    checked = submit(client, practice, [])
    prediction = checked["results"][0]
    other_practice = start(client, save(client, source, "matched"))
    assert client.get(handoff_path(other_practice, prediction)).status_code == 404
    with write_session(app.state.engine) as db:
        db.add(User(id="other-owner", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-session"), csrf_token="foreign-token",
                           user_id="other-owner", expires_at=main.now()+300))
    with anonymous_client(app) as anonymous, TestClient(app) as foreign:
        foreign.cookies.set(main.COOKIE, "other-session")
        foreign.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "foreign-token"})
        path = handoff_path(practice, prediction)
        assert anonymous.get(path).status_code == 401 and foreign.get(path).status_code == 404
        other_source = check(foreign, {"tier": "backend"})
        foreign_assignment = start(foreign, save(foreign, other_source))
        check(foreign, {"tier": "api"})
        assert foreign.get(handoff_path(foreign_assignment, prediction)).status_code == 404
        assert handoff(client, practice, prediction)["service_result_id"] == source["id"]
