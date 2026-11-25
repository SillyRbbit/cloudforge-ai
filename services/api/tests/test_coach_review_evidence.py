"""Decision provenance across fresh, repeated, repaired, and superseding results."""
from fastapi.testclient import TestClient

from cloudforge import coach, main
from conftest import ORIGIN
from test_coach import check, post
from test_coach_scopes import policy, saved, start
from test_followups import advance, make_offer, read, schedule
from test_network_followups import check_review, end, metrics_policy, offer_policy


def test_fresh_and_same_time_repeat_keep_both_proofs_and_newer_miss_wins(client, advance, independent_service, app):
    net, _, _ = offer_policy(client)
    repeated, _, _ = offer_policy(client)
    schedule(client, net).raise_for_status()
    schedule(client, repeated).raise_for_status()
    advance(1)
    check(client, coach.SECRET)  # Ordinary recency would select the older networking check.
    advance(3)
    fresh, _ = check_review(client, net, metrics_policy())
    late, draft = check_review(client, repeated, metrics_policy())
    session = start(client, coach.DASHBOARD)
    assert session["objective_id"] == coach.WORKLOADS
    assert [(e["outcome"], e["result_id"], e["review_id"]) for e in session["evidence"]] == [
        ("practice_pass", late["id"], repeated["id"]), ("first_unassisted", fresh["id"], net["id"])]
    assert all(e["objective_id"] == coach.NETWORKING and e["score"] == e["total"] == 5 for e in session["evidence"])
    assert "repeat practice pass" in session["reason"] and "earlier fresh first pass" in session["reason"]
    rebuilt = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(rebuilt) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert start(viewer, coach.DASHBOARD) == saved(viewer, session_id=session["id"]) == session
            assert viewer.get("/v1/exercises/" + repeated["exercise_id"]).json()["draft"] == draft
            for proof, result in zip(session["evidence"], (late, fresh), strict=True):
                assert viewer.get("/v1/exercise-results/" + proof["result_id"]).json() == result
                assert read(viewer, {"id": proof["review_id"]})["scheduled_date"] == net["suggested_date"]
    finally:
        rebuilt.state.engine.dispose()

    missed = policy(client, False)
    pending = start(client, coach.DASHBOARD)
    assert pending["reason"] == session["reason"] and pending["evidence"] == session["evidence"]
    candidate = pending["activity_candidate"]
    assert candidate["action"] == "repair" and candidate["evidence"][0]["result_id"] == missed["id"]
    switched = post(client, pending, "switch_activity").raise_for_status().json()["session"]
    assert switched["reason"] == candidate["reason"] and switched["evidence"] == candidate["evidence"]
    assert switched["evidence"][0]["outcome"] == "failed"


def test_scoped_repaired_delayed_result_and_dashboard_tie_uses_original_check(client, advance, independent_service):
    net, _, original = offer_policy(client)
    end(client, coach.NETWORKING)
    schedule(client, net).raise_for_status()
    advance(1)
    check(client, coach.SECRET)
    advance(3)
    row = start(client, coach.DASHBOARD)
    assert row["evidence"][0]["result_id"] == original["id"]
    miss, _ = check_review(client, net, metrics_policy(8080))
    due = start(client, coach.DASHBOARD)
    assert due["evidence"] == due["due_review"]["evidence"]
    assert due["evidence"][0]["result_id"] == miss["id"] and due["evidence"][0]["outcome"] == "failed"
    assert "4/5" in due["reason"] and "ingress port" in due["reason"]
    passed, _ = check_review(client, net, metrics_policy())
    decision = start(client, coach.DASHBOARD)
    assert decision["id"] == row["id"] and decision["objective_id"] == coach.NETWORKING
    assert decision["action"] == "diagnostic" and "after a repair" in decision["reason"]
    assert [(e["kind"], e["result_id"]) for e in decision["evidence"]] == [
        ("delayed_review", passed["id"]), ("manifest", original["id"])]
    scoped = start(client, coach.NETWORKING)
    assert scoped["evidence"][0]["result_id"] == passed["id"] and "after a repair" in scoped["reason"]
    workload = start(client, coach.WORKLOADS)
    assert all(e["objective_id"] == coach.WORKLOADS for e in workload["evidence"])


def test_equal_independent_evidence_uses_stable_original_order(client, advance, independent_service):
    net, _, _ = offer_policy(client)
    config = make_offer(client)
    for review in (net, config):
        schedule(client, review).raise_for_status()
    advance(3)
    check_review(client, net, metrics_policy())
    checked = check(client, config["exercise_id"])
    result = start(client, coach.DASHBOARD)
    assert result["objective_id"] == coach.WORKLOADS and result["action"] == "diagnostic"
    assert [(e["result_id"], e["outcome"]) for e in result["evidence"]] == [
        (checked["id"], "first_unassisted"), (config["id"], "passed")]


def test_completing_explicit_switch_returns_to_saved_activity(client, advance):
    offer, _, _ = offer_policy(client)
    schedule(client, offer).raise_for_status()
    regular = start(client, coach.DASHBOARD)
    redirected = post(client, regular, "redirect", target="lesson").raise_for_status().json()["session"]
    advance(3)
    resumed = start(client, coach.DASHBOARD)
    selected = post(client, resumed, "switch_review", review_id=offer["id"]).raise_for_status().json()["session"]
    assert selected["target_id"] == offer["id"]
    check_review(client, offer, metrics_policy())
    restored = start(client, coach.DASHBOARD)
    for field in ("target_id", "action", "reason", "evidence", "id"):
        assert restored[field] == redirected[field]


def test_fresh_configuration_favors_networking_until_new_configuration_miss(client, advance, independent_service):
    config = make_offer(client)
    schedule(client, config).raise_for_status()
    advance(1)
    policy(client, True)
    advance(3)
    checked = check(client, config["exercise_id"])
    row = start(client, coach.DASHBOARD)
    assert row["objective_id"] == coach.NETWORKING and row["action"] == "diagnostic"
    assert [(e["outcome"], e["result_id"], e["objective_id"]) for e in row["evidence"]] == [
        ("first_unassisted", checked["id"], coach.WORKLOADS)]
    assert "6/6" in row["reason"] and "NetworkPolicy" in row["reason"]
    end(client, coach.DASHBOARD)
    missed = check(client, coach.SECRET, passing=False)
    repair = start(client, coach.DASHBOARD)
    assert repair["objective_id"] == coach.WORKLOADS and repair["action"] == "repair"
    assert repair["evidence"][0]["outcome"] == "failed" and repair["evidence"][0]["result_id"] == missed["id"]
