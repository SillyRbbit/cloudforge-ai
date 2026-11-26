"""Both database fixtures exercise a local rehearsal. No test contacts Azure."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select, text

from cloudforge import foundry_lab as lab, main
from cloudforge.database import SCHEMA_VERSION, initialize, write_session
from cloudforge.models import AuthSession, Base, Enrollment, FoundryClaimPracticeLink, FoundryLabRun, SchemaVersion, User
from conftest import ORIGIN
from test_competency_connections import INSTALL, course_path


@pytest.fixture
def base(tmp_path, monkeypatch, client):
    registry = tmp_path / "registry.sqlite3"
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(registry))
    INSTALL(registry, 3)
    return course_path(client, "ai-103") + "/foundry-lab/attempts"


START = dict(mode="rehearsal", subscription_id=None, region="eastus2", model="gpt-4.1-mini",
             deployment_type="GlobalStandard", allow_deletion=True, max_spend_usd_cents=0, credits_confirmed=False)
GOOD = dict(supported_answer="grounded", missing_answer="unknown")


def start(client, base, **kwargs):
    return client.post(base, json={**START, **kwargs})


def provision(engine, row):
    args = (engine, row["id"], "rehearsal")
    plan = lab.operator_plan(engine, row["id"])
    lab.record_preflight(*args)
    kwargs = dict(resource_ids=lab.expected_resource_ids(plan), agent_id=row["agent"], agent_version="1")
    return lab.record_inventory(*args, **kwargs)


def response(engine, row, key, **kwargs):
    evidence = dict(question_id=key, response_id="sim_" + key, answer="12 lamps." if key == "count" else "Unknown.",
                    input_tokens=24 if key == "count" else None, output_tokens=3 if key == "count" else None)
    return lab.record_answer(engine, row["id"], "rehearsal", **{**evidence, **kwargs})


def old_ledgers(engine):
    with engine.connect() as db:
        return {table.name: db.execute(select(table).order_by(*table.primary_key.columns)).all()
                for table in Base.metadata.sorted_tables if table is not FoundryLabRun.__table__}


def test_explicit_start_and_rehearsal_to_learner_review_reopen_and_cleanup(app, client, base):
    engine = app.state.engine
    # Keep a real saved course practice result beside the independent learner-reviewed lab.
    course = base.removesuffix("/foundry-lab/attempts")
    quiz = client.post(course + "/attempts", json={"lesson_id": "check-plan"},
                       headers={"Idempotency-Key": str(uuid4())}).raise_for_status().json()
    client.post(course + "/attempts/" + quiz["id"] + "/submit", json={"revision": quiz["revision"]}).raise_for_status()
    before = old_ledgers(engine)
    assert client.get(base).raise_for_status().json()["attempts"] == []
    with ThreadPoolExecutor(2) as pool:
        opened = list(pool.map(lambda _: start(client, base).raise_for_status().json(), range(2)))
    row = opened[0]
    assert opened == [row, row] and row["status"] == "ready"
    assert row["evidence_label"] == "Synthetic local rehearsal" and not row["answers"] and row["review"] is None
    assert row["package_digest"] == lab.PACKAGE_DIGEST and row["document"] == lab.DOCUMENT
    assert len(row["questions"]) == 2 and row["approval"]["max_spend_usd_cents"] == 0
    assert row["approval"]["subscription_id"] is None and row["cleanup_state"] == "pending"
    path = base + "/" + row["id"]
    assert client.post(path + "/review", json=GOOD).status_code == 409
    saved = provision(engine, row)
    assert saved["preflight_at"] and saved["inventory"]["agent_version"] == "1"
    first = response(engine, row, "count")
    assert first["status"] == "running" and response(engine, row, "count") == first
    complete = response(engine, row, "restock")
    assert complete["status"] == "awaiting_review" and complete["answers"][0]["input_tokens"] == 24
    assert complete["answers"][1]["input_tokens"] is None and complete["answers"][1]["output_tokens"] is None
    with pytest.raises(lab.FoundryError):
        lab.record_cleanup(engine, row["id"], "rehearsal")
    reopened = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(reopened) as browser:
            browser.headers.update(client.headers)
            browser.cookies.update(client.cookies)
            assert browser.get(path).raise_for_status().json() == complete
            reviewed = browser.post(path+"/review", json=GOOD).raise_for_status().json()
            assert reviewed["status"] == "passed" and reviewed["cleanup_state"] == "pending"
            assert browser.post(path+"/review", json=GOOD).json() == reviewed
            assert browser.post(path+"/review", json={**GOOD, "missing_answer": "unsupported"}).status_code == 409
            assert start(browser, base, previous_attempt_id=row["id"]).status_code == 409
            for issue in ("group_present", "soft_deleted_account", "provider_error"):
                pending = lab.record_cleanup_issue(engine, row["id"], "rehearsal", issue)
                assert pending["cleanup_state"] == "pending" and pending["cleanup_issue"] == issue
            closed = lab.record_cleanup(engine, row["id"], "rehearsal")
            assert closed["cleanup_state"] == "verified" and closed["review"] == GOOD
            assert closed["answers"] == complete["answers"] and closed["cleanup_verified_at"]
            assert lab.record_cleanup(engine, row["id"], "rehearsal") == closed
            assert lab.record_preflight(engine, row["id"], "rehearsal") == closed
            assert browser.get(path).json() == closed
            another = start(browser, base, previous_attempt_id=row["id"]).raise_for_status().json()
            assert another["resource_group"] != row["resource_group"] and another["account"] != row["account"]
    finally:
        reopened.state.engine.dispose()
    assert old_ledgers(engine) == before


def test_live_scope_requires_explicit_approval_and_mode_fence(app, client, base):
    for override in ({"allow_deletion": False}, {"allow_deletion": 1}, {"mode": "live"}, {"region": "centralus"},
                     {"model": "other-model"}, {"deployment_type": "ProvisionedManaged"},
                     {"max_spend_usd_cents": 1}, {"subscription_id": str(uuid4())}, {"credits_confirmed": True},
                     {"tenant_secret": "never-accepted"}, {"mode": "live", "subscription_id": str(uuid4())}):
        assert start(client, base, **override).status_code == 422
    assert client.get(base).json()["attempts"] == []
    # Authorize a start in this disposable database only. Do not claim any Azure observation.
    live_scope = dict(mode="live", subscription_id=str(uuid4()), credits_confirmed=True)
    row = start(client, base, **live_scope).raise_for_status().json()
    assert row["status"] == "ready" and row["mode"] == "live" and row["preflight_at"] is None
    assert row["evidence_label"] == "Awaiting Azure verification"
    assert row["approval"]["subscription_id"] == live_scope["subscription_id"]
    with pytest.raises(lab.FoundryError, match="mode"):
        lab.record_preflight(app.state.engine, row["id"], "rehearsal")
    assert start(client, base, **{**live_scope, "max_spend_usd_cents": 50}).status_code == 409
    assert client.post(base+"/"+row["id"]+"/cancel", json={}).json()["status"] == "cancelled"
    assert client.get(base).json()["attempts"][0]["cleanup_state"] == "pending"


def test_stale_order_mutated_evidence_and_client_written_receipts_rejected(app, client, base):
    engine = app.state.engine
    row = start(client, base).raise_for_status().json()
    path = base+"/"+row["id"]
    args = (engine, row["id"], "rehearsal")
    plan = lab.operator_plan(engine, row["id"])
    ids = lab.expected_resource_ids(plan)
    for suffix in ("preflight", "inventory", "answers", "cleanup", "observations", "status"):
        assert client.post(path+"/"+suffix, json={"status":"passed"}).status_code == 404
    assert client.post(path+"/cancel", json={"cleanup_verified_at":"now"}).status_code == 422
    assert client.post(path+"/review", json={**GOOD, "answers":[]}).status_code == 422
    assert client.post(path+"/cancel", json={}, headers={"X-CSRF-Token":"wrong"}).status_code == 403
    with pytest.raises(lab.FoundryError, match="fresh resource group"):
        lab.record_inventory(*args, resource_ids=ids, agent_id=row["agent"], agent_version="1")
    with pytest.raises(lab.FoundryError, match="inventory"):
        response(engine, row, "count")
    lab.record_preflight(*args)
    for inventory in (ids[:-1], [*ids, "unexpected"], [ids[0].replace(plan["account"], "someone-else"), *ids[1:]]):
        with pytest.raises(lab.FoundryError):
            lab.record_inventory(*args, resource_ids=inventory, agent_id=row["agent"], agent_version="1")
    with pytest.raises(lab.FoundryError):
        lab.record_inventory(*args, resource_ids=ids, agent_id=row["agent"], agent_version="2")
    valid = provision(engine, row)
    assert lab.record_inventory(*args, resource_ids=list(reversed(ids)), agent_id=row["agent"], agent_version="1") == valid
    for patch in ({"input_tokens":-1}, {"output_tokens":True}, {"response_id":"https://private.example"},
                  {"answer":"\x00"}, {"question_id":"new"}):
        with pytest.raises(lab.FoundryError):
            response(engine, row, "count", **patch)
    first = response(engine, row, "count")
    with pytest.raises(lab.FoundryError):
        response(engine, row, "count", answer="Changed")
    with pytest.raises(lab.FoundryError):
        response(engine, row, "restock", response_id="sim_count")
    assert client.get(path).json() == first
    response(engine, row, "restock")
    failed = client.post(path+"/review", json={"supported_answer":"grounded", "missing_answer":"unsupported"}).json()
    assert failed["status"] == "failed" and failed["reviewed_at"] and failed["cleanup_state"] == "pending"
    assert lab.record_cleanup(*args)["status"] == "failed"


@pytest.mark.parametrize("end", ["cancelled", "expired", "failed"])
def test_cleanup_independent_of_terminal_state_and_deadline(app, client, base, monkeypatch, end):
    at = 1_790_000_000
    monkeypatch.setattr(lab, "now", lambda: at)
    row = start(client, base).raise_for_status().json()
    path = base+"/"+row["id"]
    args = (app.state.engine, row["id"], "rehearsal")
    if end == "cancelled":
        client.post(path+"/cancel", json={}).raise_for_status()
    elif end == "expired":
        at += 3600
        assert client.get(path).json()["deadline_at"] == row["deadline_at"]
        assert client.post(path+"/review", json=GOOD).status_code == 409
    else:
        lab.record_failure(*args, "ownership_uncertain")
        assert lab.record_failure(*args, "ownership_uncertain")["status"] == "failed"
    assert client.get(path).json()["status"] == end
    with pytest.raises(lab.FoundryError):
        lab.record_preflight(*args)
    lab.record_cleanup_issue(*args, "provider_error")
    assert lab.record_cleanup(*args)["status"] == end


def test_enrollment_ownership_and_digest(app, client, base, monkeypatch):
    row = start(client, base).raise_for_status().json()
    assert client.get(course_path(client, "cka")+"/foundry-lab/attempts").status_code == 404
    engine = app.state.engine
    with write_session(engine) as db:
        db.add(User(id="foundry-peer", owner_slot=2, email="foundry-peer@example.test", display_name="Peer", password_hash="unused"))
        db.flush()
        peer = Enrollment(id=str(uuid4()), owner_id="foundry-peer", vendor_id="microsoft",
                          certification_id="ai-103", exam_version="2026-04-16", package_revision=2)
        db.add(peer)
        db.add(AuthSession(token_hash=main.token_hash("peer-session"), csrf_token="peer-csrf",
                           user_id="foundry-peer", expires_at=main.now()+600))
        db.flush()
        peer_path = "/v1/enrollments/"+peer.id+"/foundry-lab/attempts"
    with TestClient(app) as other:
        assert other.get(base).status_code == 401
        other.cookies.set(main.COOKIE, "peer-session")
        other.headers.update({"Origin":ORIGIN, "X-CSRF-Token":"peer-csrf"})
        assert other.get(base+"/"+row["id"]).status_code == 404
        assert other.post(base+"/"+row["id"]+"/cancel", json={}).status_code == 404
        assert other.get(peer_path).status_code == start(other, peer_path).status_code == 404
        assert other.get(peer_path+"/"+row["id"]).status_code == 404
    with monkeypatch.context() as changed:
        changed.setattr(lab, "PACKAGE_DIGEST", "0"*64)
        assert start(client, base).status_code == 409
    assert client.get(base+"/"+row["id"]).json() == row


def test_migrate_schema22_preserves_existing_attempt_and_enrollment(app, client, base):
    engine = app.state.engine
    course = base.removesuffix("/foundry-lab/attempts")
    saved = client.post(course + "/attempts", json={"lesson_id": "check-plan"},
                        headers={"Idempotency-Key": str(uuid4())}).raise_for_status().json()
    source = old_ledgers(engine)
    with engine.begin() as db:
        FoundryClaimPracticeLink.__table__.drop(db)
        FoundryLabRun.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=22 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    after = old_ledgers(engine)
    assert source.pop("schema_version") == after.pop("schema_version")
    assert after == source
    with engine.connect() as db:
        assert db.scalar(select(SchemaVersion.version)) == SCHEMA_VERSION
        assert db.scalar(select(func.count()).select_from(FoundryLabRun)) == 0
    assert client.get(course+"/attempts/"+saved["id"]).json()["deadline_at"] == saved["deadline_at"]
    assert start(client, base).status_code == 200
