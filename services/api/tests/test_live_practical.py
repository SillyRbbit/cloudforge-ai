"""Synthetic terminal observations exercise the ledger without a Kubernetes connection."""
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from cloudforge import live_lab, live_practical as practical, live_storage as storage, main
from cloudforge.database import initialize, write_session
from cloudforge.models import AuthSession, LiveLabRun, LivePractical, User
from conftest import ORIGIN
from test_live_lab import URL, current, local, operator_success
from test_live_storage import binding, ident, storage_fields, storage_success


def practical_fields(stage, run_id, *, miss=None):
    if stage == "preflight":
        return dict(storage_fields(stage, run_id), policy_enforcing=True, dns_ready=True)
    if stage == "setup":
        return dict(storage_fields("write", run_id), namespace_uid=ident(run_id, "namespace"), api_ready=2,
                    client_ready=True, worker_ready=True)
    if stage == "cleanup":
        return storage_fields("cleanup", run_id)
    misses = {miss} if isinstance(miss, str) else set(miss or ())
    assert stage == "submit" and misses <= {"volume", "service", "policy"}
    fields = dict(ready_endpoints=0 if "service" in misses else 2, api_targets_only="service" not in misses,
                  client_access="service" not in misses, worker_denied="policy" not in misses, api_listeners_verified=2,
                  worker_denied_count=0 if "policy" in misses else 2, marker_recovered="volume" not in misses)
    if "volume" in misses:
        return dict(fields, replacement_uid=ident(run_id, "scratch"), replacement_mount="emptyDir",
                    marker_present=False, writer_removed=True)
    return dict(fields, **storage_fields("replace", run_id))


def practical_success(engine, run_id, stage, *, miss=None):
    fields = practical_fields(stage, run_id, miss=miss)
    if stage == "preflight":
        with live_lab.operator_preparation(engine, run_id) as op:
            op.reserve(fields["context"], fields["api_endpoint"], fields["cluster_uid"], str(UUID(int=12)))
            op.bind(fields["namespace_uid"])
    with live_lab.operator_stage(engine, run_id, stage) as op:
        if op.already_done:
            return
        if stage == "setup":
            for key in practical.SETUP_KEYS:
                uid = {storage.CLAIM: fields["claim_uid"], storage.WRITER: fields["writer_uid"]}.get(key, ident(run_id, key))
                op.prepare_create(key)
                op.bind_resource(key, uid)
            op.bind_backing(binding(run_id, "Delete"))
        if stage == "submit":
            op.assert_open()
            key = storage.READER if fields["marker_recovered"] else "Pod/marker-scratch"
            op.prepare_create(key)
            op.bind_resource(key, fields.get("reader_uid") or fields["replacement_uid"])
        if stage == "cleanup":
            op.begin_cleanup()
        op.finish(fields)


@pytest.fixture
def ready(local):
    engine, browser, original = local
    item = browser.post(URL, json={"lab_type": "practical"}).raise_for_status().json()
    run_id = item["id"]
    assert item["practical"]["started_at"] is None and item["practical"]["state"] == "preparing"
    assert item["practical"]["result"] is None
    for stage in ("preflight", "setup"):
        practical_success(engine, run_id, stage)
    return engine, browser, original, run_id


