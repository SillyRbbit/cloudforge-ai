"""Exercise the saved, learner-reviewed rehearsal source and the normal release-3 assessment."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, text

from cloudforge import foundry_lab as lab, main
from cloudforge.database import initialize, write_session
from cloudforge.models import Attempt, AuthSession, Enrollment, FoundryClaimPracticeRetry as Retry, User
from conftest import ORIGIN
from test_foundry_claim_practice import flagged, ledger, quiz
from test_foundry_lab import base


def linked(app, client, base, both=False):
    course = base.removesuffix("/foundry-lab/attempts")
    path, run = flagged(app, client, base, both=both)
    claim = path + "/answers/count/practice"
    practice = client.post(claim, json={"expected_resume_id": None}).raise_for_status().json()
    attempt = practice["practice_attempt_id"]
    return course, path, run, course + "/attempts/" + attempt


def submit(app, client, attempt_path, choices):
    """Select a defined combination in the private, randomized disposable form."""
    with app.state.engine.connect() as db:
        questions = db.scalar(select(Attempt.snapshot).where(Attempt.id == attempt_path.split("/")[-1]))
    revision = 0
    for item, choice in zip(questions, choices, strict=True):
        supported = set(item["correct_option_ids"])
        if choice == "extra":
            selected = [opt["id"] for opt in item["options"]]
        elif choice == "miss":
            selected = []
        elif choice == "mixed":
            selected = [opt["id"] for opt in item["options"] if opt["id"] not in supported]
        else:
            assert choice == "exact"
            selected = list(supported)
        saved = client.put(f"{attempt_path}/responses/{item['id']}",
                           json={"revision": revision, "option_ids": selected}).raise_for_status().json()
        revision = saved["revision"]
    return client.post(attempt_path + "/submit", json={"revision": revision}).raise_for_status().json()


@pytest.mark.parametrize(("choices", "outcome"), [
    (("miss", "mixed"), "extra_unsupported"),  # extra in the second scenario beats omissions in the first
    (("extra", "extra"), "extra_unsupported"),  # same priority, multiple claims and scenarios
    (("miss", "miss"), "missed_supported"),
    (("exact", "miss"), "missed_supported"),
    (("exact", "exact"), "complete"),
])
def test_exact_saved_finding_uses_both_frozen_orders_and_score(app, client, base, choices, outcome):
    _, path, original, attempt = linked(app, client, base)
    coach = attempt + "/claim-practice-coach"
    assert client.get(coach).status_code == 404
    assert client.post(coach + "/retry", json={"expected_resume_id": None}).status_code == 404
    checked = submit(app, client, attempt, choices)
    before = ledger(app.state.engine)
    view = client.get(coach).raise_for_status().json()
    assert view["outcome"] == outcome and view["score"] == checked["score"] and view["total"] == 2
    assert view["retry_attempt_id"] is None and view["resume_candidate_id"] is None
    if outcome == "complete":
        assert checked["score"] == 2 and view["finding"] is None
        assert client.post(coach + "/retry", json={"expected_resume_id": None}).status_code == 409
    else:
        selected = outcome == "extra_unsupported"
        expected = next((q, opt, decision) for q, review in zip(checked["questions"], checked["review"], strict=True)
                        for opt, decision in zip(q["options"], review["option_feedback"], strict=True)
                        if decision["selected"] == selected and decision["supported"] != selected)
        q, opt, decision = expected
        assert f'“{opt["text"].rstrip(".!?")}”' in view["action"]
        assert view["finding"] == dict(scenario_id=q["item_id"], question_id=q["id"], option_id=opt["id"],
                                       passage=q["source_passage"], claim=opt["text"], feedback=decision["explanation"])
    assert client.get(coach).json() == view
    assert client.get(path).json() == original
    assert ledger(app.state.engine) == before


def test_explicit_retry_resumes_ordinary_selection_and_deadline_and_keeps_all_sources(app, client, base):
    course, path, run, attempt = linked(app, client, base, both=True)
    parent_id = attempt.split("/")[-1]
    client.post(path + "/answers/restock/practice", json={"expected_resume_id": parent_id}).raise_for_status()
    original = submit(app, client, attempt, ("extra", "exact"))
    assert len(original["foundry_claim_sources"]) == 2
    coach = attempt + "/claim-practice-coach"
    # Preserve the later partial ordinary assessment, as well as an unrelated ongoing activity and position.
    partial = quiz(client, course)
    retry_path = course + "/attempts/" + partial["id"]
    item = partial["questions"][0]
    saved = client.put(f"{retry_path}/responses/{item['id']}",
                       json={"revision": 0, "option_ids": [item["options"][0]["id"]]}).raise_for_status().json()
    unrelated = quiz(client, course, "check-plan")
    before = ledger(app.state.engine)
    offer = client.get(coach).raise_for_status().json()
    assert offer["resume_candidate_id"] == saved["id"] and offer["resume_candidate_deadline_at"] == saved["deadline_at"]
    assert client.post(coach + "/retry", json={"expected_resume_id": None}).status_code == 409
    with ThreadPoolExecutor(3) as pool:
        retries = list(pool.map(lambda _: client.post(coach + "/retry", json={"expected_resume_id": saved["id"]})
                                .raise_for_status().json(), range(3)))
    assert retries[0] == retries[1] == retries[2]
    assert retries[0]["retry_attempt_id"] == partial["id"] and retries[0]["finding"] == offer["finding"]
    after = ledger(app.state.engine)
    assert before.pop(Retry.__tablename__) == [] and len(after.pop(Retry.__tablename__)) == 1
    assert before == after
    current = client.get(retry_path).raise_for_status().json()
    assert current["claim_retry_of"] == parent_id and current["foundry_claim_sources"] == original["foundry_claim_sources"]
    assert current["review"] is None and current["revision"] == saved["revision"] and current["questions"] == saved["questions"]
    assert current["deadline_at"] == saved["deadline_at"]
    assert client.get(f"{course}/attempts/{unrelated['id']}").json()["claim_retry_of"] is None
    assert client.get(retry_path + "/claim-practice-coach").status_code == 404
    result = client.post(retry_path + "/submit", json={"revision": saved["revision"]}).raise_for_status().json()
    assert result["status"] == "submitted" and result["score"] < 2
    retry_coach = retry_path + "/claim-practice-coach"
    second = client.post(retry_coach + "/retry", json={"expected_resume_id": None}).raise_for_status().json()
    second_path = course + "/attempts/" + second["retry_attempt_id"]
    assert client.get(second_path).json()["claim_retry_of"] == saved["id"]
    assert client.get(second_path).json()["foundry_claim_sources"] == original["foundry_claim_sources"]
    assert client.get(coach).json()["retry_attempt_id"] == saved["id"]
    assert client.get(attempt).json()["score"] == original["score"]
    assert client.get(path).json() == run
    lab.record_cleanup(app.state.engine, run["id"], "rehearsal")
    replay = client.post(coach + "/retry", json={"expected_resume_id": None}).raise_for_status().json()
    assert replay["retry_attempt_id"] == saved["id"] and replay["retry_status"] == "submitted"
    assert all(ref["cleanup_state"] == "verified" for ref in client.get(second_path).json()["foundry_claim_sources"])


def test_older_source_stale_expired_and_separately_linked_quiz(app, client, base, monkeypatch):
    course, path, _, attempt = linked(app, client, base, both=True)
    parent = submit(app, client, attempt, ("exact", "extra"))
    coach = attempt + "/claim-practice-coach"
    before = client.get(coach).raise_for_status().json()
    # An older result must not appropriate the separately accepted second flag's own practice.
    second = client.post(path + "/answers/restock/practice", json={"expected_resume_id":None}).raise_for_status().json()
    second_id = second["practice_attempt_id"]
    second_path = course + "/attempts/" + second_id
    blocked = client.get(coach).raise_for_status().json()
    assert blocked["retry_blocked_reason"] and blocked["finding"] == before["finding"]
    assert client.post(coach + "/retry", json={"expected_resume_id":second_id}).status_code == 409
    client.post(second_path + "/submit", json={"revision":0}).raise_for_status()
    # The two source results compete for the same existing ordinary quiz. Only one can take it.
    ordinary = quiz(client, course)
    new_coach = second_path + "/claim-practice-coach"
    assert client.get(new_coach).json()["resume_candidate_id"] == ordinary["id"]
    assert client.get(coach).json()["resume_candidate_id"] == ordinary["id"]
    accepted = client.post(new_coach + "/retry", json={"expected_resume_id":ordinary["id"]}).raise_for_status().json()
    assert accepted["retry_attempt_id"] == ordinary["id"]
    assert client.post(coach + "/retry", json={"expected_resume_id":ordinary["id"]}).status_code == 409
    with app.state.engine.connect() as db:
        deadline = db.scalar(select(Attempt.deadline_at).where(Attempt.id == ordinary["id"]))
    monkeypatch.setattr(main, "now", lambda: deadline)
    assert client.get(new_coach).json()["retry_status"] == "expired"
    assert client.get(course + "/attempts/" + ordinary["id"] + "/claim-practice-coach").status_code == 404
    assert client.post(coach + "/retry", json={"expected_resume_id":ordinary["id"]}).status_code == 409
    assert client.get(coach).json()["resume_candidate_id"] is None
    with ThreadPoolExecutor(2) as pool:
        created = list(pool.map(lambda _: client.post(coach + "/retry", json={"expected_resume_id":None})
                                .raise_for_status().json(),range(2)))
    assert created[0] == created[1] and created[0]["retry_attempt_id"] not in (ordinary["id"], parent["id"])
    assert client.get(attempt).json()["submitted_at"] == parent["submitted_at"]
    assert client.get(course + "/attempts/" + ordinary["id"]).json()["deadline_at"] == ordinary["deadline_at"]


def test_scope_privacy_migration_and_readback(app, client, base, monkeypatch):
    engine = app.state.engine
    course, _, _, attempt = linked(app, client, base)
    result = submit(app, client, attempt, ("miss", "exact"))
    coach = attempt + "/claim-practice-coach"
    snapshot = ledger(engine)
    with engine.begin() as conn:
        Retry.__table__.drop(conn)
        conn.execute(text("UPDATE schema_version SET version=24 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    assert ledger(engine) == snapshot
    ordinary = quiz(client, course)
    ordinary_path = course + "/attempts/" + ordinary["id"]
    client.post(ordinary_path + "/submit", json={"revision":0}).raise_for_status()
    assert client.get(ordinary_path + "/claim-practice-coach").status_code == 404
    with write_session(engine) as db:
        db.add(User(id="claim-coach-peer",owner_slot=2,email="coach-peer@example.test",display_name="Peer",password_hash="unused"))
        db.flush()
        peer = Enrollment(id=str(uuid4()),owner_id="claim-coach-peer",vendor_id=lab.EDITION[0],certification_id=lab.EDITION[1],
                          exam_version=lab.EDITION[2],package_revision=3)
        db.add(peer)
        db.add(AuthSession(token_hash=main.token_hash("claims-peer"),csrf_token="peer-csrf",
                           user_id="claim-coach-peer",expires_at=main.now()+600))
        db.flush()
        peer_course = "/v1/enrollments/" + peer.id
    with TestClient(app) as other:
        assert other.get(coach).status_code == 401
        other.cookies.set(main.COOKIE,"claims-peer")
        other.headers.update({"Origin":ORIGIN,"X-CSRF-Token":"peer-csrf"})
        for url in (coach, coach.replace(course, peer_course)):
            denied = other.get(url)
            assert denied.status_code == 404 and result["questions"][0]["source_passage"] not in denied.text
            assert other.post(url + "/retry", json={"expected_resume_id":None}).status_code == 404
    assert client.post(coach + "/retry", json={"expected_resume_id":None},headers={"X-CSRF-Token":"bad"}).status_code == 403
    with monkeypatch.context() as missing:
        missing.setenv("CLOUDFORGE_PACKAGE_REGISTRY","/dev/null/registry.sqlite")
        offline = client.get(coach).raise_for_status().json()
        assert offline["finding"]["passage"] and offline["retry_blocked_reason"]
