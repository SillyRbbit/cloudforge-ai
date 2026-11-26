"""Rehearsal-only handoffs on both supported databases; the learner owns every selection."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from cloudforge import foundry_lab as lab, main
from cloudforge.database import initialize, write_session
from cloudforge.models import Attempt, AuthSession, Base, Enrollment, FoundryClaimPracticeLink as Link, User
from conftest import ORIGIN
from test_competency_connections import INSTALL, course_path
from test_foundry_lab import base, provision, response, start


def flagged(app, client, base, *, both=False):
    run = start(client, base).raise_for_status().json()
    provision(app.state.engine, run)
    response(app.state.engine, run, "count", answer="The depot holds two lamps.")
    response(app.state.engine, run, "restock", answer="Restock is tomorrow." if both else "Unknown.")
    path = f"{base}/{run['id']}"
    reviewed = client.post(path+"/review", json={"supported_answer":"unsupported",
                                                 "missing_answer":"unsupported" if both else "unknown"}).raise_for_status().json()
    return path, reviewed


def quiz(client, course, lesson="supported-claims"):
    return client.post(course+"/attempts", json={"lesson_id":lesson},
                       headers={"Idempotency-Key":str(uuid4())}).raise_for_status().json()


def ledger(engine):
    with engine.connect() as conn:
        return {t.name:conn.execute(select(t).order_by(*t.primary_key.columns)).all() for t in Base.metadata.sorted_tables}


def test_claim_assessment_preserves_partial_deadline_grades_and_exact_links(app, client, base):
    engine = app.state.engine
    course = base.removesuffix("/foundry-lab/attempts")
    existing = quiz(client, course)
    item = existing["questions"][0]
    saved = client.put(f"{course}/attempts/{existing['id']}/responses/{item['id']}",
                       json={"revision":0,"option_ids":[item["options"][0]["id"]]}).raise_for_status().json()
    # The saved course position now belongs to a different, unfinished assessment.
    other = quiz(client, course, "check-plan")
    path, run = flagged(app, client, base, both=True)
    count = path+"/answers/count/practice"
    restock = path+"/answers/restock/practice"
    before = ledger(engine)
    preview = client.get(count).raise_for_status().json()
    assert preview["resume_candidate_id"] == existing["id"]
    assert preview["resume_candidate_deadline_at"] == existing["deadline_at"] and preview["practice_attempt_id"] is None
    assert all(preview[key] is None for key in ("score","total","practice_status","deadline_at"))
    assert set(preview["source"]) == {"foundry_attempt_id","question_id","response_id","question","answer","document","decision",
                                      "reviewed_at","mode","evidence_label","resource_group","cleanup_state","fixture_revision",
                                      "package_revision","package_digest"}
    assert preview["source"]["answer"] == run["answers"][0]["answer"] and preview["source"]["document"] == lab.DOCUMENT
    assert ledger(engine) == before
    with ThreadPoolExecutor(2) as pool:
        opened = list(pool.map(lambda _: client.post(count,json={"expected_resume_id":existing["id"]}).raise_for_status().json(), range(2)))
    assert opened[0] == opened[1]
    first = opened[0]
    assert first["source"] == preview["source"] and first["practice_attempt_id"] == existing["id"]
    second = client.post(restock, json={"expected_resume_id":existing["id"]}).raise_for_status().json()
    assert second["practice_attempt_id"] == existing["id"] and second["source"]["question"] == lab.QUESTIONS[1]["prompt"]
    assert second["source"]["answer"] == run["answers"][1]["answer"]
    current = ledger(engine)
    assert len(current.pop(Link.__tablename__)) == 2
    before.pop(Link.__tablename__)
    assert current == before
    read = f"{course}/attempts/{existing['id']}"
    linked = client.get(read).raise_for_status().json()
    assert linked["foundry_claim_sources"] == [first["source"],second["source"]]
    assert linked["questions"] == saved["questions"] and linked["review"] is None
    assert linked["deadline_at"] == saved["deadline_at"] and linked["revision"] == saved["revision"]
    assert client.get(f"{course}/attempts/{other['id']}").json()["foundry_claim_sources"] == []
    submitted = client.post(read+"/submit",json={"revision":saved["revision"]}).raise_for_status().json()
    assert submitted["foundry_claim_sources"] == linked["foundry_claim_sources"] and submitted["status"] == "submitted"
    later = quiz(client,course)
    assert later["id"] != existing["id"] and later["foundry_claim_sources"] == []
    assert client.get(path).json() == run
    lab.record_cleanup(engine,run["id"],"rehearsal")
    reopened = main.create_app(engine.url.render_as_string(hide_password=False),{ORIGIN})
    try:
        with TestClient(reopened) as browser:
            browser.headers.update(client.headers)
            browser.cookies.update(client.cookies)
            original = browser.post(count,json={"expected_resume_id":None}).raise_for_status().json()
            assert (original["practice_attempt_id"],original["practice_status"],original["score"],original["total"]) == (
                existing["id"],"submitted",submitted["score"],2)
            assert original["source"] == {**first["source"],"cleanup_state":"verified"}
            assert browser.get(read).json()["foundry_claim_sources"][0] == original["source"]
    finally:
        reopened.state.engine.dispose()


def test_no_open_quiz_atomic_accept_stale_and_expired_boundary(app, client, base, monkeypatch):
    engine = app.state.engine
    course = base.removesuffix("/foundry-lab/attempts")
    path, _ = flagged(app,client,base,both=True)
    target = path+"/answers/count/practice"
    second = path+"/answers/restock/practice"
    preview = client.get(target).raise_for_status().json()
    assert preview["resume_candidate_id"] is None and preview["practice_attempt_id"] is None
    ordinary = quiz(client,course)
    assert client.post(target,json={"expected_resume_id":None}).status_code == 409
    assert client.get(target).json()["resume_candidate_id"] == ordinary["id"]
    client.post(f"{course}/attempts/{ordinary['id']}/submit",json={"revision":0}).raise_for_status()
    assert client.post(target,json={"expected_resume_id":ordinary["id"]}).status_code == 409
    assert client.post(target,json={}).status_code == 422
    with ThreadPoolExecutor(3) as pool:
        created = list(pool.map(lambda _: client.post(target,json={"expected_resume_id":None}).raise_for_status().json(), range(3)))
    assert created[0] == created[1] == created[2]
    active_id = created[0]["practice_attempt_id"]
    assert active_id != ordinary["id"] and client.get(second).json()["resume_candidate_id"] == active_id
    with engine.connect() as db:
        deadline = db.scalar(select(Attempt.deadline_at).where(Attempt.id==active_id))
        assert db.scalar(select(func.count()).select_from(Attempt)) == 2
    monkeypatch.setattr(main,"now",lambda:deadline)
    before = ledger(engine)
    assert client.post(second,json={"expected_resume_id":active_id}).status_code == 409
    assert client.get(second).json()["resume_candidate_id"] is None
    expired = client.get(target).raise_for_status().json()
    assert (expired["practice_attempt_id"],expired["practice_status"],expired["score"],expired["total"]) == (active_id,"expired",0,2)
    assert client.get(f"{course}/attempts/{active_id}").json()["status"] == "expired"
    assert ledger(engine) == before
    fresh = client.post(second, json={"expected_resume_id": None}).raise_for_status().json()
    assert fresh["practice_attempt_id"] != active_id
    assert client.get(target).json() == expired
    # Creating the new run leaves the elapsed quiz row and its frozen responses untouched.
    after = ledger(engine)
    assert all(saved in after["attempts"] for saved in before["attempts"])


def test_reject_nonflagged_cross_owner_and_client_supplied_evidence(app, client, base):
    engine = app.state.engine
    course = base.removesuffix("/foundry-lab/attempts")
    path, run = flagged(app,client,base)
    target = path+"/answers/count/practice"
    linked = client.post(target,json={"expected_resume_id":None}).raise_for_status().json()
    original_id = linked["practice_attempt_id"]
    assert client.post(target,json={"expected_resume_id":None,"answer":"different"}).status_code == 422
    assert client.post(target,json={"expected_resume_id":None},headers={"X-CSRF-Token":"wrong"}).status_code == 403
    assert client.get(path+"/answers/restock/practice").status_code == 404
    assert client.get(path+"/answers/other/practice").status_code == 404
    with write_session(engine) as db:
        db.add(User(id="claims-peer",owner_slot=2,email="claims-peer@example.test",display_name="peer",password_hash="unused"))
        db.flush()
        peer=Enrollment(id=str(uuid4()),owner_id="claims-peer",vendor_id=lab.EDITION[0],certification_id=lab.EDITION[1],
                        exam_version=lab.EDITION[2],package_revision=3)
        db.add(peer)
        db.add(AuthSession(token_hash=main.token_hash("claims-peer-session"),csrf_token="peer-csrf",
                           user_id="claims-peer",expires_at=main.now()+600))
        db.flush()
        peer_course="/v1/enrollments/"+peer.id
    with TestClient(app) as other:
        assert other.get(target).status_code == 401
        other.cookies.set(main.COOKIE,"claims-peer-session")
        other.headers.update({"Origin":ORIGIN,"X-CSRF-Token":"peer-csrf"})
        for inaccessible in (target,target.replace(course,peer_course),f"{course}/attempts/{original_id}",
                             f"{peer_course}/attempts/{original_id}"):
            denied=other.get(inaccessible)
            assert denied.status_code==404 and run["answers"][0]["answer"] not in denied.text
        assert other.post(target.replace(course,peer_course),json={"expected_resume_id":None}).status_code==404


def test_unfinished_r2_practice_after_explicit_upgrade(app, client, tmp_path, monkeypatch):
    engine = app.state.engine
    registry = tmp_path / "registry.sqlite3"
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(registry))
    INSTALL(registry, 2)
    course = course_path(client, "ai-103")
    old = quiz(client, course)
    assert old["pack_revision"] == 2
    updated = INSTALL(registry, 3)
    client.post(course + "/upgrade", json={"package_revision":3, "generation":updated["generation"]}).raise_for_status()
    path, _ = flagged(app, client, course + "/foundry-lab/attempts")
    target = path + "/answers/count/practice"
    before=ledger(engine)
    assert client.get(target).status_code == 409
    assert client.post(target,json={"expected_resume_id":old["id"]}).status_code==409
    assert ledger(engine)==before


def test_upgrade_23_retains_source_and_partial_assessment(app, client, base):
    engine=app.state.engine
    course=base.removesuffix("/foundry-lab/attempts")
    path,run=flagged(app,client,base)
    existing=quiz(client,course)
    before=ledger(engine)
    with engine.begin() as db:
        Link.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=23 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    assert ledger(engine)==before
    assert client.get(path).json()==run
    accepted=client.post(path+"/answers/count/practice",
                         json={"expected_resume_id":existing["id"]}).raise_for_status().json()
    assert accepted["practice_attempt_id"]==existing["id"] and accepted["deadline_at"]==existing["deadline_at"]
