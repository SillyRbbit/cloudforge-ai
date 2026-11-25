"""Synthetic storage evidence for ledger/browser checks. These tests never execute Kubernetes."""
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from cloudforge import live_lab, live_storage as storage, main
from cloudforge.database import initialize
from cloudforge.models import LiveLabBacking
from conftest import ORIGIN
from test_live_lab import URL, current, local, operator_success


def ident(run_id, key):
    return str(uuid5(NAMESPACE_URL, run_id + "/" + key))


def binding(run_id, policy):
    claim_uid = ident(run_id, "claim")
    return {"claim_uid": claim_uid, "pv_name": "pvc-" + claim_uid, "pv_uid": ident(run_id, "pv"),
            "backing_id": "5d" * 32, "reclaim_policy": policy, "node": "qa-node", "node_uid": ident(run_id, "node")}


def storage_fields(stage, run_id, policy="Delete"):
    namespace = ident(run_id, "namespace")
    if stage == "preflight":
        return {"context": "storage-test", "api_endpoint": "https://127.0.0.1:16443", "cluster_uid": str(UUID(int=10)),
                "namespace_uid": namespace, "server_version": "v1.34.13+k3s1", "nodes_ready": 1,
                "image_preloaded": True, "namespace_empty": True, "storage_class": "storage-qa",
                "storage_class_uid": str(UUID(int=200)), "provisioner": "rancher.io/local-path",
                "volume_binding_mode": "WaitForFirstConsumer", "reclaim_policy": policy}
    info = binding(run_id, policy)
    fields = {key: info[key] for key in storage.BINDING}
    if stage == "cleanup":
        return {**fields, "namespace_uid": namespace, "namespace_retained": True, "owned_objects_remaining": 0,
                "claim_removed": True, "reclaim_policy": policy, "pv_disposition": "released" if policy == "Retain" else "deleted",
                "backing_disposition": "retained" if policy == "Retain" else "removed"}
    written = {**fields, "claim_name": "marker-claim", "claim_phase": "Bound", "backing_present": True,
               "writer_uid": ident(run_id, "writer"), "marker": "cloudforge-" + run_id}
    if stage == "write":
        return written
    assert stage == "replace"
    return {**written, "reader_uid": ident(run_id, "reader"), "writer_removed": True}


def storage_success(engine, run_id, stage, policy="Delete"):
    fields = storage_fields(stage, run_id, policy)
    if stage == "preflight":
        with live_lab.operator_preparation(engine, run_id) as op:
            op.reserve(fields["context"], fields["api_endpoint"], fields["cluster_uid"], str(UUID(int=12)))
            op.bind(fields["namespace_uid"])
    with live_lab.operator_stage(engine, run_id, stage) as op:
        if op.already_done:
            return
        if stage == "write":
            for key, uid_field in ((storage.CLAIM, "claim_uid"), (storage.WRITER, "writer_uid")):
                op.prepare_create(key)
                op.bind_resource(key, fields[uid_field])
            op.bind_backing(binding(run_id, policy))
        if stage == "replace":
            op.prepare_create(storage.READER)
            op.bind_resource(storage.READER, fields["reader_uid"])
        if stage == "cleanup":
            op.begin_cleanup()
        op.finish(fields)


@pytest.fixture
def started(local):
    engine, browser, service_run = local
    run_id = browser.post(URL, json={"lab_type": "storage-03"}).raise_for_status().json()["id"]
    return engine, browser, service_run, run_id