@pytest.mark.parametrize("miss", [None, "volume", "policy", "service"])
def test_one_submission_exact_requirement_and_restart(ready, miss):
    engine, browser, original_id, run_id = ready
    original = current(browser, original_id)
    course = browser.get("/v1/course").json()
    active = current(browser, run_id)["practical"]
    assert active["state"] == "running" and active["result"] is None and len(active["success_criteria"]) == 3
    assert active["duration_seconds"] == 1200 and active["variant"] == "harbor"
    assert "component=cargo-api" not in str(active) and "identity=dispatch" not in str(active)
    assert browser.post(URL + "/" + run_id + "/submit", json={"score": 3}).status_code == 404
    assert browser.post(URL + "/" + run_id + "/hint", json={"score": 3}).status_code == 422
    assert browser.post(URL + "/" + run_id + "/hint", json={}, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    reopened = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    with TestClient(reopened) as connected:
        connected.cookies.update(browser.cookies)
        connected.headers.update(browser.headers)
        same = connected.post(URL, json={"lab_type": "practical"}).json()
        assert same["id"] == run_id and same["practical"]["deadline_at"] == active["deadline_at"]
        practical_success(engine, run_id, "submit", miss=miss)
        saved = current(connected, run_id)
        checked = saved["practical"]["result"]
        assert checked["event_id"] == saved["events"][-1]["id"]
        assert checked["checked_at"] == saved["events"][-1]["at"]
        assert "component=cargo-api" in checked["requirements"][0]["feedback"]
        assert "identity=dispatch" in checked["requirements"][1]["feedback"]
        assert checked["score"] == (2 if miss else 3)
        assert checked["outcome"] == ("miss" if miss else "first_unassisted")
        assert [r["id"] for r in checked["requirements"] if not r["passed"]] == ([miss] if miss else [])
        if miss == "volume":
            assert "emptyDir" in checked["requirements"][2]["feedback"]
        practical_success(engine, run_id, "submit")
        assert current(connected, run_id) == saved
        assert connected.post(URL + "/" + run_id + "/hint", json={}).status_code == 409
        practical_success(engine, run_id, "cleanup")
        done = current(connected, run_id)
        assert done["status"] == ("failed" if miss else "passed")
        assert done["practical"]["result"] == checked
        assert connected.get(URL + "?lab_type=practical").json()["runs"] == [done]
        assert current(connected, original_id) == original and connected.get("/v1/course").json() == course
    reopened.state.engine.dispose()


def test_deadline_is_authoritative_during_submission_and_cleanup_still_works(ready, monkeypatch):
    engine, browser, _, run_id = ready
    with engine.connect() as db:
        deadline = db.scalar(text("SELECT deadline FROM live_practicals WHERE run_id = :id"), {"id": run_id})
        start = db.scalar(text("SELECT started_at FROM live_practicals WHERE run_id = :id"), {"id": run_id})
        assert deadline - start == 1200
    clock = [deadline - 1]
    monkeypatch.setattr(practical, "now", lambda: clock[0])
    with pytest.raises(live_lab.LiveLabError, match="deadline"):
        with live_lab.operator_stage(engine, run_id, "submit") as op:
            op.assert_open()
            clock[0] = deadline
            op.finish(dict(ready_endpoints=0, api_targets_only=False, client_access=False, worker_denied=False,
                           api_listeners_verified=2, worker_denied_count=0, marker_recovered=False))
    for _ in range(2):
        due = current(browser, run_id)
        assert due["next_stage"] == "cleanup" and due["practical"]["state"] == "expired"
        assert due["practical"]["result"] is None and due["events"][-1]["at"] == practical.timestamp(deadline)
        assert browser.post(URL + "/" + run_id + "/hint", json={}).json() == due
        assert [e["status"] for e in due["events"]].count("expired") == 1
    with pytest.raises(live_lab.LiveLabError, match="deadline"):
        practical_success(engine, run_id, "submit")
    practical_success(engine, run_id, "cleanup")
    assert current(browser, run_id)["status"] == "expired"


def test_assistance_retry_and_repeat_separate_from_original(ready):
    engine, browser, _, run_id = ready
    for index, expected in enumerate(["assisted_pass", "retry_pass", "repeat_pass"], 1):
        if index == 1:
            for _ in range(2):
                hinted = browser.post(URL + "/" + run_id + "/hint", json={}).raise_for_status().json()
                assert hinted["practical"]["hint"] and hinted["practical"]["assisted"]
                assert [e["stage"] for e in hinted["events"]].count("hint") == 1
        else:
            next_attempt = browser.post(URL, json={"lab_type": "practical", "previous_run_id": run_id}).raise_for_status().json()
            run_id = next_attempt["id"]
            assert next_attempt["practical"]["variant"] == ("orchard" if index == 2 else "harbor")
            assert next_attempt["practical"]["deadline_at"] is None
            practical_success(engine, run_id, "preflight")
            practical_success(engine, run_id, "setup")
        practical_success(engine, run_id, "submit")
        practical_success(engine, run_id, "cleanup")
        result = current(browser, run_id)["practical"]
        assert result["result"]["outcome"] == expected and result["attempt_number"] == index
        if index == 2:
            assert "workload=harvest-api" in result["result"]["requirements"][0]["feedback"]
            assert "caller=packing-desk" in result["result"]["requirements"][1]["feedback"]
    assert [r["practical"]["result"]["outcome"] for r in browser.get(URL + "?lab_type=practical").json()["runs"]] == [
        "repeat_pass", "retry_pass", "assisted_pass"]


def test_partial_setup_can_be_cleaned_and_blocked_setup_never_starts_clock(local):
    engine, browser, _ = local
    run_id = browser.post(URL, json={"lab_type": "practical"}).raise_for_status().json()["id"]
    with live_lab.operator_preparation(engine, run_id) as op:
        op.fail("storage_unavailable", {"storage_class_count": 0, "storage_issue": "no_classes"})
    practical_success(engine, run_id, "preflight")
    with live_lab.operator_stage(engine, run_id, "setup") as op:
        op.prepare_create(storage.CLAIM)
        op.fail("observation")
    assert current(browser, run_id)["practical"]["deadline_at"] is None
    with live_lab.operator_stage(engine, run_id, "cleanup") as op:
        op.begin_cleanup()
        op.finish(dict(namespace_uid=op.namespace_uid, namespace_retained=True, owned_objects_remaining=0,
                       claim_removed=True, pv_disposition="never_bound", backing_disposition="never_bound"))
    assert current(browser, run_id)["status"] == "abandoned"


def test_schema17_catalog_and_history_survive_migration(local):
    engine, browser, old = local
    operator_success(engine, old, "preflight")
    second = browser.post(URL, json={"lab_type": "storage-03"}).raise_for_status().json()["id"]
    for stage in storage.STAGES:
        storage_success(engine, second, stage)
    before = [current(browser, run_id) for run_id in [old, second]]
    course = browser.get("/v1/course").json()
    with engine.begin() as db:
        LivePractical.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=17 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    assert [current(browser, run_id) for run_id in [old, second]] == before
    assert browser.get("/v1/course").json() == course
    assert browser.get(URL + "?lab_type=practical").json() == {"runs": []}


@pytest.mark.parametrize("tamper", [
    {"marker": "cloudforge-00000000-0000-0000-0000-000000000000"},
    {"api_listeners_verified": 1}, {"worker_denied_count": 0},
    {"reader_uid": str(UUID(int=9))}, {"backing_present": False},
])
def test_failed_identity_or_control_check_does_not_consume_submission(ready, tamper):
    engine, browser, _, run_id = ready
    fields = practical_fields("submit", run_id)
    with live_lab.operator_stage(engine, run_id, "submit") as op:
        op.prepare_create(storage.READER)
        op.bind_resource(storage.READER, fields["reader_uid"])
        with pytest.raises(live_lab.LiveLabError, match="identities"):
            op.finish(dict(fields, **tamper))
        op.fail("observation")
    current_run = current(browser, run_id)
    assert current_run["next_stage"] == "submit" and current_run["practical"]["result"] is None
    practical_success(engine, run_id, "submit")
    assert current(browser, run_id)["practical"]["result"]["score"] == 3


def test_read_only_inspection_settles_expiry_without_a_browser(ready, monkeypatch):
    engine, browser, _, run_id = ready
    monkeypatch.setattr(practical, "now", lambda: 10000000000)
    with live_lab.operator_preparation(engine, run_id) as op:
        assert op.run["practical"]["state"] == "expired" and op.run["next_stage"] == "cleanup"
    practical_success(engine, run_id, "cleanup")
    assert current(browser, run_id)["practical"]["result"] is None


def test_optional_practical_account_scope_and_concurrent_expiry(app, client):
    with ThreadPoolExecutor(2) as pool:
        records = list(pool.map(lambda _: client.post(URL, json={"lab_type": practical.TYPE}).raise_for_status().json(), range(2)))
    assert records[0] == records[1]
    run_id = records[0]["id"]
    path = URL + "/" + run_id
    with write_session(app.state.engine) as db:
        db.add(User(id="second-user", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("second-user-session"), csrf_token="other", user_id="second-user",
                           expires_at=main.now() + 300))
        # Only the disposable test database's clock is advanced; no terminal observation or grade is fabricated.
        exam = db.get(LivePractical, run_id)
        exam.started_at = practical.now() - practical.DURATION - 1
        exam.deadline = exam.started_at + practical.DURATION
        db.get(LiveLabRun, run_id).next_stage = "submit"
    with TestClient(app) as other:
        assert other.get(path).status_code == 401
        assert other.get(path + "/coach").status_code == 401
        other.cookies.set(main.COOKIE, "second-user-session")
        other.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "other"})
        assert other.get(URL + "?lab_type=practical").json() == {"runs": []}
        assert other.get(path).status_code == 404
        assert other.get(path + "/coach").status_code == 404
        assert other.post(path + "/hint", json={}).status_code == 404
    with ThreadPoolExecutor(3) as pool:
        snapshots = list(pool.map(lambda _: current(client, run_id), range(3)))
    assert snapshots[0] == snapshots[1] == snapshots[2]
    assert snapshots[0]["next_stage"] == "cleanup" and snapshots[0]["practical"]["result"] is None
    assert [ev["status"] for ev in snapshots[0]["events"]] == ["expired"]


