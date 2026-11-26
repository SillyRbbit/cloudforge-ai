"""Guided storage handoffs on disposable databases using the real ledger and synthetic observations."""
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import text

from cloudforge import live_lab, live_storage as storage, main
from cloudforge.database import initialize, write_session
from cloudforge.models import AuthSession, StoragePracticeLink, User
from conftest import ORIGIN
from test_live_lab import URL, current, local
from test_live_practical import graded_retry, practical_success, ready
from test_live_storage import ident, storage_success


def miss_path(browser, run_id):
    event = current(browser, run_id)["practical"]["result"]["event_id"]
    return f"{URL}/{run_id}/results/{event}/storage-practice"


def accept(client, path, expected=None):
    return client.post(path, json={"expected_storage_run_id": expected})


def test_link_idempotence_marker_cleanup_optional_retry_and_restart(ready):
    engine, browser, _, harbor = ready
    browser.post(f"{URL}/{harbor}/hint", json={}).raise_for_status()
    practical_success(engine, harbor, "submit", miss="volume")
    path = miss_path(browser, harbor)
    original = current(browser, harbor)
    preview = browser.get(path).raise_for_status().json()
    assert preview["state"] == "available" and preview["storage_run_id"] is None
    assert preview["source"]["score"] == 2 and preview["source"]["assisted"]
    assert current(browser, harbor) == original
    with ThreadPoolExecutor(3) as pool:
        links = list(pool.map(lambda _: accept(browser, path).raise_for_status().json(), range(3)))
    linked = links[0]
    assert links == [linked] * 3 and linked["state"] == "resume"
    guided = linked["storage_run_id"]
    assert [r["id"] for r in browser.get(URL + "?lab_type=storage-03").json()["runs"]] == [guided]
    assert current(browser, guided)["storage_practice_sources"] == [linked["source"]]
    assert current(browser, harbor) == original

    for stage in ("preflight", "write", "replace"):
        storage_success(engine, guided, stage)
    pending = browser.get(path).json()
    readback = current(browser, guided)["events"][-1]
    assert pending["state"] == "cleanup" and pending["replacement_event_id"] == readback["id"]
    assert readback["fields"]["marker"] == "cloudforge-" + guided and pending["cleanup_event_id"] is None
    storage_success(engine, guided, "cleanup")
    complete = accept(browser, path).json()
    assert complete["state"] == "complete" and complete["storage_run_id"] == guided
    assert complete["replacement_event_id"] == readback["id"]
    assert complete["cleanup_event_id"] == current(browser, guided)["events"][-1]["id"]
    assert browser.get(URL + "?lab_type=practical").json()["runs"] == [original]

    orchard = graded_retry(engine, browser, harbor)
    orchard_grade = current(browser, orchard)["practical"]["result"]
    resolved = browser.get(path).json()
    assert resolved["state"] == "resolved" and resolved["storage_run_id"] == guided
    assert resolved["resolving_result"]["event_id"] == orchard_grade["event_id"]
    assert resolved["resolving_result"]["outcome"] == "retry_pass"
    assert resolved["replacement_event_id"] == complete["replacement_event_id"]
    assert current(browser, harbor)["practical"]["result"] == original["practical"]["result"]
    new_app = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    with TestClient(new_app) as client:
        client.cookies.update(browser.cookies)
        client.headers.update(browser.headers)
        assert accept(client, path).json() == resolved
        assert current(client, guided)["storage_practice_sources"] == [linked["source"]]
    new_app.state.engine.dispose()


def test_link_existing_and_reject_stale_choice_and_keep_abandoned_distinct(ready):
    engine, browser, _, harbor = ready
    practical_success(engine, harbor, "submit", miss="volume")
    path = miss_path(browser, harbor)
    assert browser.get(path).json()["state"] == "available"
    guided = browser.post(URL, json={"lab_type": storage.TYPE}).raise_for_status().json()["id"]
    storage_success(engine, guided, "preflight")
    previous = current(browser, guided)
    assert accept(browser, path).status_code == 409
    link = accept(browser, path, guided).raise_for_status().json()
    assert link["state"] == "resume" and link["storage_run_id"] == guided
    assert current(browser, guided) == dict(previous, storage_practice_sources=[link["source"]])
    with live_lab.operator_stage(engine, guided, "cleanup") as op:
        op.begin_cleanup()
        op.finish({"namespace_uid": ident(guided, "namespace"), "namespace_retained": True,
                   "owned_objects_remaining": 0, "claim_removed": True,
                   "pv_disposition": "never_bound", "backing_disposition": "never_bound"})
    closed = accept(browser, path).raise_for_status().json()
    assert closed["state"] == "abandoned" and closed["replacement_event_id"] is None and closed["cleanup_event_id"]
    assert closed["storage_run_id"] == guided


