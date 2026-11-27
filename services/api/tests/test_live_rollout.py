"""Disposable, synthetic rollout measurements through the real operator ledger; no cluster access."""
from concurrent.futures import ThreadPoolExecutor
from uuid import NAMESPACE_URL, uuid5

import pytest
from fastapi.testclient import TestClient

from cloudforge import live_lab, live_rollout, main, practical_coach
from cloudforge.database import write_session
from cloudforge.models import AuthSession, LiveLabRun, User
from conftest import ORIGIN
from test_live_lab import URL, answer, current, local, prepare, succeeded


def synthetic_uid(run_id, name):
    return str(uuid5(NAMESPACE_URL, f"https://rollout.test/{run_id}/{name}"))


def rollout_fields(run_id, stage):
    uid = lambda name: synthetic_uid(run_id, name)
    namespace_uid = uid("namespace")
    if stage == "preflight":
        return dict(succeeded("preflight"), namespace_uid=namespace_uid, evidence_origin="synthetic")
    if stage == "deploy":
        return {"namespace_uid": namespace_uid, "resource_count": 3}
    if stage == "cleanup":
        return {"namespace_uid": namespace_uid, "owned_objects_remaining": 0, "namespace_retained": True}
    deployment = {"deployment_uid": uid(live_rollout.DEPLOYMENT)}
    if stage in ("baseline", "recovery"):
        return {**deployment, "revision": 1 if stage == "baseline" else 3, "replicaset_uid": uid("rs-healthy"),
                "template_digest": "a" * 64, "ready_replicas": 2, "client_response": "summary"}
    if stage == "fault":
        return {**deployment, "revision": 2, "replicaset_uid": uid("rs-stalled"), "template_digest": "b" * 64,
                "original_replicaset_uid": uid("rs-healthy"), "original_revision": 1, "available_old_replicas": 2,
                "new_ready_replicas": 0, "unready_new_pods": 1, "progressing_reason": "ProgressDeadlineExceeded",
                "available_condition": "True", "progressing_condition": "False",
                "old_ready_pods": ["report-healthy-a", "report-healthy-b"], "new_unready_pods": ["report-stalled-a"],
                "client_response": "summary"}
    if stage == "repair":
        return {**deployment, "restored_from_revision": 1, "template_digest": "a" * 64}
    raise ValueError(stage)


def rollout_success(engine, run_id, stage):
    fields = rollout_fields(run_id, stage)
    if stage == "preflight":
        prepare(engine, run_id, fields["namespace_uid"])
    with live_lab.operator_stage(engine, run_id, stage) as op:
        assert op.run.get("lab_type") == live_rollout.TYPE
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
    return browser.post(URL, json={"lab_type": live_rollout.TYPE}).raise_for_status().json()


def test_rollout_start_and_resume_are_isolated_by_owner(app, client):
    with ThreadPoolExecutor(2) as pool:
        first, duplicate = pool.map(lambda _: start(client), range(2))
    assert first == duplicate
    assert first["events"] == [] and first["next_stage"] == "preflight"
    assert "evidence_origin" not in first
    run_id = first["id"]
    with write_session(app.state.engine) as db:
        owner = db.get(LiveLabRun, run_id).enrollment_id
        assert practical_coach.unfinished_work(db, owner) == [dict(kind="rollout-lab", id=run_id, scope=None)]
        db.add(User(id="other-rollout", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-rollout-token"), csrf_token="other", user_id="other-rollout",
                           expires_at=main.now() + 300))
    with TestClient(app) as other:
        other.cookies.set(main.COOKIE, "other-rollout-token")
        other.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "other"})
        assert other.get(URL, params={"lab_type": live_rollout.TYPE}).json() == {"runs": []}
        assert other.get(URL + "/" + run_id).status_code == 404
        assert other.post(URL + "/" + run_id + "/hint", json={}).status_code == 404
        assert other.post(URL + "/" + run_id + "/diagnosis", json={"choice": "rollback_previous", "revision": 0}).status_code == 404
        assert start(other)["id"] != run_id
    assert client.get(URL).json() == {"runs": []}
    assert current(client, run_id) == first


def reject_observation(engine, run_id, stage, **changes):
    with pytest.raises(live_lab.LiveLabError):
        with live_lab.operator_stage(engine, run_id, stage) as operator:
            operator.finish({**rollout_fields(run_id, stage), **changes})