def handoff(browser, run_id):
    return browser.get(f"{URL}/{run_id}/coach").raise_for_status().json()


def graded_retry(engine, browser, previous, miss=None):
    practical_success(engine, previous, "cleanup")
    run_id = browser.post(URL, json={"lab_type": "practical", "previous_run_id": previous}).raise_for_status().json()["id"]
    for stage in ("preflight", "setup", "submit"):
        practical_success(engine, run_id, stage, miss=miss)
    return run_id


def test_practical_coach_storage_resolution_is_exact_and_repeat_preserves_resolver(ready):
    engine, browser, service, harbor = ready
    active_coach = browser.post("/v1/coach/start", json={"scope": "networking-02"}).raise_for_status().json()["session"]
    browser.post(f"{URL}/{harbor}/hint", json={}).raise_for_status()
    practical_success(engine, harbor, "submit", miss="volume")
    assert browser.get(f"{URL}/{service}/coach").status_code == 404
    original = current(browser, harbor)
    source = handoff(browser, harbor)
    assert (source["state"], source["activity"], source["requirement"]) == ("recommended", "storage-lab", "volume")
    assert "emptyDir" in source["reason"] and "marker was absent" in source["reason"]
    assert source["source"] == source["evidence"] == dict(
        run_id=harbor, event_id=original["practical"]["result"]["event_id"], variant="harbor",
        attempt_number=1, assisted=True, score=2, total=3, outcome="miss")
    assert source["unfinished"] == [
        {"kind": "coach", "id": active_coach["id"], "scope": "networking-02"},
        {"kind": "service-lab", "id": service, "scope": None},
        {"kind": "practical", "id": harbor, "scope": None}]
    assert current(browser, harbor) == original
    assert browser.get("/v1/coach?scope=networking-02").json()["session"] == active_coach

    orchard = graded_retry(engine, browser, harbor)
    resolving = current(browser, orchard)["practical"]["result"]
    resolved = handoff(browser, harbor)
    assert (resolved["state"], resolved["activity"], resolved["requirement"]) == ("resolved", None, "volume")
    assert resolved["source"] == source["source"]
    assert resolved["evidence"] == dict(run_id=orchard, event_id=resolving["event_id"], variant="orchard",
                                       attempt_number=2, assisted=False, score=3, total=3, outcome="retry_pass")
    assert resolved["resolutions"] == [{"requirement": "volume", "evidence": resolved["evidence"]}]
    assert "replacement Pod read the exact marker" in resolved["reason"]
    assert handoff(browser, orchard)["state"] == "passed"
    repeat = graded_retry(engine, browser, orchard)
    assert handoff(browser, repeat)["source"]["outcome"] == "repeat_pass"
    assert handoff(browser, harbor)["resolutions"] == resolved["resolutions"]
    restarted = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    with TestClient(restarted) as connected:
        connected.cookies.update(browser.cookies)
        assert handoff(connected, harbor) == handoff(browser, harbor)
    restarted.state.engine.dispose()


