"""Synthetic timed records and actual local grading on a disposable SQLite or PostgreSQL schema."""
from concurrent.futures import ThreadPoolExecutor
import json
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, text

from cloudforge import coach, live_lab, live_practical, main, policy_practice
from cloudforge.database import SCHEMA_VERSION, initialize, write_session
from cloudforge.models import (AuthSession, CoachSession, Enrollment, ExerciseResult, FollowupReview,
                              LiveLabEvent, LiveLabRun, LivePractical, PolicyPracticeCheck, PolicyPracticeLink,
                              SchemaVersion, User)
from conftest import ORIGIN
from test_coach import post
from test_coach_scopes import start
from test_exercises import URL, canonical, save, submit
from test_followups import advance, make_offer, schedule
from test_live_lab import URL as LAB
from test_live_practical import practical_fields


def timed(engine, number, miss=None, *, hinted=False, owner=None, checked=True):
    """Write the same synthetic normalized submission on both supported databases; no terminal or cluster."""
    rid, eid = str(uuid4()), str(uuid4())
    at = 1_790_000_000 + 100 * number
    fields = practical_fields("submit", rid, miss=miss)
    with write_session(engine) as db:
        enrollment_id = owner or db.scalar(select(Enrollment.id).where(Enrollment.certification_id == "cka"))
        run = LiveLabRun(id=rid, enrollment_id=enrollment_id, number=number, revision=1, fixture_revision=1,
                         status="failed" if miss else "passed", next_stage=None, lab_type="practical",
                         created_at=at-20, resource_uids={}, create_tokens={})
        db.add(run)
        db.flush()
        exam = LivePractical(run_id=rid, adapter_id="cka-kubernetes-practical", adapter_revision=1,
                             attempt_number=number, variant="harbor" if number % 2 else "orchard",
                             started_at=at-10, deadline=at+100, hint_at=at-5 if hinted else None)
        exam.result = live_practical.result(exam, fields, eid, at) if checked else None
        if not checked:
            exam.expired_at = at
        db.add(exam)
        db.add(LiveLabEvent(id=eid, run_id=rid, ordinal=1, stage="submit", status="checked" if checked else "expired",
                            fields=fields if checked else {}, created_at=at))
    return dict(run_id=rid, event_id=eid)


def path(source):
    return f"{LAB}/{source['run_id']}/results/{source['event_id']}/policy-practice"


def linked(client, source, revision, exercise=URL):
    return client.post(exercise + "/check", json={"exercise_revision": 1, "draft_revision": revision,
                                                   "policy_practice_source": source})


def snapshot(engine):
    with engine.connect() as db:
        return {name: db.execute(select(*model.__table__.c).order_by(*model.__table__.primary_key.columns)).all()
                for name, model in (("sessions", CoachSession), ("reviews", FollowupReview), ("practicals", LivePractical),
                                    ("runs", LiveLabRun), ("events", LiveLabEvent))}


def test_accept_check_retry_and_reopen_without_advancing_any_coach(app, client):
    engine = app.state.engine
    source = timed(engine, 1, "policy", hinted=True)
    mismatched = canonical()
    mismatched["spec"]["ingress"][0].pop("from")
    original_draft = save(client, json.dumps(mismatched)).raise_for_status().json()
    first_coach = start(client, "networking-02")
    exact = post(client, first_coach, "redirect", target="original").raise_for_status().json()["session"]
    assert exact["target_id"] == coach.NETWORK
    start(client, "troubleshooting-05")
    before = snapshot(engine)
    statements = []

    def capture(conn, cursor, statement, *_):
        statements.append(statement)
    event.listen(engine, "before_cursor_execute", capture)
    try:
        view = client.get(path(source)).raise_for_status().json()
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert statements and all(sql.lstrip().upper().startswith("SELECT") for sql in statements)
    assert view["source"] == {**source, "score": 2, "total": 3, "outcome": "miss", "variant": "harbor",
                              "attempt_number": 1, "assisted": True, "prior_exposure": None}
    assert "2 of 2 healthy API listeners on TCP 8080" in view["observation"]
    assert not view["accepted"] and view["results"] == [] and view["resolving_result"] is None
    assert linked(client, source, 1).status_code == 409
    assert client.get(URL).json()["results"] == []
    with ThreadPoolExecutor(3) as pool:
        accepted = list(pool.map(lambda _: client.post(path(source), json={}).raise_for_status().json(), range(3)))
    assert accepted == [dict(view, accepted=True)] * 3
    assert client.get(URL).json()["draft"] == original_draft
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: linked(client, source, 1).raise_for_status().json(), range(2)))
    assert results[0] == results[1] and results[0]["score"] == 4
    good = save(client, json.dumps(canonical()), revision=1).raise_for_status().json()
    assert linked(client, source, 1).json() == results[0]
    passed = linked(client, source, good["revision"]).raise_for_status().json()
    assert passed["score"] == 5 and passed["label"] == "manifest checked"
    previous = client.get(path(source)).json()
    assert [r["id"] for r in previous["results"]] == [results[0]["id"], passed["id"]]
    assert [r["reused_result"] for r in previous["results"]] == [False, False]
    assert previous["resolving_result"] is None and snapshot(engine) == before
    assert client.get(URL).json()["draft"] == good
    other_app = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(other_app) as other:
            other.cookies.update(client.cookies)
            other.headers.update(client.headers)
            assert other.get(path(source)).json() == previous
            assert other.get("/v1/exercise-results/" + passed["id"]).json() == passed
            assert other.get(URL).json()["draft"] == good
    finally:
        other_app.state.engine.dispose()