def test_recovery_requires_three_observations_and_exact_original_template(local):
    engine, browser, service_id = local
    untouched_service = current(browser, service_id)
    run_id = start(browser)["id"]
    hint_url = URL + "/" + run_id + "/hint"
    assert browser.post(hint_url, json={}).status_code == 409
    assert answer(browser, run_id, "rollback_previous").status_code == 409
    assert answer(browser, service_id, "rollback_previous").status_code == 422
    assert answer(browser, run_id, "selector_mismatch").status_code == 422
    rollout_success(engine, run_id, "preflight")
    assert current(browser, run_id)["evidence_origin"] == "synthetic"
    with live_lab.operator_stage(engine, run_id, "deploy") as op:
        with pytest.raises(live_lab.LiveLabError):
            op.prepare_create("Pod/worker")
        op.fail("ownership")
    rollout_success(engine, run_id, "deploy")
    reject_observation(engine, run_id, "baseline", client_response="unreachable")
    reject_observation(engine, run_id, "baseline", ready_replicas=1)
    rollout_success(engine, run_id, "baseline")
    for change in ({"original_revision": 2}, {"template_digest": "a" * 64}, {"new_ready_replicas": 1},
                   {"available_condition": "False"}, {"progressing_condition": "Unknown"},
                   {"old_ready_pods": ["duplicate", "duplicate"]}, {"progressing_reason": "ReplicaSetUpdated"},
                   {"new_unready_pods": ["report-healthy-b"]}, {"available_old_replicas": 1}):
        reject_observation(engine, run_id, "fault", **change)
    rollout_success(engine, run_id, "fault")
    with pytest.raises(live_lab.LiveLabError, match="current lab stage"):
        rollout_success(engine, run_id, "repair")
    miss = answer(browser, run_id, "restart_pods").raise_for_status().json()
    assert miss["next_stage"] == "diagnose" and not miss["events"][-1]["fields"]["correct"]
    hint = browser.post(hint_url, json={}).raise_for_status().json()
    assert hint["events"][-1]["status"] == "assisted"
    assert browser.post(hint_url, json={}).raise_for_status().json() == hint
    assert answer(browser, run_id, "rollback_previous", miss["revision"]).status_code == 409
    choice = answer(browser, run_id, "rollback_previous").raise_for_status().json()
    assert choice["next_stage"] == "repair"
    assert answer(browser, run_id, "rollback_previous", hint["revision"]).json() == choice
    reject_observation(engine, run_id, "repair", restored_from_revision=2)
    reject_observation(engine, run_id, "repair", template_digest="b" * 64)
    rollout_success(engine, run_id, "repair")
    for change in ({"revision": 2}, {"deployment_uid": synthetic_uid(run_id, "foreign-deploy")},
                   {"replicaset_uid": synthetic_uid(run_id, "rs-stalled")}, {"template_digest": "b" * 64},
                   {"client_response": "unexpected"}):
        reject_observation(engine, run_id, "recovery", **change)
    with live_lab.operator_stage(engine, run_id, "recovery") as op:
        op.fail("observation", {"ready_replicas": 1, "client_response": "unreachable"})
    blocked = current(browser, run_id)
    assert blocked["next_stage"] == "recovery" and blocked["status"] == "active"
    assert blocked["events"][-1]["fields"] == {"ready_replicas": 1, "client_response": "unreachable"}
    restarted = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    with TestClient(restarted) as fresh:
        fresh.cookies.update(browser.cookies)
        fresh.headers.update(browser.headers)
        assert current(fresh, run_id) == blocked
        rollout_success(restarted.state.engine, run_id, "recovery")
        reject_observation(restarted.state.engine, run_id, "cleanup", owned_objects_remaining=1)
        rollout_success(restarted.state.engine, run_id, "cleanup")
        completed = current(fresh, run_id)
        assert completed["status"] == "rehearsed" and completed["next_stage"] is None
        assert completed["events"][:len(blocked["events"])] == blocked["events"]
        assert browser.post(hint_url, json={}).json() == completed
        assert current(fresh, service_id) == untouched_service
        with live_lab.operator_stage(restarted.state.engine, run_id, "recovery") as op:
            assert op.already_done
        assert current(browser, run_id) == completed
    restarted.state.engine.dispose()


def test_abandoned_rollout_retains_blocked_event_without_success(local):
    engine, browser, _ = local
    run_id = start(browser)["id"]
    rollout_success(engine, run_id, "preflight")
    with live_lab.operator_stage(engine, run_id, "deploy") as op:
        op.prepare_create(live_rollout.DEPLOYMENT)
        op.bind_resource(live_rollout.DEPLOYMENT, synthetic_uid(run_id, live_rollout.DEPLOYMENT))
        op.fail("ownership")
    rollout_success(engine, run_id, "cleanup")
    assert current(browser, run_id)["status"] == "abandoned"


def test_rollout_preserves_due_review_unfinished_session_and_existing_scores(local, monkeypatch):
    from cloudforge import coach
    from test_coach_scopes import saved, start as start_coach
    from test_followups import read, schedule
    from test_network_followups import offer_policy

    engine, browser, _ = local
    clock = main.now()
    monkeypatch.setattr(main, "now", lambda: clock - 3 * 86400)
    review, failed, repaired = offer_policy(browser, hinted=True)
    schedule(browser, review).raise_for_status()
    monkeypatch.setattr(main, "now", lambda: clock)
    held = start_coach(browser, "dashboard")
    due = read(browser, review)
    course = browser.get("/v1/course").raise_for_status().json()
    scoped = saved(browser, scope=coach.NETWORKING)
    run_id = start(browser)["id"]
    for stage in ("preflight", "deploy", "baseline", "fault"):
        rollout_success(engine, run_id, stage)
    answer(browser, run_id, "rollback_previous").raise_for_status()
    for stage in ("repair", "recovery", "cleanup"):
        rollout_success(engine, run_id, stage)
    assert saved(browser, scope="dashboard") == held and saved(browser, scope=coach.NETWORKING) == scoped
    assert read(browser, review) == due and browser.get("/v1/course").json() == course
    assert all(event["stage"] != "hint" for event in current(browser, run_id)["events"])
    for result in (failed, repaired):
        assert browser.get("/v1/exercise-results/" + result["id"]).json() == result