def test_practical_coach_newer_miss_and_multiple_miss_priority(ready):
    engine, browser, _, harbor = ready
    practical_success(engine, harbor, "submit", miss={"service", "volume", "policy"})
    first = handoff(browser, harbor)
    assert first["activity"] == "service-lab" and "0 ready targets" in first["reason"] and first["resolutions"] == []
    orchard = graded_retry(engine, browser, harbor, miss={"volume", "policy"})
    second = handoff(browser, harbor)
    assert second["evidence"]["run_id"] == orchard and second["source"] == first["source"]
    assert second["activity"] == "network-policy" and "2 of 2 healthy API listeners" in second["reason"]
    assert second["resolutions"] == [{"requirement": "service", "evidence": second["evidence"]}]
    repeat = graded_retry(engine, browser, orchard, miss="service")
    third = handoff(browser, harbor)
    assert third["activity"] == "service-lab" and third["evidence"]["run_id"] == repeat
    assert [item["requirement"] for item in third["resolutions"]] == ["policy", "volume"]
    assert all(item["evidence"] == third["evidence"] for item in third["resolutions"])


def test_practical_coach_expiry_is_ungraded_and_reading_never_settles_clock(ready, monkeypatch):
    engine, browser, _, harbor = ready
    practical_success(engine, harbor, "submit", miss="policy")
    practical_success(engine, harbor, "cleanup")
    first = handoff(browser, harbor)
    orchard = browser.post(URL, json={"lab_type": "practical", "previous_run_id": harbor}).json()["id"]
    for stage in ("preflight", "setup"):
        practical_success(engine, orchard, stage)
    monkeypatch.setattr(practical, "now", lambda: 10000000000)
    expired = handoff(browser, orchard)
    assert expired["state"] == "ungraded" and expired["source"] is expired["evidence"] is expired["activity"] is None
    assert "expired" in expired["reason"] and not expired["resolutions"]
    with engine.connect() as db:
        assert db.scalar(text("SELECT next_stage FROM live_lab_runs WHERE id=:id"), {"id": orchard}) == "submit"
    assert current(browser, orchard)["practical"]["state"] == "expired"
    practical_success(engine, orchard, "cleanup")
    assert handoff(browser, harbor) == first