def test_cached_existing_grade_explicit_attach_requires_current_draft_and_preserves_credit(client, app):
    source = timed(app.state.engine, 1, "policy")
    original_draft = save(client, json.dumps(canonical())).raise_for_status().json()
    old = submit(client, original_draft["revision"]).raise_for_status().json()
    assert client.post(path(source), json={}).json()["results"] == []
    newer = save(client, json.dumps(canonical(), indent=2), revision=1).raise_for_status().json()
    assert linked(client, source, 1).status_code == 409
    assert client.get(path(source)).json()["results"] == []
    latest = submit(client, newer["revision"]).raise_for_status().json()
    assert client.get(path(source)).json()["results"] == []  # Ordinary checks never opt into this link.
    assert linked(client, source, newer["revision"]).raise_for_status().json() == latest
    attached = client.get(path(source)).json()["results"]
    assert len(attached) == 1 and attached[0]["id"] == latest["id"] and attached[0]["reused_result"] is True
    assert not {"manifest", "instructions", "feedback", "diagnostic"}.intersection(attached[0])
    save(client, json.dumps(canonical(), indent=3), revision=2).raise_for_status()
    assert linked(client, source, 2).raise_for_status().json() == latest
    assert submit(client, 1).raise_for_status().json() == old  # Original noncontext historical retry.
    with app.state.engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(ExerciseResult)) == 2
        assert db.scalar(select(func.count()).select_from(PolicyPracticeCheck)) == 1


def test_original_resolver_agrees_with_export_after_later_miss_pass_cycle(app, client):
    engine = app.state.engine
    first = timed(engine, 1, "policy")
    timed(engine, 2, checked=False)
    first_pass = timed(engine, 3)
    next_miss = timed(engine, 4, "policy")
    next_pass = timed(engine, 5)
    for miss, resolution in ((first, first_pass), (next_miss, next_pass)):
        view = client.post(path(miss), json={}).raise_for_status().json()
        assert view["accepted"] and view["resolving_result"]["event_id"] == resolution["event_id"]
        assert view["resolving_result"]["run_id"] == resolution["run_id"]
        payload = {"miss_id": f"timed:{miss['event_id']}:policy",
                   "resolution_id": f"timed:{resolution['event_id']}:policy"}
        prepared = client.post("/v1/objectives/networking-02/evidence/export/preview", json=payload).raise_for_status()
        doc = json.loads(prepared.json()["json_text"])
        assert doc["resolution"]["provenance"]["event_id"] == view["resolving_result"]["event_id"]
    assert client.get(path(first)).json()["resolving_result"]["event_id"] == first_pass["event_id"]