def test_older_results_resolver_not_repeats_newer_miss_and_isolation(ready):
    engine, browser, _, harbor = ready
    practical_success(engine, harbor, "submit", miss="volume")
    path = miss_path(browser, harbor)
    orchard = graded_retry(engine, browser, harbor)
    answer = current(browser, orchard)["practical"]["result"]
    assert browser.get(miss_path(browser, orchard)).status_code == 404
    wrong_event = current(browser, harbor)["events"][0]["id"]
    assert accept(browser, f"{URL}/{harbor}/results/{wrong_event}/storage-practice").status_code == 404
    repeat = graded_retry(engine, browser, orchard)
    resolved = accept(browser, path).json()
    assert resolved["state"] == "resolved" and resolved["storage_run_id"] is None
    assert resolved["resolving_result"]["event_id"] == answer["event_id"]
    assert resolved["latest_result"]["run_id"] == repeat
    next_miss = graded_retry(engine, browser, repeat, miss="volume")
    newer = accept(browser, path).json()
    assert newer["state"] == "superseded" and newer["resolving_result"] is None
    assert newer["latest_result"]["run_id"] == next_miss and newer["storage_run_id"] is None
    assert browser.get(URL + "?lab_type=storage-03").json()["runs"] == []
    with write_session(engine) as db:
        db.add(User(id="another", owner_slot=2, display_name="Another", email="another@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("another-cookie"), csrf_token="another", user_id="another",
                           expires_at=main.now() + 300))
    with TestClient(browser.app) as other:
        assert other.get(path).status_code == 401
        other.cookies.set(main.COOKIE, "another-cookie")
        other.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "another"})
        assert other.get(path).status_code == accept(other, path).status_code == 404
        assert other.get(URL + "?lab_type=storage-03").json()["runs"] == []
    assert browser.post(path, json={"expected_storage_run_id": None}, headers={"X-CSRF-Token": "wrong"}).status_code == 403


def test_schema18_migration_preserves_saved_evidence_and_does_not_link_existing_pass(ready):
    engine, browser, _, harbor = ready
    practical_success(engine, harbor, "submit", miss="volume")
    done = browser.post(URL, json={"lab_type": storage.TYPE}).raise_for_status().json()["id"]
    for stage in storage.STAGES:
        storage_success(engine, done, stage)
    before = [current(browser, rid) for rid in (harbor, done)]
    with engine.begin() as db:
        StoragePracticeLink.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=18 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    assert [current(browser, rid) for rid in (harbor, done)] == before
    path = miss_path(browser, harbor)
    assert browser.get(path).json()["storage_run_id"] is None
    fresh = accept(browser, path).raise_for_status().json()
    assert fresh["state"] == "resume" and fresh["storage_run_id"] != done
    assert current(browser, done) == before[1]

def test_two_distinct_misses_can_explicitly_share_one_unfinished_run(ready):
    engine, browser, _, first = ready
    practical_success(engine, first, "submit", miss="volume")
    first_path = miss_path(browser, first)
    linked = accept(browser, first_path).raise_for_status().json()
    guided = linked["storage_run_id"]
    newer = graded_retry(engine, browser, first, miss="volume")
    second_path = miss_path(browser, newer)
    assert browser.get(second_path).json()["storage_run_id"] is None
    assert accept(browser, second_path).status_code == 409
    second = accept(browser, second_path, guided).raise_for_status().json()
    assert second["source"]["run_id"] == newer and second["storage_run_id"] == guided
    assert current(browser, guided)["storage_practice_sources"] == [linked["source"], second["source"]]
    old = accept(browser, first_path).raise_for_status().json()
    assert old["state"] == "superseded" and old["storage_run_id"] == guided
    assert old["source"] == linked["source"] and old["latest_result"] == second["source"]
