"""The two-objective coach uses durable account evidence and independent entry scopes."""
import json
from datetime import date
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from cloudforge import coach, main
from cloudforge.main import create_app
from cloudforge.models import CoachSession
from conftest import ORIGIN
from test_coach import check, post, quiz
from test_exercises import canonical
from test_followups import advance, make_offer, schedule


def start(client, scope):
    return client.post("/v1/coach/start", json={"scope": scope}).raise_for_status().json()["session"]


def saved(client, **params):
    return client.get("/v1/coach", params=params).raise_for_status().json()["session"]


def policy(client, passing, note=""):
    document = canonical()
    if not passing:
        document["spec"]["ingress"][0].pop("from")
    if note:
        document["metadata"]["annotations"] = {"note": note}
    path = "/v1/exercises/" + coach.NETWORK
    draft = client.get(path).raise_for_status().json()["draft"]
    row = client.put(path + "/draft", json={"exercise_revision": 1, "revision": draft["revision"] if draft else 0,
                                           "manifest": json.dumps(document)}).raise_for_status().json()
    return client.post(path + "/check", json={"exercise_revision": 1, "draft_revision": row["revision"]}).raise_for_status().json()


def test_cold_scopes_and_restart_keep_the_exact_activity(client, app):
    dashboard = start(client, coach.DASHBOARD)
    workload = start(client, coach.WORKLOADS)
    network = start(client, coach.NETWORKING)
    assert len({row["id"] for row in (dashboard, workload, network)}) == 3
    for row, target in [(dashboard, coach.LESSON), (workload, coach.LESSON), (network, coach.NET_LESSON)]:
        assert (row["action"], row["target_id"]) == ("diagnostic", target)
    manual = post(client, network, "redirect", target="original").raise_for_status().json()["session"]
    quiz(client, 1, coach.NET_LESSON)
    client.put("/v1/lessons/" + coach.NET_LESSON + "/completion", json={"completed": True}).raise_for_status()
    assert saved(client, scope=coach.NETWORKING) == manual
    rebuilt = create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(rebuilt) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            for scope, expected in [(coach.DASHBOARD, dashboard), (coach.NETWORKING, manual), (coach.WORKLOADS, workload)]:
                assert start(viewer, scope) == saved(viewer, session_id=expected["id"]) == expected
    finally:
        rebuilt.state.engine.dispose()
    assert client.get("/v1/coach", params={"session_id": str(uuid4())}).status_code == 404


def test_dashboard_offers_explicit_switch_and_records_cross_session_hints(client):
    initial = start(client, coach.DASHBOARD)
    quiz(client, 5, coach.NET_LESSON)
    fail = policy(client, False)
    active = start(client, coach.DASHBOARD)
    assert (active["id"], active["target_id"]) == (initial["id"], initial["target_id"])
    choice = active["activity_candidate"]
    assert (choice["objective_id"], choice["action"], choice["target_id"]) == (coach.NETWORKING, "repair", coach.NETWORK)
    assert all(text in choice["reason"] for text in ["5/5", "4/5", "ingress source selector"])
    switched = post(client, active, "switch_activity").raise_for_status().json()["session"]
    assert (switched["objective_id"], switched["action"], switched["target_id"], switched["reason"]) == tuple(choice[key] for key in ("objective_id", "action", "target_id", "reason"))
    assert post(client, active, "switch_activity").status_code == 409
    local = start(client, coach.NETWORKING)
    hinted = post(client, local, "hint").raise_for_status().json()["session"]
    assert "from" in hinted["hint"] and hinted["hints_shown"] == 1
    assert post(client, hinted, "hint").raise_for_status().json()["session"] == hinted
    post(client, hinted, "end").raise_for_status()
    passed = policy(client, True)
    assert saved(client, scope=coach.DASHBOARD)["network_outcome"] == {"result_id": passed["id"], "outcome": "assisted_repair"}
    assert start(client, coach.NETWORKING)["network_outcome"]["outcome"] == "assisted_repair"
    offers = client.get("/v1/coach/followups").json()["reviews"]
    assert [(row["id"], row["objective_id"]) for row in offers] == [(passed["id"], coach.NETWORKING)]
    assert client.get("/v1/exercise-results/" + fail["id"]).json() == fail


def test_map_preserves_unfinished_diagnostic_and_offers_local_repair(client):
    original = start(client, coach.NETWORKING)
    policy(client, False)
    offered = saved(client, session_id=original["id"])
    assert offered["action"] == "diagnostic" and offered["activity_candidate"]["action"] == "repair"
    selected = post(client, offered, "switch_activity").raise_for_status().json()["session"]
    assert (selected["scope"], selected["target_id"]) == (coach.NETWORKING, coach.NETWORK)
    policy(client, True)
    assert saved(client, session_id=original["id"])["network_outcome"]["outcome"] == "unassisted_repair"


