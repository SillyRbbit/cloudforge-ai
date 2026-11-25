"""Worker-routing reviews through the same owner-visible APIs as the case editor."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, timedelta

import pytest
import yaml
from fastapi.testclient import TestClient

from cloudforge import coach, main, service_case
from cloudforge.catalog import CURRICULUM, get_pack
from cloudforge.exercise_registry import load_exercises
from conftest import ORIGIN
from test_coach import post
from test_coach_scopes import saved, start
from test_followups import URL, advance, make_offer, read, schedule
from test_network_followups import offer_policy
from test_service_case import URL as ORIGINAL, document, saved_check

TASK = load_exercises(get_pack(), CURRICULUM)[service_case.FOLLOWUP_ID]


def offer_case(client, hint=False):
    prior = client.get(ORIGINAL).raise_for_status().json()["draft"]
    draft, miss = saved_check(client, document({"app": "inventory"}), "selector", prior["revision"] if prior else 0)
    session = start(client, coach.TROUBLE)
    if session["action"] != "repair":
        session = post(client, session, "switch_activity").raise_for_status().json()["session"]
    assert session["evidence"][0]["result_id"] == miss["id"]
    if hint:
        post(client, session, "hint").raise_for_status()
    _, passed = saved_check(client, document({"tier": "api"}), "selector", draft["revision"])
    review = read(client, passed)
    assert review["objective_id"] == coach.TROUBLE and review["status"] == "offered"
    assert "including the worker" in review["reason"] and "4/4" in review["reason"]
    assert ("with a coach hint" if hint else "without requesting a coach hint") in review["reason"]
    assert review["suggested_date"] == str(date.fromtimestamp(main.now()) + timedelta(days=3))
    return review, passed


def path(review):
    return "/v1/exercises/" + review["exercise_id"]


def check_case(client, review, selector, diagnosis="selector"):
    endpoint = path(review)
    workspace = client.get(endpoint).raise_for_status().json()
    doc = yaml.safe_load(workspace["case"]["starter_manifest"])
    doc["spec"]["selector"] = selector
    draft = client.put(endpoint + "/draft", json={"revision": workspace["draft"]["revision"] if workspace["draft"] else 0,
        "exercise_revision": 1, "manifest": yaml.safe_dump(doc), "diagnosis": diagnosis}).raise_for_status().json()
    checked = client.post(endpoint + "/check", json={"draft_revision": draft["revision"],
        "exercise_revision": 1}).raise_for_status().json()
    return draft, checked


def test_fresh_case_then_repeat_remember_independent_result_until_newer_miss(client, advance):
    first, original_repair = offer_case(client, hint=True)
    repeat, _ = offer_case(client)
    for review in (first, repeat):
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: schedule(client, review).raise_for_status().json(), range(2)))
        assert responses[0] == responses[1]
    assert len(client.get(URL).json()["reviews"]) == 2
    assert client.get(path(first)).status_code == 409
    assert client.get("/v1/exercises/" + service_case.FOLLOWUP_ID).status_code == 404
    assert client.get("/v1/lessons/cka-service-selectors").json()["exercises"][0]["id"] == service_case.ID
    advance(3)
    case = client.post(path(first) + "/inspect", json={"evidence_id": "endpointslice", "exercise_revision": 1}).raise_for_status().json()
    assert case["inspected"] == ["endpointslice"] and not case["hints"]
    _, independent = check_case(client, first, {"component": "http"})
    assert independent["label"] == "manifest checked" and independent["score"] == 4
    assert independent["case"]["outcome"] == read(client, first)["outcome"] == "first_unassisted"
    assert independent["case"]["inspected"] == ["endpointslice"] and independent["case"]["hints"] == []
    assert original_repair["case"]["outcome"] == "hinted_repair"
    assert read(client, first)["first_result_id"] == read(client, first)["last_result_id"] == independent["id"]
    _, again = check_case(client, repeat, {"suite": "ledger", "component": "http"})
    assert again["case"]["outcome"] == read(client, repeat)["outcome"] == "practice_pass"
    dashboard = start(client, coach.DASHBOARD)
    assert dashboard["objective_id"] == coach.WORKLOADS and "earlier fresh first" in dashboard["reason"]
    assert [(e["kind"], e["result_id"], e["review_id"]) for e in dashboard["evidence"]] == [
        ("delayed_review", again["id"], repeat["id"]), ("delayed_review", independent["id"], first["id"])]
    post(client, dashboard, "end").raise_for_status()
    before = client.get(ORIGINAL).json()["draft"]
    _, failed = saved_check(client, document({"track": "blue"}), "selector", before["revision"])
    dashboard = start(client, coach.DASHBOARD)
    assert dashboard["action"] == "repair" and dashboard["evidence"][0]["result_id"] == failed["id"]
    for result in (original_repair, independent, again):
        assert client.get("/v1/exercise-results/" + result["id"]).json() == result


@pytest.mark.parametrize("hint", [False, True])
def test_review_miss_hints_resume_and_frozen_outcomes(client, app, advance, hint):
    review, original = offer_case(client)
    schedule(client, review).raise_for_status()
    advance(3)
    primary = start(client, coach.TROUBLE)
    assert primary["action"] == "followup" and primary["target_id"] == review["id"]
    draft, miss = check_case(client, review, {"suite": "ledger"})
    assert miss["case"]["outcome"] == "miss" and miss["score"] == 3
    failed = read(client, review)
    assert "exclude the worker" in failed["recommendation"]
    evidence = saved(client, scope=coach.TROUBLE)["evidence"][0]
    assert (evidence["kind"], evidence["objective_id"], evidence["result_id"]) == ("delayed_review", coach.TROUBLE, miss["id"])
    if hint:
        payload = {"exercise_revision": 1, "result_id": miss["id"]}
        for _ in range(2):
            state = client.post(path(review) + "/hint", json=payload).raise_for_status().json()
        assert len(state["hints"]) == 1 and state["hints"][0]["text"] not in failed["recommendation"]
    app2 = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(app2) as reopened:
            reopened.cookies.update(client.cookies)
            reopened.headers.update(client.headers)
            resumed = reopened.get(path(review)).raise_for_status().json()
            assert resumed["draft"] == draft and bool(resumed["case"]["hints"]) == hint
            assert reopened.get("/v1/exercise-results/" + miss["id"]).json() == miss
            assert reopened.get("/v1/exercise-results/" + original["id"]).json() == original
            assert read(reopened, review) == failed
            _, repaired = check_case(reopened, review, {"component": "http"})
            expected = "hinted_repair" if hint else "unassisted_repair"
            assert repaired["case"]["outcome"] == read(reopened, review)["outcome"] == expected
            assert read(reopened, review)["first_result_id"] == miss["id"]
            session = saved(reopened, scope=coach.TROUBLE)
            assert session["last_review"]["result_id"] == repaired["id"] and session["last_review"]["outcome"] == expected
            assert session["evidence"][0]["kind"] == "delayed_review"
            assert session["evidence"][0]["result_id"] == repaired["id"]
    finally:
        app2.state.engine.dispose()


@pytest.mark.parametrize("same_day", [False, True])
def test_early_retakes_and_other_exposure_do_not_get_fresh_credit(client, advance, same_day):
    first, _ = offer_case(client)
    if same_day:
        schedule(client, first, scheduled_date=str(date.fromtimestamp(main.now()))).raise_for_status()
    else:
        other, _ = offer_case(client)
        for review in (first, other):
            schedule(client, review).raise_for_status()
        advance(3)
        assert client.get(path(other)).raise_for_status().json()["results"] == []
    _, passed = check_case(client, first, {"component": "http"})
    assert passed["case"]["outcome"] == read(client, first)["outcome"] == "practice_pass"


def test_three_way_due_priority_scope_deferral_and_preserved_work(client, advance):
    config = make_offer(client)
    policy = offer_policy(client)[0]
    service, _ = offer_case(client)
    unopened = start(client, coach.DASHBOARD)
    active = post(client, unopened, "redirect", target="lesson").raise_for_status().json()["session"]
    day = date.fromtimestamp(main.now())
    for review in (config, policy, service):
        schedule(client, review, scheduled_date=str(day + timedelta(days=2 if review == policy else 3))).raise_for_status()
    advance(3)
    resumed = start(client, coach.DASHBOARD)
    assert (resumed["action"], resumed["target_id"]) == (active["action"], active["target_id"])
    assert resumed["due_review"]["id"] == policy["id"]
    switched = post(client, resumed, "switch_review", review_id=policy["id"]).raise_for_status().json()["session"]
    assert switched["target_id"] == policy["id"]
    post(client, switched, "end").raise_for_status()
    new = start(client, coach.DASHBOARD)
    assert new["target_id"] == policy["id"]
    deferred = post(client, new, "defer_review", review_id=policy["id"]).raise_for_status().json()["session"]
    second = min([service, config], key=lambda review: review["id"])
    assert deferred["due_review"]["id"] == second["id"]
    scoped = start(client, coach.TROUBLE)
    assert scoped["target_id"] == service["id"] and scoped["due_review"]["objective_id"] == coach.TROUBLE


@pytest.mark.parametrize("change", [
    lambda f: f["endpoint_slice"]["endpoints"].pop(),
    lambda f: f["endpoint_slice"]["endpoints"][0].update(addresses=["10.0.0.1"]),
    lambda f: f["endpoint_slice"]["endpoints"][0]["conditions"].update(ready=False),
    lambda f: f["endpoint_slice"]["ports"][0].update(port=443),
    lambda f: f["service"]["spec"].update(selector={"component": "http"}),
])
def test_snapshot_rejects_inconsistent_worker_routing_evidence(change):
    fixture = deepcopy(TASK["fixture"])
    change(fixture)
    with pytest.raises(ValueError):
        service_case.validate_fixture(fixture, 1, worker_routing=True)


def test_general_practice_and_older_catalog_preserve_history_without_scheduling(client, app, monkeypatch):
    draft, _ = saved_check(client, document({"app": "inventory"}), "selector")
    draft, original = saved_check(client, document({"tier": "api"}), "selector", draft["revision"])
    assert client.get(URL).json()["reviews"] == []
    config = make_offer(client)
    scheduled = schedule(client, config).raise_for_status().json()
    catalog = load_exercises(get_pack(), CURRICULUM)
    del catalog[service_case.FOLLOWUP_ID]
    monkeypatch.setattr(main, "load_exercises", lambda *_: catalog)
    older = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(older) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            draft, failed = saved_check(viewer, document({"component": "wrong"}), "selector", draft["revision"])
            session = start(viewer, coach.TROUBLE)
            assert session["evidence"][0]["result_id"] == failed["id"]
            _, fixed = saved_check(viewer, document({"tier": "api"}), "selector", draft["revision"])
            assert fixed["case"]["outcome"] == "unassisted_repair"
            assert viewer.get(URL).json()["reviews"] == [scheduled]
            assert viewer.get("/v1/exercise-results/" + original["id"]).json() == original
    finally:
        older.state.engine.dispose()


def test_diagnosis_hint_traces_existing_ready_endpoints(client, advance):
    review, _ = offer_case(client)
    schedule(client, review).raise_for_status()
    advance(3)
    _, missed = check_case(client, review, {"component": "http"}, diagnosis="readiness")
    assert missed["score"] == 3 and "routing diagnosis" in read(client, review)["recommendation"]
    hint = client.post(path(review) + "/hint", json={"exercise_revision": 1, "result_id": missed["id"]}).raise_for_status().json()
    assert "target references" in hint["hints"][0]["text"] and "empty" not in hint["hints"][0]["text"]
    _, repaired = check_case(client, review, {"component": "http"}, diagnosis="selector")
    assert "worker among the ready endpoints" in repaired["feedback"][0]["message"]
