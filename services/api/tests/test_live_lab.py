"""Exercise the state contract with synthetic observations, never a cluster."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from cloudforge import live_lab, main
from cloudforge.database import initialize, make_engine, write_session
from cloudforge.models import (AuthSession, LiveLabBacking, LiveLabEvent, LiveLabPreparation, LiveLabRun, LivePractical,
                               PolicyPracticeCheck, PolicyPracticeLink, ServicePracticeLink, StoragePracticeLink, User)
from conftest import ORIGIN

URL = "/v1/live-lab/runs"
TEST_RESOURCE_UIDS = {key: str(UUID(int=i)) for i, key in enumerate(sorted(live_lab.RESOURCE_KEYS), start=101)}
NAMESPACE_UID = str(UUID(int=11))


def succeeded(stage):
    if stage == "preflight":
        return {"context": "lab-test", "api_endpoint": "https://127.0.0.1:6443", "cluster_uid": str(UUID(int=10)),
                "namespace_uid": NAMESPACE_UID, "server_version": "v1.34.1", "nodes_ready": 1, "image_preloaded": True,
                "policy_enforcing": True, "dns_ready": True, "namespace_empty": True}
    if stage == "deploy":
        return {"namespace_uid": NAMESPACE_UID, "resource_count": 6, "api_ready": 2, "client_ready": True,
                "worker_ready": True}
    if stage in ("baseline", "recovery"):
        return {"ready_endpoints": 2, "ready_targets": ["report-api-sample-a", "report-api-sample-b"],
                "api_targets_only": True, "endpoint_port": 8080, "client_response": "summary",
                "worker_dns_ok": True, "worker_transport_denied": True}
    if stage == "fault":
        return {"selector": "app=report-old", "api_ready": 2, "ready_endpoints": 0, "client_blocked": True}
    if stage == "repair":
        return {"selector": "app=report-api"}
    if stage == "cleanup":
        return {"namespace_uid": NAMESPACE_UID, "owned_objects_remaining": 0, "namespace_retained": True}
    raise ValueError(stage)


def prepare(engine, run_id, namespace_uid=NAMESPACE_UID):
    check = succeeded("preflight")
    with live_lab.operator_preparation(engine, run_id) as op:
        if op.preparation is not None:
            token = op.reserve(check["context"], check["api_endpoint"], check["cluster_uid"], str(UUID(int=12)))
            op.bind(namespace_uid)
            return token


def operator_success(engine, run_id, stage):
    if stage == "preflight":
        prepare(engine, run_id)
    with live_lab.operator_stage(engine, run_id, stage) as op:
        if not op.already_done:
            if stage == "deploy":
                for key, uid in TEST_RESOURCE_UIDS.items():
                    op.prepare_create(key)
                    op.bind_resource(key, uid)
            if stage == "cleanup":
                op.begin_cleanup()
            op.finish(succeeded(stage))


@pytest.fixture
def local(tmp_path):
    application = main.create_app("sqlite:///" + str(tmp_path / "demo.sqlite3"), {ORIGIN})
    initialize(application.state.engine)
    with TestClient(application) as browser:
        browser.headers["Origin"] = ORIGIN
        token = browser.get("/v1/auth/session").json()["csrf_token"]
        browser.headers["X-CSRF-Token"] = token
        user = browser.post("/v1/auth/setup", json={"email": "lab@example.test", "password": "test-owner-password",
                                                    "display_name": "Lab Owner"}).raise_for_status().json()
        browser.headers["X-CSRF-Token"] = user["csrf_token"]
        row = browser.post(URL, json={}).raise_for_status().json()
        yield application.state.engine, browser, row["id"]
    application.state.engine.dispose()


def current(browser, run_id):
    return browser.get(URL + "/" + run_id).raise_for_status().json()


def answer(browser, run_id, choice, revision=None):
    payload = {"choice": choice, "revision": current(browser, run_id)["revision"] if revision is None else revision}
    return browser.post(URL + "/" + run_id + "/diagnosis", json=payload)


def test_all_stages_restart_and_cluster_credit_only_after_cleanup(local):
    engine, browser, run_id = local
    assert current(browser, run_id)["status"] == "active"
    assert browser.post(URL, json={}).json()["id"] == run_id
    assert answer(browser, run_id, "selector_mismatch").status_code == 409
    for stage in ("preflight", "deploy", "baseline", "fault"):
        operator_success(engine, run_id, stage)
    missed = answer(browser, run_id, "policy_exclusion").raise_for_status().json()
    assert missed["next_stage"] == "diagnose" and missed["events"][-1]["fields"] == {"choice": "policy_exclusion", "correct": False}
    answered = answer(browser, run_id, "selector_mismatch").raise_for_status().json()
    assert answered == answer(browser, run_id, "selector_mismatch", missed["revision"]).json()
    assert answered["events"][-1]["status"] == "answered" and answered["next_stage"] == "repair"
    operator_success(engine, run_id, "repair")
    operator_success(engine, run_id, "recovery")
    assert current(browser, run_id)["status"] == "active"
    with live_lab.operator_stage(engine, run_id, "cleanup") as op:
        assert op.namespace_uid == NAMESPACE_UID and op.resource_uids == TEST_RESOURCE_UIDS
        op.fail("ownership")
    assert current(browser, run_id)["next_stage"] == "cleanup"
    operator_success(engine, run_id, "cleanup")
    final = current(browser, run_id)
    assert final["status"] == "passed" and final["next_stage"] is None
    for stage in ("baseline", "cleanup", "preflight"):
        with live_lab.operator_stage(engine, run_id, stage) as op:
            assert op.already_done
    assert current(browser, run_id) == final
    reopened = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    with TestClient(reopened) as fresh:
        fresh.headers.update(browser.headers)
        fresh.cookies.update(browser.cookies)
        assert current(fresh, run_id) == final
        assert fresh.get(URL).json()["runs"] == [final]
        assert fresh.post(URL, json={}).status_code == 409
        retry = fresh.post(URL, json={"previous_run_id": run_id}).raise_for_status().json()
        assert retry["events"] == [] and retry["id"] != run_id and fresh.get(URL).json()["runs"] == [retry, final]
    reopened.state.engine.dispose()


def test_run_migration_account_isolation_and_no_evidence_http(app, client):
    old_course = client.get("/v1/course").json()
    with app.state.engine.begin() as conn:
        PolicyPracticeCheck.__table__.drop(conn)
        PolicyPracticeLink.__table__.drop(conn)
        StoragePracticeLink.__table__.drop(conn)
        ServicePracticeLink.__table__.drop(conn)
        LivePractical.__table__.drop(conn)
        LiveLabBacking.__table__.drop(conn)
        LiveLabPreparation.__table__.drop(conn)
        LiveLabEvent.__table__.drop(conn)
        LiveLabRun.__table__.drop(conn)
        conn.execute(text("UPDATE schema_version SET version=14 WHERE id=1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    assert client.get("/v1/course").json() == old_course
    with ThreadPoolExecutor(2) as pool:
        runs = list(pool.map(lambda _: client.post(URL, json={}).json(), range(2)))
    assert runs[0] == runs[1]
    run_id = runs[0]["id"]
    assert client.post(URL, json={"status": "passed"}).status_code == 422
    assert client.post(URL, json={}, headers={"X-CSRF-Token":"bad"}).status_code == 403
    assert client.post(URL + "/" + run_id + "/events", json={"stage": "preflight"}).status_code == 404
    assert client.post(URL + "/" + run_id + "/diagnosis", json={
        "choice": "selector_mismatch", "revision": 0, "fields": {"namespace_retained": True}}).status_code == 422
    with write_session(app.state.engine) as db:
        db.add(User(id="other-lab", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-live-lab"), csrf_token="other", user_id="other-lab",
                           expires_at=main.now() + 300))
    with TestClient(app) as other:
        assert other.get(URL).status_code == 401
        other.cookies.set(main.COOKIE, "other-live-lab")
        other.headers.update({"Origin": ORIGIN, "X-CSRF-Token":"other"})
        assert other.get(URL).json() == {"runs":[]}
        assert other.get(URL + "/" + run_id).status_code == 404
        assert other.post(URL + "/" + run_id + "/diagnosis", json={"choice": "selector_mismatch", "revision": 0}).status_code == 404


@pytest.mark.parametrize("key,value", [
    ("stdout", "private transcript"), ("context", "unbounded\nuser-data"),
    ("api_endpoint", "https://u:password@localhost:6443"), ("api_endpoint", "https://localhost/api?credential=x"),
    ("api_endpoint", "file:///tmp/config"), ("cluster_uid", "not-a-uid"), ("namespace_uid", "not-a-uid"),
    ("server_version","v1.23.1\ntoken"), ("nodes_ready", "2"), ("image_preloaded", 1),
])
def test_rejects_untrusted_observation_shapes(local, key, value):
    engine, browser, run_id = local
    fields = dict(succeeded("preflight"), **{key: value})
    with pytest.raises(live_lab.LiveLabError, match="fields"):
        with live_lab.operator_stage(engine, run_id, "preflight") as op:
            op.finish(fields)
    assert current(browser, run_id)["events"] == []


def test_failed_preflight_remains_unverified_and_operator_is_exclusive(local):
    engine, browser, run_id = local
    with live_lab.operator_stage(engine, run_id, "preflight") as op:
        with pytest.raises(live_lab.LiveLabError, match="Another local lab"):
            with live_lab.operator_stage(engine, run_id, "preflight"):
                pytest.fail("Second operator acquired the same lease")
        op.fail("prerequisites")
    with live_lab.operator_stage(engine, run_id, "preflight") as op:
        op.fail("prerequisites")
    last = current(browser, run_id)
    assert len(last["events"]) == 1 and last["next_stage"] == "preflight" and last["status"] == "active"
    assert last["events"][0]["status"] == "blocked" and last["events"][0]["fields"] == {}
    with pytest.raises(live_lab.LiveLabError, match="current lab stage"):
        operator_success(engine, run_id, "deploy")
    with pytest.raises(live_lab.LiveLabError, match="outcome"):
        with live_lab.operator_stage(engine, run_id, "preflight") as op:
            op.finish(dict(succeeded("preflight"), dns_ready=False))
    assert current(browser, run_id) == last


def test_deploy_partial_cleanup_ownership_abandons_without_passing(local):
    engine, browser, run_id = local
    operator_success(engine, run_id, "preflight")
    key, uid = next(iter(TEST_RESOURCE_UIDS.items()))
    with live_lab.operator_stage(engine, run_id, "deploy") as op:
        op.prepare_create(key)
        op.bind_resource(key, uid)
        op.fail("unavailable")
    with pytest.raises(live_lab.LiveLabError, match="recorded identity"):
        with live_lab.operator_stage(engine, run_id, "deploy") as op:
            op.bind_resource(key, str(UUID(int=501)))
    with live_lab.operator_stage(engine, run_id, "deploy") as op:
        assert op.resource_uids == {key: uid}
        op.bind_resource(key, uid)
        op.fail("observation", {"resource_count": 1})
    with live_lab.operator_stage(engine, run_id, "cleanup") as op:
        op.fail("identity")
    assert current(browser, run_id)["next_stage"] == "deploy"
    with pytest.raises(live_lab.LiveLabError, match="outcome"):
        with live_lab.operator_stage(engine, run_id, "cleanup") as op:
            op.begin_cleanup()
            op.finish(dict(succeeded("cleanup"), namespace_uid=str(UUID(int=222))))
    assert current(browser, run_id)["next_stage"] == "cleanup"
    with pytest.raises(live_lab.LiveLabError, match="current lab stage"):
        operator_success(engine, run_id, "deploy")
    operator_success(engine, run_id, "cleanup")
    abandoned = current(browser, run_id)
    assert abandoned["status"] == "abandoned" and abandoned["next_stage"] is None
    assert browser.post(URL, json={"previous_run_id": run_id}).json()["status"] == "active"


@pytest.mark.parametrize("stage", ["deploy", "baseline", "fault", "diagnose", "recovery", "cleanup"])
def test_operator_cannot_skip_stages_or_record_learner_diagnosis(local, stage):
    engine, browser, run_id = local
    with pytest.raises(live_lab.LiveLabError):
        with live_lab.operator_stage(engine, run_id, stage):
            pytest.fail("Unordered stage accepted")
    assert current(browser, run_id)["events"] == []


@pytest.mark.parametrize("change", [
    {"ready_targets":["report-api-no-output\npassword", "b"]},
    {"ready_targets":["dup", "dup"]}, {"ready_targets":["one"]}, {"worker_dns_ok":False},
    {"worker_transport_denied":False}, {"client_response":"unexpected"}, {"api_targets_only":False},
])
def test_runtime_traffic_requires_specific_positive_and_negative_controls(local, change):
    engine, browser, run_id = local
    operator_success(engine, run_id, "preflight")
    operator_success(engine, run_id, "deploy")
    with pytest.raises(live_lab.LiveLabError):
        with live_lab.operator_stage(engine, run_id, "baseline") as op:
            op.finish(dict(succeeded("baseline"), **change))
    assert current(browser, run_id)["next_stage"] == "baseline"


def test_new_activity_keeps_due_review_held_session_and_existing_grades(local, monkeypatch):
    from cloudforge import coach
    from test_coach_scopes import saved, start as start_coach
    from test_network_followups import offer_policy
    from test_followups import read, schedule

    engine, browser, run_id = local
    clock = main.now()
    monkeypatch.setattr(main, "now", lambda: clock - 3 * 86400)
    review, failed, repaired = offer_policy(browser, hinted=True)
    schedule(browser, review).raise_for_status()
    monkeypatch.setattr(main, "now", lambda: clock)
    held = start_coach(browser, "dashboard")
    assert held["target_id"] == review["id"]
    due = read(browser, review)
    course = browser.get("/v1/course").json()
    scoped = saved(browser, scope=coach.NETWORKING)
    for stage in ("preflight", "deploy", "baseline", "fault"):
        operator_success(engine, run_id, stage)
    answer(browser, run_id, "selector_mismatch").raise_for_status()
    for stage in ("repair", "recovery", "cleanup"):
        operator_success(engine, run_id, stage)
    assert current(browser, run_id)["status"] == "passed"
    assert saved(browser, scope="dashboard") == held and saved(browser, scope=coach.NETWORKING) == scoped
    assert read(browser, review) == due
    assert browser.get("/v1/course").json() == course
    for historical in (failed, repaired):
        assert browser.get("/v1/exercise-results/" + historical["id"]).json() == historical


def test_operator_requires_existing_local_file_and_owner_started_run(tmp_path):
    missing = make_engine("sqlite:///" + str(tmp_path / "absent.sqlite3"))
    remote = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    memory = make_engine("sqlite:///:memory:")
    try:
        for database in (remote, memory, missing):
            with pytest.raises(live_lab.LiveLabError, match="local SQLite"):
                with live_lab.operator_stage(database, str(UUID(int=51)), "preflight"):
                    pytest.fail("Operator accepted an unsupported database")
        assert not (tmp_path / "absent.sqlite3").exists()
        initialize(missing)
        with pytest.raises(live_lab.LiveLabError, match="Start the run"):
            with live_lab.operator_stage(missing, str(UUID(int=51)), "preflight"):
                pytest.fail("Operator created a learner run")
    finally:
        missing.dispose()
        memory.dispose()


def test_creation_intent_survives_crash_and_is_private_during_selective_cleanup(local):
    engine, browser, run_id = local
    operator_success(engine, run_id, "preflight")
    key, uid = next(iter(TEST_RESOURCE_UIDS.items()))
    with pytest.raises(live_lab.LiveLabError, match="creation intent"):
        with live_lab.operator_stage(engine, run_id, "deploy") as op:
            op.bind_resource(key, uid)
    # Simulate process loss immediately after persisting intent and before journaling the create response.
    with pytest.raises(InterruptedError):
        with live_lab.operator_stage(engine, run_id, "deploy") as op:
            token = op.prepare_create(key)
            assert live_lab.canonical_uid(token) and op.prepare_create(key) == token
            raise InterruptedError
    with live_lab.operator_stage(engine, run_id, "deploy") as op:
        assert op.create_tokens == {key: token} and op.resource_uids == {}
        op.fail("unavailable")
    with live_lab.operator_stage(engine, run_id, "cleanup") as op:
        assert op.create_tokens[key] == token
        # Runner matched both the private intent and reviewed manifest before reaching the UID writer.
        op.bind_resource(key, uid)
        op.begin_cleanup()
        op.finish(succeeded("cleanup"))
    response = browser.get(URL + "/" + run_id)
    assert response.json()["status"] == "abandoned" and token not in response.text
    assert "create_tokens" not in response.text and "resource_uids" not in response.text


def test_fresh_namespace_uid_cannot_be_reused_across_runs_in_same_cluster(local):
    engine, browser, old = local
    operator_success(engine, old, "preflight")
    operator_success(engine, old, "cleanup")
    new = browser.post(URL, json={"previous_run_id": old}).raise_for_status().json()["id"]
    with pytest.raises(live_lab.LiveLabError, match="fresh designated namespace"):
        operator_success(engine, new, "preflight")
    assert current(browser, new)["next_stage"] == "preflight"
    fresh_uid = str(UUID(int=44))
    prepare(engine, new, fresh_uid)
    with live_lab.operator_stage(engine, new, "preflight") as op:
        op.finish(dict(succeeded("preflight"), namespace_uid=fresh_uid))
    assert current(browser, new)["events"][-1]["fields"]["namespace_uid"] == fresh_uid


def test_preparation_is_private_idempotent_and_recovers_across_restart(local):
    engine, browser, run_id = local
    target = succeeded("preflight")
    identity = (target["context"], target["api_endpoint"], target["cluster_uid"], str(UUID(int=12)))
    initial = current(browser, run_id)
    assert initial["namespace"] == "cloudforge-cka-" + run_id and initial["preparation_status"] == "needed"
    with pytest.raises(live_lab.LiveLabError, match="Prepare the exact namespace"):
        with live_lab.operator_stage(engine, run_id, "preflight") as op:
            op.finish(target)
    with pytest.raises(InterruptedError):
        with live_lab.operator_preparation(engine, run_id) as op:
            token = op.reserve(*identity)
            assert op.reserve(*identity) == token
            with pytest.raises(live_lab.LiveLabError, match="Another local lab"):
                with live_lab.operator_stage(engine, run_id, "preflight"):
                    pytest.fail("stage should share the preparation lock")
            raise InterruptedError("terminal exited before creation response")
    assert current(browser, run_id) == initial
    reopened = make_engine(engine.url.render_as_string(hide_password=False))
    try:
        with live_lab.operator_preparation(reopened, run_id) as op:
            assert op.token == token and op.namespace_uid is None
            for i, alternate in enumerate(("other", "https://127.0.0.1:6444", str(UUID(int=16)), str(UUID(int=17)))):
                changed = list(identity)
                changed[i] = alternate
                with pytest.raises(live_lab.LiveLabError, match="differs"):
                    op.reserve(*changed)
            op.bind(NAMESPACE_UID)
            op.bind(NAMESPACE_UID)
            with pytest.raises(live_lab.LiveLabError, match="differs"):
                op.bind(str(UUID(int=18)))
        with pytest.raises(live_lab.LiveLabError, match="Reopen the terminal preparation"):
            op.reserve(*identity)
        prepared = current(browser, run_id)
        assert prepared == {**initial, "preparation_status": "prepared"}
        assert token not in browser.get(URL).text and identity[3] not in browser.get(URL).text
        for key, value in {
            "context": "other",
            "api_endpoint": "https://127.0.0.1:6444",
            "cluster_uid": str(UUID(int=18)),
            "namespace_uid": str(UUID(int=19)),
        }.items():
            with live_lab.operator_stage(reopened, run_id, "preflight") as stage:
                with pytest.raises(live_lab.LiveLabError, match="Prepare the exact namespace"):
                    stage.finish(dict(target, **{key: value}))
                stage.fail("identity")
        with live_lab.operator_stage(reopened, run_id, "preflight") as stage:
            stage.finish(target)
        with live_lab.operator_preparation(reopened, run_id) as resumed:
            assert resumed.run["next_stage"] == "deploy" and resumed.reserve(*identity) == token
        with live_lab.operator_stage(reopened, run_id, "deploy") as stage:
            child_uid = str(UUID(int=20))
            with pytest.raises(live_lab.LiveLabError, match="fields"):
                stage.remember_descendants(["unknown"])
            stage.remember_descendants([child_uid, child_uid])
            stage.fail("ownership")
        with live_lab.operator_preparation(reopened, run_id) as resumed:
            assert resumed.preparation["descendant_uids"] == [str(UUID(int=20))]
            assert resumed.run["next_stage"] == "deploy" and resumed.namespace_uid == NAMESPACE_UID
        assert str(UUID(int=20)) not in browser.get(URL).text
    finally:
        reopened.dispose()


def test_schema15_history_and_unfinished_run_retain_legacy_namespace(local):
    engine, browser, first = local
    # Reconstruct the data a schema-15 database contains, with the prior public view.
    with engine.begin() as connection:
        LiveLabPreparation.__table__.drop(connection)
        connection.execute(text("UPDATE schema_version SET version=15 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    legacy_before = current(browser, first)
    assert "preparation_status" not in legacy_before
    assert legacy_before["namespace"] == live_lab.NAMESPACE
    assert browser.post(URL, json={}).json() == legacy_before
    with live_lab.operator_preparation(engine, first) as op:
        assert op.preparation is None
        with pytest.raises(live_lab.LiveLabError, match="active managed"):
            op.reserve("test", "https://127.0.0.1", str(UUID(int=10)), str(UUID(int=12)))
    operator_success(engine, first, "preflight")
    operator_success(engine, first, "cleanup")
    ended = current(browser, first)
    assert ended["status"] == "abandoned" and "preparation_status" not in ended
    second = browser.post(URL, json={"previous_run_id": first}).raise_for_status().json()
    assert second["namespace"] == live_lab.managed_namespace(second["id"])
    assert second["preparation_status"] == "needed"
    assert second == browser.post(URL, json={"previous_run_id": first}).json()
    with pytest.raises(live_lab.LiveLabError, match="fresh designated namespace"):
        prepare(engine, second["id"], NAMESPACE_UID)
    assert current(browser, first) == ended


def test_terminal_preparation_requires_first_owner_and_active_run(local):
    engine, browser, run_id = local
    with write_session(engine) as db:
        outsider = User(id="separate-owner", owner_slot=2, email="separate@example.test",
                        display_name="Other", password_hash="unused")
        db.add(outsider)
        db.flush()
        foreign = live_lab.start(db, outsider.id, None).id
    with pytest.raises(live_lab.LiveLabError, match="owner account"):
        with live_lab.operator_preparation(engine, foreign):
            pytest.fail("foreign preparation granted")
    with live_lab.operator_stage(engine, run_id, "preflight") as stage:
        with pytest.raises(live_lab.LiveLabError, match="Another local lab"):
            with live_lab.operator_preparation(engine, run_id):
                pytest.fail("preparation raced stage command")
        stage.fail("prerequisites")
    assert current(browser, run_id)["preparation_status"] == "needed"
    before = current(browser, run_id)
    for endpoint in (URL + "/" + run_id + "/prepare", URL + "/" + run_id + "/preparation"):
        assert browser.post(endpoint, json={}).status_code == 404
    assert current(browser, run_id) == before
    operator_success(engine, run_id, "preflight")
    operator_success(engine, run_id, "cleanup")
    with pytest.raises(live_lab.LiveLabError, match="run has ended"):
        with live_lab.operator_preparation(engine, run_id):
            pytest.fail("completed run granted mutable preparation")


def test_preparation_does_not_allow_reusing_ungraded_reservation(local):
    engine, browser, run_id = local
    # Simulate a different unfinished owner run with earlier operator-only binding,
    # but no graded evidence; preflight history alone cannot protect it.
    with write_session(engine) as db:
        other = User(id="different", owner_slot=2, email="different@example.test",
                     display_name="Other", password_hash="unused")
        db.add(other)
        db.flush()
        other_run = live_lab.start(db, other.id, None)
        db.flush()
        other_prep = db.get(LiveLabPreparation, other_run.id)
        other_prep.cluster_uid = succeeded("preflight")["cluster_uid"]
        other_prep.namespace_uid = str(UUID(int=32))
    with pytest.raises(live_lab.LiveLabError, match="fresh designated namespace"):
        prepare(engine, run_id, str(UUID(int=32)))
    assert current(browser, run_id)["events"] == []
