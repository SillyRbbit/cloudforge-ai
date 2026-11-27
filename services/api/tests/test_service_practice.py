"""Exact Service repair links on disposable SQLite/PostgreSQL data. No cluster operations."""
from concurrent.futures import ThreadPoolExecutor
import json

from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from cloudforge import live_lab, main
from cloudforge.database import initialize, write_session
from cloudforge.models import AuthSession, LiveLabEvent, LiveLabRun, LivePractical, ServicePracticeLink, User
from conftest import ORIGIN
from test_followups import advance, make_offer, schedule
from test_coach_scopes import start
from test_live_lab import URL, answer, current, operator_success, succeeded
from test_policy_practice import timed, snapshot


def observe(engine, guided, stage, *, blocked=False):
    # SQLite exercises the bounded local verifier interface. PostgreSQL is a supported
    # account store and receives equivalent synthetic ledger rows for readback.
    if engine.dialect.name == "sqlite":
        if blocked:
            with live_lab.operator_stage(engine, guided, stage) as op:
                op.fail("prerequisites")
        else:
            operator_success(engine, guided, stage)
        return
    with write_session(engine) as db:
        row = db.get(LiveLabRun, guided)
        if blocked:
            live_lab.append(db, row, stage, "blocked", {}, "prerequisites")
        else:
            live_lab.append(db, row, stage, "verified", succeeded(stage))
            if stage == "cleanup":
                row.status = "passed" if row.next_stage == "cleanup" else "abandoned"
                row.next_stage = None
            else:
                assert row.next_stage == stage
                row.next_stage = live_lab.STAGES[live_lab.STAGES.index(stage) + 1]


def path(source):
    return f"{URL}/{source['run_id']}/results/{source['event_id']}/service-practice"


def accept(client, source, expected=None, switch=()):
    return client.post(path(source), json={"expected_service_run_id": expected, "confirmed_switch_ids": list(switch)})


def test_exact_source_duplicate_acceptance_guided_events_and_no_automatic_retry(app, client):
    engine = app.state.engine
    source = timed(engine, 1, "service", hinted=True)
    before = snapshot(engine)
    preview = client.get(path(source)).raise_for_status().json()
    assert preview["state"] == "available" and preview["observations"] == [] and preview["service_run_id"] is None
    assert preview["source"]["score"] == 2 and preview["source"]["assisted"]
    assert "0 ready endpoints" in preview["observation"] and "intended client access failed" in preview["observation"].lower()
    assert snapshot(engine) == before
    with ThreadPoolExecutor(3) as pool:
        links = list(pool.map(lambda _: accept(client, source).raise_for_status().json(), range(3)))
    assert links == [links[0]] * 3
    guided = links[0]["service_run_id"]
    assert [r["id"] for r in client.get(URL).json()["runs"]] == [guided]
    observe(engine, guided, "preflight", blocked=True)
    for stage in ("preflight", "deploy", "baseline", "fault"):
        observe(engine, guided, stage)
    answer(client, guided, "selector_mismatch").raise_for_status()
    for stage in ("repair", "recovery"):
        observe(engine, guided, stage)
    assert client.get(path(source)).json()["state"] == "cleanup"
    observe(engine, guided, "cleanup")
    complete = accept(client, source).raise_for_status().json()
    assert complete["state"] == "complete" and complete["resolving_result"] is None
    saved = current(client, guided)
    assert complete["observations"] == [{"event_id": e["id"], "stage": e["stage"], "status": e["status"]} for e in saved["events"]]
    assert saved["service_practice_sources"] == [preview["source"]]
    assert saved["events"][0]["status"] == "blocked" and saved["events"][-1]["stage"] == "cleanup"
    assert [r["id"] for r in client.get(URL + "?lab_type=practical").json()["runs"]] == [source["run_id"]]
    assert snapshot(engine)["practicals"] == before["practicals"]


def test_resume_exact_run_only_after_explicit_switch_and_preserve_unfinished_work(app, client):
    engine = app.state.engine
    source = timed(engine, 1, "service")
    preview = client.get(path(source)).raise_for_status().json()
    assert preview["unfinished"] == []
    active = client.post(URL, json={}).raise_for_status().json()["id"]
    observe(engine, active, "preflight")
    assert accept(client, source).status_code == 409
    session = client.post("/v1/coach/start", json={"scope": "networking-02"}).raise_for_status().json()["session"]["id"]
    before = snapshot(engine)
    assert accept(client, source, active).status_code == 409
    assert accept(client, source, active, ["stale"]).status_code == 409
    assert client.get(path(source)).json()["state"] == "available"
    result = accept(client, source, active, [session]).raise_for_status().json()
    assert result["state"] == "resume" and result["service_run_id"] == active
    assert result["observations"][0]["stage"] == "preflight"
    assert snapshot(engine) == before
    observe(engine, active, "cleanup")
    closed = accept(client, source).raise_for_status().json()
    assert closed["state"] == "abandoned" and closed["observations"][-1]["stage"] == "cleanup"
    newer_source = timed(engine, 3, "service")
    fresh = accept(client, newer_source, switch=[session]).raise_for_status().json()
    assert fresh["service_run_id"] != active and fresh["observations"] == []