def test_due_beats_unresolved_miss_but_network_map_stays_scoped(client, advance):
    offer = make_offer(client)
    scheduled = schedule(client, offer).raise_for_status().json()
    quiz(client, 5, coach.NET_LESSON)
    failed = policy(client, False)
    advance(4)
    dashboard = start(client, coach.DASHBOARD)
    assert (dashboard["objective_id"], dashboard["action"], dashboard["target_id"]) == (coach.WORKLOADS, "followup", offer["id"])
    network = start(client, coach.NETWORKING)
    assert (network["action"], network["target_id"]) == ("repair", coach.NETWORK)
    assert "due_review" not in network
    deferred = post(client, dashboard, "defer_review", review_id=offer["id"]).raise_for_status().json()["session"]
    assert (deferred["objective_id"], deferred["action"], deferred["target_id"]) == (coach.NETWORKING, "repair", coach.NETWORK)
    assert client.get("/v1/coach/followups/" + offer["id"]).json()["scheduled_date"] == scheduled["scheduled_date"]
    assert client.get("/v1/exercise-results/" + failed["id"]).json() == failed


def test_fresh_first_pass_and_repeated_pass_keep_distinct_results(client):
    quiz(client, 5, coach.NET_LESSON)
    row = start(client, coach.NETWORKING)
    assert (row["action"], row["target_id"]) == ("original", coach.NETWORK)
    first = policy(client, True)
    result = saved(client, scope=coach.NETWORKING)
    assert result["network_outcome"] == {"result_id": first["id"], "outcome": "first_unassisted"}
    post(client, result, "end").raise_for_status()
    repeated = policy(client, True, "second check")
    assert start(client, coach.NETWORKING)["network_outcome"] == {"result_id": repeated["id"], "outcome": "practice_pass"}
    assert client.get("/v1/exercise-results/" + first["id"]).json() == first


@pytest.mark.parametrize("first,same_day", [(coach.WORKLOADS, True), (coach.NETWORKING, False)])
def test_oldest_passing_objective_fallback_and_tie(client, independent_service, monkeypatch, first, same_day):
    now = main.now()
    monkeypatch.setattr(main, "now", lambda: now)
    if first == coach.NETWORKING:
        policy(client, True)
        if not same_day:
            now += 10
        check(client, coach.SECRET)
    else:
        policy(client, True)
        check(client, coach.SECRET)
    fallback = start(client, coach.DASHBOARD)
    assert (fallback["objective_id"], fallback["action"]) == (first, "diagnostic")
    assert str(date.fromtimestamp(now)) in fallback["reason"] and "passing" in fallback["reason"]


def test_new_dashboard_handles_transfer_miss_without_a_quiz(client):
    check(client, coach.TRANSFER, passing=False)
    row = start(client, coach.DASHBOARD)
    assert (row["target_id"], row["action"]) == (coach.TRANSFER, "repair")
    assert "referenced key" in row["reason"]
    check(client, coach.TRANSFER)
    assert saved(client, scope=coach.DASHBOARD)["transfer_outcome"] == "after_retry"
    assert client.get("/v1/coach/followups").json()["reviews"] == []


def test_first_compatible_entry_adopts_legacy_saved_id_once(client, app):
    old = start(client, coach.WORKLOADS)
    with Session(app.state.engine) as db:
        record = db.get(CoachSession, old["id"])
        record.state = {key: value for key, value in record.state.items() if key not in ("scope", "objective_id")}
        db.commit()
    net = start(client, coach.NETWORKING)
    dash = start(client, coach.DASHBOARD)
    workloads = start(client, coach.WORKLOADS)
    assert dash["id"] == old["id"] and dash["target_id"] == old["target_id"]
    assert len({dash["id"], net["id"], workloads["id"]}) == 3


def test_partial_diagnostic_counts_as_practice_and_reopens_exact_answers(client, independent_service, monkeypatch):
    def open_quiz(lesson):
        return client.post("/v1/attempts", json={"lesson_id": lesson}, headers={"Idempotency-Key": str(uuid4())}).raise_for_status().json()
    scoped = start(client, coach.WORKLOADS)
    partial = open_quiz(coach.LESSON)
    item = partial["questions"][0]
    path = "/v1/attempts/" + partial["id"] + "/responses/" + item["id"]
    partial = client.put(path, json={"revision": partial["revision"], "option_id": item["options"][0]["id"]}).raise_for_status().json()
    first = start(client, coach.DASHBOARD)
    assert (first["objective_id"], first["target_id"]) == (coach.NETWORKING, coach.NET_LESSON)
    assert start(client, coach.WORKLOADS) == scoped
    open_quiz(coach.NET_LESSON)
    post(client, saved(client, session_id=first["id"]), "end").raise_for_status()
    resumed = start(client, coach.DASHBOARD)
    assert (resumed["objective_id"], resumed["action"]) == (coach.WORKLOADS, "diagnostic")
    assert "1 of 5 answers saved" in resumed["reason"]
    reopened = open_quiz(resumed["target_id"])
    assert (reopened["id"], reopened["questions"], reopened["score"]) == (partial["id"], partial["questions"], None)

    # The existing server deadline still governs whether the saved diagnostic can be resumed.
    moved = main.now() + 601
    monkeypatch.setattr(main, "now", lambda: moved)
    post(client, saved(client, session_id=resumed["id"]), "end").raise_for_status()
    after_deadline = start(client, coach.DASHBOARD)
    assert "unfinished" not in after_deadline["reason"]
    assert client.get("/v1/attempts/" + partial["id"]).json()["status"] == "expired"
