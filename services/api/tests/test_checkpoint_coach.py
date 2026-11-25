"""Route the coach by the assigned case's frozen, owner-scoped findings."""
import pytest
from fastapi.testclient import TestClient

from cloudforge import coach, main
from conftest import ORIGIN
from test_coach import post
from test_coach_scopes import policy, saved, start as start_coach
from test_followups import advance, make_offer, schedule
from test_outage import path, save, see, solution, start, submit


def evidence(session):
    result, *others = session["evidence"]
    assert result["kind"] == "checkpoint"
    return result


@pytest.mark.parametrize(("resource", "scope", "support"), [
    ("service", coach.TROUBLE, "endpointslice"), ("policy", coach.NETWORKING, "policy"),
])
def test_misses_prioritize_diagnosis_observation_then_repair_and_restore(client, app, resource, scope, support):
    run = start(client)
    if resource == "policy":
        submit(client, solution(client, run))
        run = start(client, run["id"])

    missed_diagnosis = submit(client, run)
    row = start_coach(client, scope)
    assert row["action"] == "checkpoint" and row["target_id"] == run["id"]
    assert evidence(row) == {"kind": "checkpoint", "objective_id": scope, "run_id": run["id"],
                             "result_id": missed_diagnosis["id"], "exercise_id": None, "review_id": None,
                             "score": 0, "total": 3, "outcome": "failed", "finding": "diagnosis",
                             "snapshot_id": "endpointslice"}
    assert "endpoint targets" in row["reason"] and "API Pods" in row["reason"]
    reopened = client.get(path(run)).json()
    assert reopened["draft"] == run["draft"] and reopened["inspected"] == reopened["hints"] == []

    edited = save(client, run, diagnosis=resource, resource=resource, manifest=run["starters"][resource])
    missed_evidence = submit(client, edited)
    current = saved(client, session_id=row["id"])
    assert (evidence(current)["result_id"], evidence(current)["finding"], evidence(current)["snapshot_id"]) == (
        missed_evidence["id"], "evidence", support)
    submitted = save(client, see(client, edited, support), observation="endpoints" if resource == "service" else "ingress")
    missed_repair = submit(client, submitted)
    current = saved(client, session_id=row["id"])
    assert evidence(current)["finding"] == "repair" and "snapshot_id" not in evidence(current)
    assert evidence(current)["result_id"] == missed_repair["id"]
    assert "reopen this draft" in current["reason"] and "2/3" in current["reason"]

    unfinished = save(client, submitted, manifest=submitted["draft"]["manifest"] + "\n# Saved after checking")
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert start_coach(viewer, scope) == current
            assert viewer.get(path(run)).json() == unfinished
            assert viewer.get(path(run) + "/results/" + missed_repair["id"]).json() == missed_repair
            assert submit(viewer, run) == missed_diagnosis
            assert saved(viewer, session_id=row["id"]) == current
            solved = submit(viewer, solution(viewer, unfinished))
            updated = saved(viewer, session_id=row["id"])
            assert updated["action"] != "checkpoint" and evidence(updated)["result_id"] == solved["id"]
            assert evidence(updated)["outcome"] == "unassisted_repair"
    finally:
        restarted.state.engine.dispose()


def test_due_over_checkpoint_and_only_explicit_switch_of_unfinished_work(client, advance):
    offer = make_offer(client)
    scheduled = schedule(client, offer).raise_for_status().json()
    held = start_coach(client, coach.TROUBLE)
    advance(3)
    run = start(client)
    miss = submit(client, run)
    dashboard = start_coach(client, coach.DASHBOARD)
    assert (dashboard["action"], dashboard["target_id"]) == ("followup", scheduled["id"])
    assert dashboard["evidence"][0]["kind"] != "checkpoint"
    deferred = post(client, dashboard, "defer_review", review_id=offer["id"]).raise_for_status().json()["session"]
    assert deferred["action"] == "checkpoint" and evidence(deferred)["result_id"] == miss["id"]
    active = saved(client, session_id=held["id"])
    assert (active["action"], active["target_id"]) == (held["action"], held["target_id"])
    assert evidence(active["activity_candidate"])["result_id"] == miss["id"]
    assert post(client, active, "switch_activity").raise_for_status().json()["session"]["target_id"] == run["id"]
    assert not start_coach(client, coach.NETWORKING)["evidence"]


def test_distinct_passes_newer_miss_and_scoped_results(client):
    service = start(client)
    fresh = submit(client, solution(client, service))
    scoped = start_coach(client, coach.TROUBLE)
    assert evidence(scoped)["outcome"] == "first_unassisted" and evidence(scoped)["result_id"] == fresh["id"]
    assert "without a hint" in scoped["reason"]
    post(client, scoped, "end").raise_for_status()

    network = start(client, service["id"])
    miss = submit(client, network)
    dashboard = start_coach(client, coach.DASHBOARD)
    assert evidence(dashboard)["result_id"] == miss["id"] and dashboard["objective_id"] == coach.NETWORKING
    assert evidence(start_coach(client, coach.TROUBLE))["result_id"] == fresh["id"]
    hinted = client.post(path(network) + "/hint", json={"result_id": miss["id"]}).raise_for_status().json()
    assisted = submit(client, solution(client, hinted))
    after = saved(client, session_id=dashboard["id"])
    assert evidence(after)["result_id"] == assisted["id"] and evidence(after)["outcome"] == "hinted_repair"
    assert "requested hint" in after["reason"]

    repeat = start(client, network["id"])
    repeated = submit(client, solution(client, repeat))
    post(client, saved(client, session_id=dashboard["id"]), "end").raise_for_status()
    new = start_coach(client, coach.DASHBOARD)
    assert evidence(new)["outcome"] == "practice_pass" and evidence(new)["result_id"] == repeated["id"]
    assert "repeat practice" in new["reason"]
    assert client.get(path(service) + "/results/" + fresh["id"]).json() == fresh


def test_unresolved_regular_manifest_wins_over_passing_checkpoint(client):
    run = start(client)
    submit(client, solution(client, run))
    miss = policy(client, False)
    row = start_coach(client, coach.DASHBOARD)
    assert row["action"] == "repair" and row["evidence"][0]["result_id"] == miss["id"]


def test_same_activity_with_new_checkpoint_evidence_requires_switch(client):
    held = start_coach(client, coach.TROUBLE)
    run = start(client)
    fresh = submit(client, solution(client, run))
    active = saved(client, session_id=held["id"])
    assert active["target_id"] == held["target_id"] and active["evidence"] == held["evidence"]
    candidate = active["activity_candidate"]
    assert candidate["target_id"] == held["target_id"] and evidence(candidate)["result_id"] == fresh["id"]
    switched = post(client, active, "switch_activity").raise_for_status().json()["session"]
    assert evidence(switched)["result_id"] == fresh["id"] and "activity_candidate" not in switched