def test_exact_pair_survives_newer_grades_restart_and_export(app, client):
    engine = app.state.engine
    source = timed(engine, 1, "service")
    guided = accept(client, source).raise_for_status().json()["service_run_id"]
    other_miss = timed(engine, 3, "service")
    assert accept(client, other_miss, guided).raise_for_status().json()["service_run_id"] == guided
    assert [r["run_id"] for r in current(client, guided)["service_practice_sources"]] == [source["run_id"], other_miss["run_id"]]
    timed(engine, 4, checked=False)
    resolution = timed(engine, 5)
    timed(engine, 6, "service")
    timed(engine, 7)
    old = client.get(path(source)).raise_for_status().json()
    assert old["resolving_result"]["event_id"] == resolution["event_id"]
    assert old["service_run_id"] == guided and old["source"]["event_id"] == source["event_id"]
    restarted = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    with TestClient(restarted) as second:
        second.cookies.update(client.cookies)
        second.headers.update(client.headers)
        assert accept(second, source).raise_for_status().json() == old
        payload = {"miss_id": f"timed:{source['event_id']}:service", "resolution_id": f"timed:{resolution['event_id']}:service"}
        response = second.post("/v1/objectives/troubleshooting-05/evidence/export/preview", json=payload).raise_for_status().json()
        exported = json.loads(response["json_text"])
        assert exported["miss"]["provenance"]["event_id"] == source["event_id"]
        assert exported["resolution"]["provenance"]["event_id"] == resolution["event_id"]
    restarted.state.engine.dispose()


def test_wrong_requirement_event_foreign_account_and_csrf(app, client):
    engine = app.state.engine
    source = timed(engine, 1, "service")
    policy = timed(engine, 2, "policy")
    expired = timed(engine, 3, checked=False)
    for invalid in [policy, expired, dict(source, event_id=policy["event_id"]), dict(source, run_id="wrong")]:
        assert client.get(path(invalid)).status_code == accept(client, invalid).status_code == 404
    assert client.post(path(source), json={"expected_service_run_id": None}, headers={"X-CSRF-Token":"wrong"}).status_code == 403
    guided = accept(client, source).raise_for_status().json()["service_run_id"]
    with write_session(engine) as db:
        db.add(User(id="other-owner", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-service-session"), csrf_token="local",
                           user_id="other-owner", expires_at=main.now()+300))
    with TestClient(app) as other:
        assert other.get(path(source)).status_code == 401
        other.cookies.set(main.COOKIE, "other-service-session")
        other.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "local"})
        assert other.get(path(source)).status_code == accept(other, source, guided).status_code == 404
        assert other.get(f"{URL}/{guided}").status_code == 404 and other.get(URL).json()["runs"] == []


def test_additive_upgrade_keeps_old_ledger_and_requires_choice(app, client):
    engine = app.state.engine
    source = timed(engine, 1, "service", hinted=True)
    active = client.post(URL, json={}).raise_for_status().json()["id"]
    before = snapshot(engine)
    with engine.begin() as connection:
        ServicePracticeLink.__table__.drop(connection)
        connection.execute(text("UPDATE schema_version SET version=28 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    assert before == snapshot(engine) and client.get(path(source)).json()["state"] == "available"
    with engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(ServicePracticeLink)) == 0
    assert accept(client, source, active).raise_for_status().json()["service_run_id"] == active


def test_due_review_priority_and_current_coach_survive_link(app, client, advance):
    engine = app.state.engine
    review = schedule(client, make_offer(client)).raise_for_status().json()
    advance(3)
    session = start(client, "dashboard")
    assert session["target_id"] == review["id"]
    source = timed(engine, 1, "service", hinted=True)
    before = snapshot(engine)
    saved_plan = client.get("/v1/study-plan").json()
    view = client.get(path(source)).raise_for_status().json()
    assert accept(client, source).status_code == 409
    switch = [work["id"] for work in view["unfinished"]]
    linked = accept(client, source, switch=switch).raise_for_status().json()
    assert linked["state"] == "resume" and linked["source"]["assisted"]
    after = snapshot(engine)
    for key in ("sessions", "reviews", "practicals", "events"):
        assert before[key] == after[key]
    assert saved_plan == client.get("/v1/study-plan").json()


def test_partial_historical_metadata_and_unknown_observations(app, client):
    engine = app.state.engine
    source = timed(engine, 1, "service")
    with write_session(engine) as db:
        exam = db.get(LivePractical, source["run_id"])
        exam.result = {"event_id": source["event_id"], "requirements": exam.result["requirements"]}
        db.get(LiveLabEvent, source["event_id"]).fields = {"ready_endpoints": -3, "client_access": "private fixture"}
    historical = accept(client, source).raise_for_status().json()
    assert all(historical["source"][key] is None for key in ("score", "total", "outcome", "prior_exposure"))
    assert "unavailable" in historical["observation"] and "private fixture" not in str(historical)
    assert current(client, historical["service_run_id"])["service_practice_sources"] == [historical["source"]]

def test_original_detail_reopens_partial_summary_with_original_grades_and_event(app, client):
    engine = app.state.engine
    source = timed(engine, 1, "service", hinted=True)
    initial = current(client, source["run_id"])
    result = initial["practical"]["result"]
    criteria = result["requirements"]
    assert result["score"] == 2 and result["total"] == 3 and result["outcome"] == "miss" and result["checked_at"]
    with write_session(engine) as db:
        db.get(LivePractical, source["run_id"]).result = {"event_id": source["event_id"], "requirements": criteria}
    accept(client, source).raise_for_status()
    restored = current(client, source["run_id"])
    summary = restored["practical"]["result"]
    assert summary == dict(event_id=source["event_id"], requirements=criteria, checked_at=None, score=None, total=None, outcome=None)
    assert restored["events"] == initial["events"] and restored["events"][0]["id"] == source["event_id"]
    assert restored["practical"]["assisted"] and restored["practical"]["state"] == "submitted"
    with engine.connect() as db:
        assert db.scalar(select(LivePractical.result).where(LivePractical.run_id == source["run_id"])) == {
            "event_id": source["event_id"], "requirements": criteria}