@pytest.mark.parametrize("bad_pin", [("unregistered-adapter", 1), ("cka-kubernetes-practical", 9)])
def test_unknown_pin_preserves_history_and_denies_every_execution_boundary(ready, bad_pin):
    engine, browser, _, run_id = ready
    original = current(browser, run_id)
    with write_session(engine) as db:
        exam = db.get(LivePractical, run_id)
        exam.adapter_id, exam.adapter_revision = bad_pin
    history = current(browser, run_id)
    details = history["practical"]
    assert (details["adapter_id"], details["adapter_revision"], details["adapter_available"]) == (*bad_pin, False)
    assert history["events"] == original["events"] and details["deadline_at"] == original["practical"]["deadline_at"]
    for lease in (live_lab.operator_preparation(engine, run_id),
                  live_lab.operator_stage(engine, run_id, "submit"),
                  live_lab.operator_stage(engine, run_id, "cleanup")):
        with pytest.raises(live_lab.LiveLabError) as error, lease:
            pytest.fail("An unavailable adapter exposed an operator lease")
        assert error.value.code == "live_lab_adapter"
    assert browser.post(f"{URL}/{run_id}/hint", json={}).status_code == 409
    after = current(browser, run_id)
    assert after["revision"] == original["revision"] and after["events"] == original["events"]
    assert after["practical"]["result"] is after["practical"]["hint"] is None


def test_schema20_migration_pins_original_adapter_independently_of_new_default(app, client, monkeypatch):
    from cloudforge import lab_adapters

    # Simulate the previous schema using a real owner-created run and its saved deadline.
    run_id = client.post(URL, json={"lab_type": "practical"}).raise_for_status().json()["id"]
    with write_session(app.state.engine) as db:
        exam = db.get(LivePractical, run_id)
        assert (exam.adapter_id, exam.adapter_revision) == ("cka-kubernetes-practical", 1)
        exam.started_at = practical.now()
        exam.deadline = exam.started_at + practical.DURATION
        row = db.get(LiveLabRun, run_id)
        row.next_stage = "submit"
        live_lab.append(db, row, "hint", "assisted", {}, at=exam.started_at)
        exam.hint_at = exam.started_at
    original = current(client, run_id)
    with app.state.engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE live_practicals DROP COLUMN adapter_id")
        conn.exec_driver_sql("ALTER TABLE live_practicals DROP COLUMN adapter_revision")
        conn.exec_driver_sql("UPDATE schema_version SET version=20 WHERE id=1")
    monkeypatch.setattr(lab_adapters, "CURRENT_PRACTICAL", ("future-practical", 2))
    initialize(app.state.engine)
    initialize(app.state.engine)
    restored = current(client, run_id)
    original["practical"].pop("server_now")
    restored["practical"].pop("server_now")
    assert restored == original
    assert client.post(URL, json={"lab_type": "practical"}).raise_for_status().json()["id"] == run_id


def test_missing_current_adapter_cannot_allocate_a_run_or_reservation(app, client, monkeypatch):
    from cloudforge import lab_adapters

    monkeypatch.setattr(lab_adapters, "CURRENT_PRACTICAL", ("cka-kubernetes-practical", 99))
    response = client.post(URL, json={"lab_type": "practical"})
    assert response.status_code == 503 and response.json()["code"] == "live_lab_adapter"
    with app.state.engine.connect() as db:
        for table in ("live_lab_runs", "live_lab_preparations", "live_practicals", "live_lab_events"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0