@pytest.mark.parametrize("policy", ["Delete", "Retain"])
def test_storage_lifecycle_and_exact_reopen_while_service_active(started, policy):
    engine, browser, service_run, run_id = started
    original = current(browser, service_run)
    assert "lab_type" not in original
    assert browser.get(URL).json()["runs"] == [original]
    target = current(browser, run_id)
    assert target["lab_type"] == storage.TYPE
    assert target["id"] != service_run and target["namespace"] != original["namespace"]
    for _ in range(2):
        with live_lab.operator_preparation(engine, run_id) as op:
            op.fail("storage_unavailable", {"storage_class_count": 0, "storage_issue": "no_classes"})
    blocked = current(browser, run_id)
    assert blocked["preparation_status"] == "needed" and blocked["next_stage"] == "preflight"
    assert len(blocked["events"]) == 1 and blocked["events"][0]["status"] == "blocked"
    assert browser.post(URL, json={"lab_type": storage.TYPE}).json() == blocked
    for stage in storage.STAGES:
        storage_success(engine, run_id, stage, policy)
        op_run = current(browser, run_id)
        assert op_run["status"] == ("passed" if stage == "cleanup" else "active")
    completed = current(browser, run_id)
    assert [e["stage"] for e in completed["events"]] == ["preflight", *storage.STAGES]
    assert completed["events"][-1]["fields"] == storage_fields("cleanup", run_id, policy)
    assert current(browser, service_run) == original and browser.post(URL, json={}).json() == original
    reopened = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    with TestClient(reopened) as client:
        client.headers.update(browser.headers)
        client.cookies.update(browser.cookies)
        assert current(client, run_id) == completed
        assert client.get(URL + "?lab_type=storage-03").json()["runs"] == [completed]
        assert client.post(URL, json={"lab_type": storage.TYPE, "previous_run_id": service_run}).status_code == 409
        retry = client.post(URL, json={"lab_type": storage.TYPE, "previous_run_id": run_id}).raise_for_status().json()
        assert retry["events"] == [] and retry["namespace"] != completed["namespace"]
    reopened.state.engine.dispose()


@pytest.mark.parametrize("field", ["marker", "claim_uid", "pv_name", "pv_uid", "backing_id", "backing_present",
                                   "writer_uid", "reader_uid", "writer_removed", "claim_phase"])
def test_replacement_must_read_original_marker_using_same_backing_and_different_pod(started, field):
    engine, browser, _, run_id = started
    storage_success(engine, run_id, "preflight")
    storage_success(engine, run_id, "write")
    valid = storage_fields("replace", run_id)
    altered = {"marker": "cloudforge-" + ident(run_id, "unrelated"), "claim_uid": ident(run_id, "newclaim"),
               "pv_name": "different-volume", "pv_uid": ident(run_id, "another-volume"), "backing_id": "ae" * 32,
               "backing_present": False, "writer_uid": valid["reader_uid"], "reader_uid": valid["writer_uid"],
               "writer_removed": False, "claim_phase": "Pending"}
    with live_lab.operator_stage(engine, run_id, "replace") as op:
        op.prepare_create(storage.READER)
        op.bind_resource(storage.READER, valid["reader_uid"])
        with pytest.raises(live_lab.LiveLabError, match="outcome"):
            op.finish(dict(valid, **{field: altered[field]}))
        op.fail("observation", {"backing_present": False})
    assert current(browser, run_id)["next_stage"] == "replace"


@pytest.mark.parametrize("field,value", [("pv_disposition", "released"), ("backing_disposition", "retained"),
                                         ("claim_removed", False), ("owned_objects_remaining", 1), ("reclaim_policy","Retain")])
def test_cleanup_requires_both_dispositions_and_unchanged_binding(started, field, value):
    engine, browser, _, run_id = started
    for stage in storage.STAGES[:-1]:
        storage_success(engine, run_id, stage)
    with live_lab.operator_stage(engine, run_id, "cleanup") as op:
        assert op.backing == binding(run_id, "Delete")
        op.begin_cleanup()
        with pytest.raises(live_lab.LiveLabError, match="outcome"):
            op.finish(dict(storage_fields("cleanup", run_id), **{field: value}))
        op.fail("observation", {"storage_issue": "disposition_pending"})
    assert current(browser, run_id)["status"] == "active"
    storage_success(engine, run_id, "cleanup")
    assert current(browser, run_id)["status"] == "passed"


