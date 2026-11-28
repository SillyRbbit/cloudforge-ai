"""Synthetic evidence for workloads-04, written only to disposable accounts."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from cloudforge import live_lab, live_pod_incidents as incidents, live_rollout, main, practical_coach
from cloudforge.database import write_session
from cloudforge.models import AuthSession, LiveLabRun, User
from conftest import ORIGIN
from test_live_lab import URL, answer, current, local, prepare
from test_live_rollout import rollout_fields, rollout_success, synthetic_uid


def incident_fields(run_id, stage):
    if stage in ("preflight", "deploy", "cleanup"):
        return rollout_fields(run_id, stage)
    assert stage in ("baseline", "unready", "rejoin", "restart", "replace")
    target = "api-replacement" if stage == "replace" else "api-original"
    peer = "api-other"
    return {
        "deployment_uid": synthetic_uid(run_id, live_rollout.DEPLOYMENT), "replicaset_uid": synthetic_uid(run_id, "rs"),
        "pod_uid": synthetic_uid(run_id, target), "pod_name": target, "pod_ready": stage != "unready",
        "restart_count": {"replace": 0, "restart": 3}.get(stage, 2),
        "peer_uid": synthetic_uid(run_id, peer), "peer_name": peer, "peer_ready": True, "peer_restart_count": 1,
        "ready_targets": [peer] if stage == "unready" else [target, peer], "client_response": "summary",
    }


def incident_success(engine, run_id, stage):
    fields = incident_fields(run_id, stage)
    if stage == "preflight":
        prepare(engine, run_id, fields["namespace_uid"])
    with live_lab.operator_stage(engine, run_id, stage) as op:
        assert op.run.get("lab_type") == incidents.TYPE
        if op.already_done:
            return
        if stage == "deploy":
            for key in live_rollout.RESOURCE_KEYS:
                op.prepare_create(key)
                op.bind_resource(key, synthetic_uid(run_id, key))
        if stage == "cleanup":
            op.begin_cleanup()
        op.finish(fields)


def start(browser):
    return browser.post(URL, json={"lab_type": incidents.TYPE}).raise_for_status().json()


def prediction(browser, run_id, choice, revision=None):
    if revision is None:
        revision = current(browser, run_id)["revision"]
    return browser.post(f"{URL}/{run_id}/prediction", json={"choice": choice, "revision": revision})


def reject_fields(engine, run, stage, *changes):
    for change in changes:
        with pytest.raises(live_lab.LiveLabError):
            with live_lab.operator_stage(engine, run, stage) as op:
                op.finish({**incident_fields(run, stage), **change})


def test_predictions_are_owner_scoped_concurrent_and_cannot_write_observations(client, app):
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda _: start(client), range(2))
    assert a == b
    run = a["id"]
    assert a["events"] == [] and a["next_stage"] == "preflight" and "evidence_origin" not in a
    with write_session(app.state.engine) as db:
        row = db.get(LiveLabRun, run)
        assert practical_coach.unfinished_work(db, row.owner_id) == [{"kind": "pod-lab", "id": run, "scope": None}]
        # The bounded terminal uses SQLite only. Seed the prediction boundary for both supported web databases.
        row.next_stage = "expect_ready"
        db.add(User(id="pod-foreign", owner_slot=2, display_name="Other", email="pod@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("pod-foreign-token"), csrf_token="other", user_id="pod-foreign",
                           expires_at=main.now() + 300))
    with TestClient(app) as other:
        other.cookies.set(main.COOKIE, "pod-foreign-token")
        other.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "other"})
        assert other.get(URL, params={"lab_type": incidents.TYPE}).json() == {"runs": []}
        assert other.get(f"{URL}/{run}").status_code == 404
        assert other.post(f"{URL}/{run}/hint", json={}).status_code == 404
        assert prediction(other, run, "endpoint_removed", 0).status_code == 404
        assert start(other)["id"] != run
    assert client.post(f"{URL}/{run}/prediction", json={"choice": "pod_replaced", "revision": 0,
                                                        "pod_uid": synthetic_uid(run, "fake")}).status_code == 422
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda _: prediction(client, run, "pod_replaced", 0).raise_for_status().json(), range(2)))
    assert answers[0] == answers[1]
    assert answers[0]["next_stage"] == "unready" and answers[0]["revision"] == 1
    assert answers[0]["events"][0]["fields"] == {"prediction": "pod_replaced"}
    assert prediction(client, run, "endpoint_removed", 0).status_code == 409
    assert current(client, run)["status"] == "active"


def test_three_incidents_keep_wrong_predictions_hint_evidence_and_retry_distinct_across_restart(local):
    engine, browser, service_id = local
    run = start(browser)["id"]
    wrong = "pod_replaced"
    hint = f"{URL}/{run}/hint"
    assert prediction(browser, run, wrong, 0).status_code == 409
    assert prediction(browser, service_id, wrong).status_code == 422
    assert browser.post(hint, json={}).status_code == 409
    for stage in ("preflight", "deploy", "baseline"):
        incident_success(engine, run, stage)
    for stage in ("expect_ready", "unready", "restart", "replace"):
        with pytest.raises(live_lab.LiveLabError):
            with live_lab.operator_stage(engine, run, stage):
                pytest.fail("operator entered a learner or out-of-order stage")
    hinted = browser.post(hint, json={}).raise_for_status().json()
    assert browser.post(hint, json={}).json() == hinted
    assert hinted["events"][-1]["fields"] == {"hint_for": "expect_ready"}
    rev = hinted["revision"]
    predicted = prediction(browser, run, wrong, rev).raise_for_status().json()
    assert predicted["next_stage"] == "unready" and predicted["events"][-1]["status"] == "answered"
    assert predicted["events"][-1]["fields"] == {"prediction": wrong}
    baseline = incident_fields(run, "baseline")
    reject_fields(engine, run, "unready", {"pod_uid": synthetic_uid(run, "other")}, {"restart_count": 3},
                  {"ready_targets": baseline["ready_targets"]}, {"pod_ready": True}, {"client_response": "unreachable"})
    incident_success(engine, run, "unready")
    reject_fields(engine, run, "rejoin", {"peer_uid": synthetic_uid(run, "changed")}, {"pod_ready": False},
                  {"restart_count": 0}, {"ready_targets": [baseline["peer_name"]]})
    incident_success(engine, run, "rejoin")
    assert prediction(browser, run, wrong, rev).json()["next_stage"] == "expect_live"
    prediction(browser, run, "container_restarted").raise_for_status()
    reject_fields(engine, run, "restart", {"restart_count": 2}, {"restart_count": 4}, {"peer_restart_count": 2},
                  {"deployment_uid": synthetic_uid(run, "other")}, {"pod_uid": synthetic_uid(run, "replacement")})
    with live_lab.operator_stage(engine, run, "restart") as op:
        op.fail("observation", {"restart_count": 2, "pod_ready": False})
    blocked = current(browser, run)
    assert blocked["status"] == "active" and blocked["next_stage"] == "restart"
    assert blocked["events"][-1]["status"] == "blocked"
    fresh = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    with TestClient(fresh) as restarted:
        restarted.cookies.update(browser.cookies)
        restarted.headers.update(browser.headers)
        assert current(restarted, run) == blocked
        incident_success(fresh.state.engine, run, "restart")
        prediction(restarted, run, "pod_replaced").raise_for_status()
        reject_fields(engine, run, "replace", {"replicaset_uid": synthetic_uid(run, "another-rs")},
                      {"pod_uid": baseline["pod_uid"]}, {"pod_name": baseline["pod_name"]},
                      {"restart_count": 1}, {"peer_name": "another"}, {"peer_ready": False})
        # Kubernetes identities are UIDs. A newly created Pod can reuse the removed Pod's name.
        replacement = {**incident_fields(run, "replace"), "pod_name": baseline["pod_name"],
                       "ready_targets": baseline["ready_targets"]}
        with live_lab.operator_stage(fresh.state.engine, run, "replace") as op:
            op.finish(replacement)
        assert current(restarted, run)["status"] == "active"
        reject_fields(engine, run, "cleanup", {"owned_objects_remaining": 1})
        incident_success(fresh.state.engine, run, "cleanup")
    fresh.state.engine.dispose()
    result = current(browser, run)
    assert result["status"] == "rehearsed" and result["evidence_origin"] == "synthetic"
    assert result["events"][:len(blocked["events"])] == blocked["events"]
    assert [e["stage"] for e in result["events"] if e["status"] == "answered"] == list(incidents.PREDICTIONS)
    assert [e["stage"] for e in result["events"] if e["status"] == "verified"] == [
        stage for stage in incidents.STAGES if stage not in incidents.PREDICTIONS]
    for stage in ("deploy", "baseline", "unready", "rejoin", "restart", "replace", "cleanup"):
        with live_lab.operator_stage(engine, run, stage) as op:
            assert op.already_done
    assert current(browser, run) == result


def test_early_cleanup_and_rehearsal_preserve_finished_rollout_grades_and_coach(local, monkeypatch):
    from test_coach_scopes import start as start_coach, saved
    from test_followups import read, schedule
    from test_network_followups import offer_policy
    from test_live_rollout import start as start_rollout

    engine, browser, _ = local
    clock = main.now()
    monkeypatch.setattr(main, "now", lambda: clock - 3 * 86400)
    review, failed, repaired = offer_policy(browser, hinted=True)
    schedule(browser, review).raise_for_status()
    monkeypatch.setattr(main, "now", lambda: clock)
    held = start_coach(browser, "dashboard")
    due = read(browser, review)
    rollout = start_rollout(browser)["id"]
    for stage in ("preflight", "deploy", "baseline", "fault"):
        rollout_success(engine, rollout, stage)
    answer(browser, rollout, "rollback_previous").raise_for_status()
    for stage in ("repair", "recovery", "cleanup"):
        rollout_success(engine, rollout, stage)
    completed_rollout = current(browser, rollout)
    run = start(browser)["id"]
    for stage in ("preflight", "deploy", "baseline", "cleanup"):
        incident_success(engine, run, stage)
    assert current(browser, run)["status"] == "abandoned"
    assert current(browser, rollout) == completed_rollout
    assert saved(browser, scope="dashboard") == held and read(browser, review) == due
    for grade in (failed, repaired):
        assert browser.get("/v1/exercise-results/" + grade["id"]).json() == grade
