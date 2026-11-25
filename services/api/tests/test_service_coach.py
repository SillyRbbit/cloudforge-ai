"""Three-objective selection, Service evidence, and stable account-scoped resume."""
import pytest
from fastapi.testclient import TestClient

from cloudforge import coach, main, service_case
from cloudforge.catalog import CURRICULUM, get_pack
from cloudforge.exercise_registry import load_exercises
from conftest import ORIGIN
from test_coach import check, post, quiz
from test_coach_scopes import policy, saved, start
from test_followups import advance, make_offer, schedule
from test_service_case import URL, document, saved_check


def end(client, session):
    post(client, session, "end").raise_for_status()


def test_independent_originals_choose_service_then_first_and_repeat_survive(client, app):
    cold = start(client, coach.DASHBOARD)
    assert cold["objective_id"] == coach.WORKLOADS
    end(client, cold)
    config = check(client, coach.SECRET)
    assert start(client, coach.DASHBOARD)["objective_id"] == coach.NETWORKING
    end(client, saved(client, scope=coach.DASHBOARD))
    network = policy(client, True)
    row = start(client, coach.DASHBOARD)
    assert (row["objective_id"], row["target_id"], row["action"]) == (coach.TROUBLE, service_case.ID, "original")
    assert row["evidence"][0]["result_id"] in {config["id"], network["id"]}
    end(client, row)
    draft, first = saved_check(client, document({"tier": "api"}), "selector")
    _, repeat = saved_check(client, document({"tier": "api", "app": "inventory"}), "selector", draft["revision"])
    assert first["case"]["outcome"] == "first_unassisted" and repeat["case"]["outcome"] == "practice_pass"
    row = start(client, coach.DASHBOARD)
    assert row["objective_id"] == coach.WORKLOADS
    scoped = start(client, coach.TROUBLE)
    assert scoped["action"] == "complete" and scoped["evidence"][0]["result_id"] == repeat["id"]
    assert "repeat practice pass" in scoped["reason"]

    rebuilt = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(rebuilt) as reopened:
            reopened.cookies.update(client.cookies)
            reopened.headers.update(client.headers)
            assert start(reopened, coach.DASHBOARD) == row
            assert saved(reopened, scope=coach.TROUBLE) == scoped
            for result in (first, repeat):
                assert reopened.get("/v1/exercise-results/" + result["id"]).json() == result
    finally:
        rebuilt.state.engine.dispose()


@pytest.mark.parametrize(("selector", "finding"), [
    ({"tier": "wrong"}, "matched no Pods"),
    ({"tier": "api", "track": "blue"}, "only some API Pods"),
    ({"app": "inventory"}, "included the worker"),
    ({}, "selector was invalid"),
])
def test_actual_latest_miss_outranks_prior_first_and_uses_one_saved_hint(client, selector, finding):
    draft, first = saved_check(client, document({"tier": "api"}), "selector")
    cold = start(client, coach.DASHBOARD)
    assert cold["evidence"][0]["result_id"] == first["id"] and cold["evidence"][0]["kind"] == "manifest"
    draft, miss = saved_check(client, document(selector), "selector", draft["revision"])
    preserved = start(client, coach.DASHBOARD)
    assert preserved["target_id"] == cold["target_id"]
    candidate = preserved["activity_candidate"]
    assert finding in candidate["reason"] and "3/4" in candidate["reason"]
    assert candidate["evidence"][0]["result_id"] == miss["id"]
    selected = post(client, preserved, "switch_activity").raise_for_status().json()["session"]
    hinted = post(client, selected, "hint").raise_for_status().json()["session"]
    assert hinted["hints_shown"] == 1
    canonical = client.post(URL + "/hint", json={"result_id": miss["id"], "exercise_revision": 1}).raise_for_status().json()
    assert canonical["hints"] == [{"result_id": miss["id"], "text": hinted["hint"]}]
    scoped = start(client, coach.TROUBLE)
    assert scoped["hint"] == hinted["hint"]
    _, repaired = saved_check(client, document({"tier": "api"}), "selector", draft["revision"])
    assert repaired["case"]["outcome"] == "hinted_repair"
    result = saved(client, scope=coach.TROUBLE)
    assert result["evidence"][0]["result_id"] == repaired["id"] and "requested hint" in result["reason"]
    assert [e["result_id"] for e in saved(client, scope=coach.DASHBOARD)["evidence"]] == [repaired["id"], first["id"]]


def test_new_miss_on_same_service_case_replaces_previous_repair_reference(client):
    scope = start(client, coach.TROUBLE)
    draft, no_pods = saved_check(client, document({"tier": "wrong"}), "selector")
    first = start(client, coach.TROUBLE)
    assert first["evidence"][0]["result_id"] == no_pods["id"]
    draft, subset = saved_check(client, document({"track": "blue", "tier": "api"}), "selector", draft["revision"])
    resumed = start(client, coach.TROUBLE)
    assert resumed["id"] == scope["id"] and resumed["action"] == "repair"
    assert resumed["evidence"][0]["result_id"] == subset["id"] and "only some" in resumed["reason"]
    assert client.get(URL).json()["draft"] == draft


def test_inspection_and_quiz_are_distinct_from_a_checked_service_case(client):
    quiz(client, 5, coach.SERVICE_LESSON)
    scoped = start(client, coach.TROUBLE)
    assert "Service selectors quiz scored 5/5" in scoped["reason"]
    assert scoped["action"] == "original" and scoped["evidence"][0]["kind"] == "quiz"
    end(client, scoped)
    client.post(URL + "/inspect", json={"exercise_revision": 1, "evidence_id": "pods"}).raise_for_status()
    scoped = start(client, coach.TROUBLE)
    assert "1 of 3" in scoped["reason"] and not scoped["evidence"]


def test_due_review_beats_case_miss_and_map_keeps_its_draft(client, advance):
    review = make_offer(client)
    schedule(client, review).raise_for_status()
    draft, failed = saved_check(client, document({"tier": "wrong"}), "selector")
    advance(3)
    dash = start(client, coach.DASHBOARD)
    assert (dash["target_id"], dash["action"]) == (review["id"], "followup")
    local = start(client, coach.TROUBLE)
    assert local["evidence"][0]["result_id"] == failed["id"] and "due_review" not in local
    resumed = post(client, dash, "defer_review", review_id=review["id"]).raise_for_status().json()["session"]
    assert resumed["target_id"] == service_case.ID and resumed["evidence"] == local["evidence"]
    assert client.get(URL).json()["draft"] == draft


def test_missing_case_keeps_older_two_objective_installation(client, app, monkeypatch):
    catalog = load_exercises(get_pack(), CURRICULUM)
    del catalog[service_case.ID]
    monkeypatch.setattr(main, "load_exercises", lambda *_: catalog)
    old = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(old) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            row = start(viewer, coach.DASHBOARD)
            assert row["objective_id"] == coach.WORKLOADS and "Neither objective" in row["reason"]
            assert viewer.post("/v1/coach/start", json={"scope": coach.TROUBLE}).status_code == 404
    finally:
        old.state.engine.dispose()
