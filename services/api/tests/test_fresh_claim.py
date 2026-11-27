"""Test the exact saved coaching finding. All source lab evidence is synthetic rehearsal data."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, text

from cloudforge import fresh_claim, foundry_lab as lab, main
from cloudforge.database import initialize, write_session
from cloudforge.models import FoundryDelayedClaimCheck, FoundryDelayedClaimReview, AuthSession, Enrollment, FoundryFreshClaimCheck as Check, FoundryFreshClaimPractice as Practice, User
from conftest import ORIGIN
from test_foundry_claim_coach import linked, submit
from test_foundry_claim_practice import ledger, quiz
from test_foundry_lab import base


def practice_path(client, attempt_path):
    coach = attempt_path + "/claim-practice-coach"
    finding = client.get(coach).raise_for_status().json()["finding"]
    return f"{coach}/claims/{finding['question_id']}/{finding['option_id']}/fresh-practice"


def check(client, path, answer, expected):
    return client.post(path + "/checks", json={"answer": answer, "expected_checks": expected})


def fixtures():
    return {item["id"]:item for item in json.loads(fresh_claim.ITEMS.read_bytes())}


def before_practice(engine):
    rows = ledger(engine)
    rows.pop(Check.__tablename__)
    rows.pop(Practice.__tablename__)
    return rows


@pytest.mark.parametrize(("selections", "mistake"), [
    (("extra", "miss"), "extra_unsupported"),
    (("miss", "exact"), "missed_supported")
])
def test_start_check_history_privacy_concurrency_and_restart(app, client, base, selections, mistake, monkeypatch):
    engine = app.state.engine
    course, _, _, attempt = linked(app, client, base)
    submitted = submit(app, client, attempt, selections)
    # Preserve a later unrelated assessment, position, and existing linked retry activity.
    unrelated = quiz(client, course, "check-plan")
    retry = client.post(attempt + "/claim-practice-coach/retry", json={"expected_resume_id": None}).raise_for_status().json()
    path = practice_path(client, attempt)
    before = ledger(engine)
    assert client.get(path).json() == {"practice_id": None, "item": None, "prior_exposure": None, "checks": []}
    assert check(client, path, False, 0).status_code == 409
    assert ledger(engine) == before
    others = before_practice(engine)
    with ThreadPoolExecutor(2) as pool:
        started = list(pool.map(lambda _: client.post(path, json={}).raise_for_status().json(), range(2)))
    assert started[0] == started[1] and started[0]["practice_id"] and started[0]["checks"] == []
    assert started[0]["prior_exposure"] is False
    item = started[0]["item"]
    material = fixtures()
    expected = min((k for k, f in material.items() if f["mistake"] == mistake),
                   key=lambda k: (sha256(f"{submitted['id']}:{k}".encode()).digest(), k))
    assert item["id"] == expected
    private = material[expected]
    assert item == {k: private[k] for k in ("id", "revision", "passage", "claim")}
    assert private["explanation"] not in client.get(path).text
    # Replace the file after assignment: saved answers, grading and feedback come from the original snapshot.
    monkeypatch.setattr(fresh_claim, "ITEMS", fresh_claim.ITEMS.with_name("unavailable.json"))
    key = private["supported"]
    with ThreadPoolExecutor(2) as pool:
        wrong = list(pool.map(lambda _: check(client, path, not key, 0).raise_for_status().json(), range(2)))
    assert wrong[0] == wrong[1]
    first = {"number": 1, "answer": not key, "correct": False, "outcome":"incorrect", "explanation":private["explanation"]}
    assert wrong[0]["checks"] == [first]
    assert check(client, path, key, 0).status_code == 409
    assert check(client, path, key, 2).status_code == 409
    assert check(client, path, "true", 1).status_code == 422
    assert check(client, path, key, True).status_code == 422
    fixed = check(client, path, key, 1).raise_for_status().json()
    assert fixed["checks"] == [first, {"number":2,"answer":key,"correct":True,"outcome":"correction",
                                      "explanation":private["explanation"]}]
    assert check(client, path, not key, 0).json() == fixed  # delayed first click after recovery
    assert check(client, path, key, 1).json() == fixed
    assert check(client, path, key, 2).status_code == 409
    assert before_practice(engine) == others
    reopened = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(reopened) as browser:
            browser.cookies.update(client.cookies)
            browser.headers.update(client.headers)
            assert browser.get(path).json() == fixed
            assert browser.post(path, json={}).json() == fixed
            assert browser.get(attempt).json()["score"] == submitted["score"]
            assert browser.get(course + "/attempts/" + unrelated["id"]).json()["status"] == "in_progress"
            assert browser.get(attempt + "/claim-practice-coach").json()["retry_attempt_id"] == retry["retry_attempt_id"]
    finally:
        reopened.state.engine.dispose()


def test_exposure_means_assignment_not_check_and_preserves_repeats_and_corrections(app, client, base, tmp_path, monkeypatch):
    course, _, _, attempt = linked(app, client, base)
    material = fixtures()
    assignments = []
    # Every linked retry has a new immutable source. Leave the first transfer item ungraded.
    for index in range(4):
        if index == 2:
            # Simulate a later reviewed wording revision in this disposable process.
            updated = [{**item, "revision": 2, "claim": "Consider the claim: " + item["claim"]}
                       for item in material.values()]
            new_file = tmp_path / "synthetic-v2.json"
            new_file.write_text(json.dumps(updated))
            monkeypatch.setattr(fresh_claim, "ITEMS", new_file)
            monkeypatch.setattr(fresh_claim, "ITEMS_DIGEST", sha256(new_file.read_bytes()).hexdigest())
        submit(app, client, attempt, ("miss", "exact"))
        path = practice_path(client, attempt)
        state = client.post(path, json={}).raise_for_status().json()
        assert state["item"]["revision"] == (1 if index < 2 else 2)
        current = state["item"]["id"]
        assert state["prior_exposure"] == (current in assignments)
        assignments.append(current)
        correct = material[current]["supported"]
        if index == 1:
            assert check(client, path, correct, 0).json()["checks"][0]["outcome"] == "first_unassisted"
        elif index == 2:
            assert check(client, path, correct, 0).json()["checks"][0]["outcome"] == "repeat"
        elif index == 3:
            check(client, path, not correct, 0).raise_for_status()
            fixed = check(client, path, correct, 1).raise_for_status().json()
            assert fixed["prior_exposure"] is True and fixed["checks"][1]["outcome"] == "correction"
        if index < 3:
            child = client.post(attempt + "/claim-practice-coach/retry",
                                json={"expected_resume_id": None}).raise_for_status().json()["retry_attempt_id"]
            attempt = course + "/attempts/" + child
    assert len(set(assignments[:2])) == 2 and sorted(assignments[:2]) == sorted(assignments[2:])


def test_source_guards_isolation_and_damaged_fixture(app, client, base, tmp_path, monkeypatch):
    course, _, _, attempt = linked(app, client, base)
    checked = submit(app, client, attempt, ("exact", "miss"))
    path = practice_path(client, attempt)
    assert client.post(path, json={"grading_key":True}).status_code == 422
    assert client.post(path, json={}, headers={"X-CSRF-Token": "invalid"}).status_code == 403
    question = checked["questions"][0]  # correctly answered scenario, unrelated to the saved finding
    invalid = f"{attempt}/claim-practice-coach/claims/{question['id']}/{question['options'][0]['id']}/fresh-practice"
    assert client.get(invalid).status_code == client.post(invalid, json={}).status_code == 404
    filtered_scope = path.replace(course, "/v1/enrollments/" + client.get("/v1/auth/session").json()["user"]["id"])
    assert client.get(filtered_scope).status_code == 404
    ordinary = quiz(client, course)
    quiz_path = course + "/attempts/" + ordinary["id"]
    unsupported_source = path.replace(attempt, quiz_path)
    assert client.get(unsupported_source).status_code == 404
    submit(app, client, quiz_path, ("miss", "exact"))
    assert client.post(unsupported_source, json={}).status_code == 404
    with write_session(app.state.engine) as db:
        db.add(User(id="fresh-peer", owner_slot=2, email="fresh-peer@example.test", display_name="Peer", password_hash="unused"))
        db.flush()
        peer = Enrollment(id=str(uuid4()), owner_id="fresh-peer", vendor_id=lab.EDITION[0], certification_id=lab.EDITION[1],
                          exam_version=lab.EDITION[2], package_revision=3)
        db.add(peer)
        db.add(AuthSession(token_hash=main.token_hash("fresh-peer-session"), csrf_token="fresh-peer-csrf", user_id="fresh-peer",
                           expires_at=main.now()+600))
        db.flush()
        peer_course = "/v1/enrollments/" + peer.id
    with TestClient(app) as other:
        assert other.get(path).status_code == 401
        other.cookies.set(main.COOKIE, "fresh-peer-session")
        other.headers.update({"Origin":ORIGIN, "X-CSRF-Token":"fresh-peer-csrf"})
        for inaccessible in (path, path.replace(course, peer_course)):
            assert other.get(inaccessible).status_code == 404
            assert other.post(inaccessible, json={}).status_code == 404
            assert check(other, inaccessible, True, 0).status_code == 404
    broken = tmp_path / "unreviewed.json"
    broken.write_text("[]")
    monkeypatch.setattr(fresh_claim, "ITEMS", broken)
    before = ledger(app.state.engine)
    assert client.post(path, json={}).status_code == 409
    assert ledger(app.state.engine) == before


def test_schema25_migration_preserves_preexisting_results_and_links(app, client, base):
    engine = app.state.engine
    _, _, _, attempt = linked(app, client, base)
    submit(app, client, attempt, ("extra", "exact"))
    path = practice_path(client, attempt)
    before = ledger(engine)
    with engine.begin() as db:
        FoundryDelayedClaimCheck.__table__.drop(db)
        FoundryDelayedClaimReview.__table__.drop(db)
        Check.__table__.drop(db)
        Practice.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=25 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    assert ledger(engine) == before
    assert client.post(path, json={}).raise_for_status().json()["checks"] == []
