"""Delayed NetworkPolicy checks reuse the owner's dated review and immutable original result."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from cloudforge import coach, followups, main, network_policy
from cloudforge.catalog import CURRICULUM, get_pack
from cloudforge.exercise_registry import NETWORK_FOLLOWUP_ID, load_exercises
from cloudforge.models import CoachSession
from conftest import ORIGIN
from test_coach import check, post
from test_coach_scopes import policy, saved, start
from test_exercises import canonical
from test_followups import URL, advance, make_offer, read, schedule


def end(client, scope):
    post(client, saved(client, scope=scope), "end").raise_for_status()


def offer_policy(client, hinted=False):
    failed = policy(client, False)
    session = start(client, coach.NETWORKING)
    if session["action"] != "repair":
        session = post(client, session, "switch_activity").raise_for_status().json()["session"]
    assert session["target_id"] == coach.NETWORK
    if hinted:
        post(client, session, "hint").raise_for_status()
    passed = policy(client, True)
    review = client.get(URL + "/" + passed["id"]).raise_for_status().json()
    assert review["objective_id"] == coach.NETWORKING and review["status"] == "offered"
    assert "ingress source selector" in review["reason"] and "5/5" in review["reason"]
    assert ("with a coach hint" if hinted else "without requesting a coach hint") in review["reason"]
    assert review["suggested_date"] == str(date.fromtimestamp(main.now()) + timedelta(days=3))
    return review, failed, passed


def metrics_policy(port=9090):
    doc = canonical()
    doc["spec"]["podSelector"] = {"matchExpressions": [{"key": "component", "operator": "In", "values": ["metrics"]}]}
    doc["spec"]["ingress"] = [{"from": [{"podSelector": {"matchLabels": {"caller": "collector"}}}],
                              "ports": [{"port": port}]}]
    return doc


def check_review(client, review, doc):
    url = "/v1/exercises/" + review["exercise_id"]
    workspace = client.get(url).raise_for_status().json()
    previous = workspace["draft"]
    draft = client.put(url + "/draft", json={"revision": previous["revision"] if previous else 0,
                       "exercise_revision": 1, "manifest": json.dumps(doc)}).raise_for_status().json()
    result = client.post(url + "/check", json={"draft_revision": draft["revision"],
                                               "exercise_revision": 1}).raise_for_status().json()
    return result, draft


def test_network_task_is_private_and_requires_its_own_selectors_and_numeric_port(client):
    task = load_exercises(get_pack(), CURRICULUM)[NETWORK_FOLLOWUP_ID]
    for doc, expected_failures in [(metrics_policy(), set()), (canonical(), {"target", "sources", "ports"}),
                                   (metrics_policy(8080), {"ports"})]:
        rows, diagnostic = network_policy.check_manifest(json.dumps(doc), task["requirements"], network_policy.FOLLOWUP)
        assert diagnostic is None and {r["id"] for r in rows if not r["passed"]} == expected_failures
    rows, diagnostic = network_policy.check_manifest("bad: [", task["requirements"], network_policy.FOLLOWUP)
    assert diagnostic and all(not row["passed"] for row in rows)
    assert client.get("/v1/exercises/" + NETWORK_FOLLOWUP_ID).status_code == 404
    links = client.get("/v1/lessons/" + coach.NET_LESSON).json()["exercises"]
    assert [row["id"] for row in links] == [coach.NETWORK]


@pytest.mark.parametrize("network_first", [True, False])
def test_mixed_tie_and_cross_template_freshness(client, advance, network_first):
    config = make_offer(client)
    net, failed, repaired = offer_policy(client, hinted=True)
    for review in (config, net):
        with ThreadPoolExecutor(max_workers=2) as workers:
            accepted = list(workers.map(lambda _: schedule(client, review).raise_for_status().json(), range(2)))
        assert accepted[0] == accepted[1]
    assert len(client.get(URL).json()["reviews"]) == 2
    for scope in (coach.WORKLOADS, coach.NETWORKING):
        end(client, scope)
    advance(3)
    dashboard = start(client, coach.DASHBOARD)
    first = min((config, net), key=lambda row: row["id"])
    assert (dashboard["target_id"], dashboard["objective_id"]) == (first["id"], first["objective_id"])
    assert start(client, coach.NETWORKING)["target_id"] == net["id"]
    assert start(client, coach.WORKLOADS)["target_id"] == config["id"]
    independent_before = client.get("/v1/course").json()["unassisted_practicals"]
    for review in ((net, config) if network_first else (config, net)):
        if review == net:
            passed, _ = check_review(client, net, metrics_policy())
        else:
            passed = check(client, config["exercise_id"])
        assert passed["label"] == "manifest checked"
        assert read(client, review)["outcome"] == "first_unassisted"
        assert client.get("/v1/exercise-results/" + passed["id"]).json() == passed
    assert client.get("/v1/course").json()["unassisted_practicals"] == independent_before + 2
    assert client.get("/v1/exercise-results/" + failed["id"]).json() == failed
    assert client.get("/v1/exercise-results/" + repaired["id"]).json() == repaired


def test_network_review_miss_resume_repair_and_repeated_task_exposure(client, advance, app):
    net, _, _ = offer_policy(client)
    other, _, _ = offer_policy(client)
    for row in (net, other):
        schedule(client, row).raise_for_status()
    advance(3)
    missed, draft = check_review(client, net, metrics_policy(8080))
    assert missed["score"] == 4
    failed = read(client, net)
    assert failed["status"] == "needs_repair" and "ingress port" in failed["recommendation"]
    moved = schedule(client, failed, "reschedule", scheduled_date=str(date.fromtimestamp(main.now()) + timedelta(days=1))).raise_for_status().json()
    assert moved["first_result_id"] == missed["id"]
    assert check_review(client, other, metrics_policy())[0]["score"] == 5
    assert read(client, other)["outcome"] == "practice_pass"
    advance(4)
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert viewer.get("/v1/exercises/" + net["exercise_id"]).json()["draft"] == draft
            assert read(viewer, net)["recommendation"] == failed["recommendation"]
            passed, _ = check_review(viewer, net, metrics_policy())
            complete = read(viewer, net)
            assert (complete["outcome"], complete["first_result_id"], complete["last_result_id"]) == (
                "after_repair", missed["id"], passed["id"])
            assert viewer.get("/v1/exercise-results/" + missed["id"]).json() == missed
    finally:
        restarted.state.engine.dispose()


def test_no_offer_for_general_history_or_missing_review_template(client, app, monkeypatch):
    policy(client, False)
    policy(client, True)
    start(client, coach.NETWORKING)
    assert client.get(URL).json()["reviews"] == []
    load = main.load_exercises
    monkeypatch.setattr(main, "load_exercises", lambda *args: {k: v for k, v in load(*args).items() if k != NETWORK_FOLLOWUP_ID})
    older = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(older) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            policy(viewer, False)
            current = start(viewer, coach.NETWORKING)
            if current["action"] != "repair":
                post(viewer, current, "switch_activity").raise_for_status()
            policy(viewer, True)
            assert client.get(URL).json()["reviews"] == []
    finally:
        older.state.engine.dispose()


def test_due_network_review_keeps_draft_and_objective_on_switch_redirect_and_deferral(client, advance):
    net, _, _ = offer_policy(client)
    scheduled = schedule(client, net).raise_for_status().json()
    session = start(client, coach.DASHBOARD)
    manual = post(client, session, "redirect", target="original").raise_for_status().json()["session"]
    assert manual["target_id"] == coach.SECRET
    advance(4)
    resumed = start(client, coach.DASHBOARD)
    assert resumed["target_id"] == coach.SECRET and resumed["due_review"]["id"] == net["id"]
    selected = post(client, resumed, "switch_review", review_id=net["id"]).raise_for_status().json()["session"]
    assert selected["objective_id"] == coach.NETWORKING
    deferred = post(client, selected, "defer_review", review_id=net["id"]).raise_for_status().json()["session"]
    assert deferred["target_id"] == coach.SECRET and "due_review" not in deferred
    end(client, coach.DASHBOARD)
    selected = start(client, coach.DASHBOARD)
    redirected = post(client, selected, "redirect", target="original").raise_for_status().json()["session"]
    assert (redirected["objective_id"], redirected["target_id"]) == (coach.NETWORKING, coach.NETWORK)
    assert read(client, net)["scheduled_date"] == scheduled["scheduled_date"]


def test_ended_legacy_review_snapshot_loads_without_having_to_refresh(client, app):
    row = start(client, coach.WORKLOADS)
    end(client, coach.WORKLOADS)
    with Session(app.state.engine) as db:
        session = db.get(CoachSession, row["id"])
        session.state = {**session.state, "last_review": {"id": "old-review", "result_id": "old-result", "outcome": "after_repair"}}
        db.commit()
    assert saved(client, session_id=row["id"])["last_review"]["objective_id"] == coach.WORKLOADS