def test_storage_early_cleanup_missing_preflight_and_private_binding(started):
    engine, browser, service_run, run_id = started
    with pytest.raises(live_lab.LiveLabError, match="for this lab"):
        with live_lab.operator_stage(engine, service_run, "write"):
            pytest.fail("Service run entered storage")
    with pytest.raises(live_lab.LiveLabError, match="for this lab"):
        with live_lab.operator_stage(engine, run_id, "deploy"):
            pytest.fail("Storage run entered Service lab")
    with live_lab.operator_stage(engine, run_id, "preflight") as op:
        with pytest.raises(live_lab.LiveLabError):
            op.finish(storage_fields("preflight", run_id))
        op.fail("storage_unavailable", {"storage_issue": "class_missing"})
    assert browser.post(URL + "/" + run_id + "/diagnosis", json={"revision": 1, "choice": "selector_mismatch"}).status_code == 409
    storage_success(engine, run_id, "preflight")
    with live_lab.operator_stage(engine, run_id, "cleanup") as op:
        op.begin_cleanup()
        op.finish({"namespace_uid": ident(run_id, "namespace"), "namespace_retained": True,
                   "owned_objects_remaining": 0, "claim_removed": True,
                   "pv_disposition": "never_bound", "backing_disposition": "never_bound"})
    assert current(browser, run_id)["status"] == "abandoned"
    assert "node_uid" not in browser.get(URL + "/" + run_id).text


def test_schema16_migration_preserves_exact_service_history(local):
    engine, browser, old = local
    operator_success(engine, old, "preflight")
    service = current(browser, old)
    with engine.begin() as connection:
        LiveLabBacking.__table__.drop(connection)
        connection.execute(text("ALTER TABLE live_lab_runs DROP COLUMN lab_type"))
        connection.execute(text("UPDATE schema_version SET version=16 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    assert current(browser, old) == service
    assert browser.get(URL).json()["runs"] == [service]
    assert browser.get(URL + "?lab_type=storage-03").json()["runs"] == []


def test_partial_binding_survives_interruption_and_cleanup_checks_original_storage(started):
    engine, browser, _, run_id = started
    storage_success(engine, run_id, "preflight")
    binding_info = binding(run_id, "Delete")
    with pytest.raises(InterruptedError):
        with live_lab.operator_stage(engine, run_id, "write") as op:
            with pytest.raises(live_lab.LiveLabError, match="approved claim"):
                op.bind_backing(binding_info)
            op.prepare_create(storage.CLAIM)
            op.bind_resource(storage.CLAIM, binding_info["claim_uid"])
            with pytest.raises(live_lab.LiveLabError, match="approved claim"):
                op.bind_backing(dict(binding_info, reclaim_policy="Retain"))
            op.bind_backing(binding_info)
            raise InterruptedError("simulated terminal exit after PVC/PV binding")
    with live_lab.operator_preparation(engine, run_id) as pending:
        assert pending.backing == binding_info and pending.run["next_stage"] == "write"
    with live_lab.operator_stage(engine, run_id, "cleanup") as op:
        assert op.backing == binding_info
        with pytest.raises(live_lab.LiveLabError, match="observed PV or node identity"):
            op.bind_backing(dict(binding_info, node_uid=ident(run_id, "changed-node")))
        with pytest.raises(live_lab.LiveLabError, match="fields"):
            op.bind_backing(dict(binding_info, node="/untrusted/path"))
        assert op.backing == binding_info
        op.begin_cleanup()
        op.fail("observation", {"storage_issue": "disposition_pending"})
    with live_lab.operator_stage(engine, run_id, "cleanup") as resumed:
        assert resumed.backing == binding_info
        incomplete = {k: v for k, v in storage_fields("cleanup", run_id).items() if k in storage.CLEANUP}
        with pytest.raises(live_lab.LiveLabError, match="outcome"):
            resumed.finish(dict(incomplete, pv_disposition="never_bound", backing_disposition="never_bound"))
        resumed.finish(storage_fields("cleanup", run_id))
    ended = current(browser, run_id)
    assert ended["status"] == "abandoned" and ended["next_stage"] is None