def test_scope_invalid_sources_and_partial_historical_metadata(app, client):
    engine = app.state.engine
    first = timed(engine, 1, "policy")
    passed = timed(engine, 2, "volume")
    expired = timed(engine, 3, checked=False)
    with write_session(engine) as db:
        owner = db.get(LiveLabRun, first["run_id"]).enrollment_id
        db.add(User(id="other", email="other@example.test", display_name="Other", password_hash="unused", owner_slot=2))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-browser"), user_id="other", csrf_token="other-csrf",
                           expires_at=main.now()+600))
        extra = Enrollment(id=str(uuid4()), owner_id=owner, vendor_id="microsoft", certification_id="ai-103",
                           exam_version="2026-04-16", package_revision=3)
        db.add(extra)
        db.flush()
        other_enrollment = extra.id
        exam = db.get(LivePractical, first["run_id"])
        exam.result = {"requirements": exam.result["requirements"], "event_id": first["event_id"]}
        source_event = db.get(LiveLabEvent, first["event_id"])
        source_event.fields = {"worker_denied_count": "private-value", "api_listeners_verified": -8}
    foreign_course = timed(engine, 1, "policy", owner=other_enrollment)
    for invalid in (passed, expired, foreign_course, {**first, "event_id": passed["event_id"]}):
        assert client.get(path(invalid)).status_code == client.post(path(invalid), json={}).status_code == 404
        assert linked(client, invalid, 1).status_code == 404
    historical = client.get(path(first)).raise_for_status().json()
    assert all(historical["source"][key] is None for key in ("score", "total", "outcome", "prior_exposure"))
    assert "unavailable" in historical["observation"] and "private-value" not in str(historical)
    assert client.post(path(first), json={}, headers={"X-CSRF-Token":"wrong"}).status_code == 403
    client.post(path(first), json={}).raise_for_status()
    assert linked(client, first, 1, "/v1/exercises/cka-configmap-deployment").status_code == 404
    with TestClient(app) as other:
        assert other.get(path(first)).status_code == 401
        other.cookies.set(main.COOKIE, "other-browser")
        other.headers.update({"Origin": ORIGIN, "X-CSRF-Token":"other-csrf"})
        assert other.get(path(first)).status_code == other.post(path(first), json={}).status_code == 404
        assert linked(other, first, 1).status_code == 404


def test_schema21_upgrade_is_additive_and_does_not_link_prior_results(app, client):
    engine = app.state.engine
    source = timed(engine, 1, "policy", hinted=True)
    save(client, json.dumps(canonical())).raise_for_status()
    prior = submit(client, 1).raise_for_status().json()
    before = snapshot(engine)
    draft = client.get(URL).json()["draft"]
    with engine.begin() as db:
        PolicyPracticeCheck.__table__.drop(db)
        PolicyPracticeLink.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=21 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    assert snapshot(engine) == before
    assert client.get(URL).json()["draft"] == draft
    assert client.get("/v1/exercise-results/" + prior["id"]).json() == prior
    with engine.connect() as db:
        assert db.scalar(select(SchemaVersion.version)) == SCHEMA_VERSION
        assert db.scalar(select(func.count()).select_from(PolicyPracticeLink)) == 0
        assert db.scalar(select(func.count()).select_from(PolicyPracticeCheck)) == 0
    assert not client.get(path(source)).json()["accepted"]
    client.post(path(source), json={}).raise_for_status()
    assert linked(client, source, 1).raise_for_status().json() == prior

def test_due_review_and_original_policy_coach_survive_linked_manifest(app, client, advance):
    review = schedule(client, make_offer(client)).raise_for_status().json()
    advance(3)
    due = start(client, "dashboard")
    assert due["target_id"] == review["id"]
    network = start(client, "networking-02")
    post(client, network, "redirect", target="original").raise_for_status()
    manifest = save(client, json.dumps(canonical())).raise_for_status().json()
    source = timed(app.state.engine, 1, "policy")
    due_before = snapshot(app.state.engine)
    plan_before = client.get("/v1/study-plan").json()
    client.post(path(source), json={}).raise_for_status()
    assert linked(client, source, manifest["revision"]).raise_for_status().json()["score"] == 5
    assert snapshot(app.state.engine) == due_before and client.get("/v1/study-plan").json() == plan_before


def test_link_and_original_grade_commit_or_roll_back_together(app, client, monkeypatch):
    source = timed(app.state.engine, 1, "policy")
    client.post(path(source), json={}).raise_for_status()
    save(client, json.dumps(canonical())).raise_for_status()
    before = snapshot(app.state.engine)

    def interrupt(*_args, **_kwargs):
        raise live_lab.LiveLabError(409, "test_interruption", "Simulated interrupted attachment.")

    with monkeypatch.context() as patch:
        patch.setattr(policy_practice, "attach", interrupt)
        assert linked(client, source, 1).status_code == 409
    assert client.get(URL).json()["results"] == client.get(path(source)).json()["results"] == []
    assert snapshot(app.state.engine) == before
    recovered = linked(client, source, 1).raise_for_status().json()
    assert client.get(path(source)).json()["results"][0]["id"] == recovered["id"]
