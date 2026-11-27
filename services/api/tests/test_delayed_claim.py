"""All source labs are local rehearsals. Use the normal learner APIs for scheduling and grading."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

from cloudforge import followups, fresh_claim, foundry_lab as lab, main
from cloudforge.database import initialize, write_session
from cloudforge.models import AuthSession, Enrollment, FoundryDelayedClaimCheck as Check, FoundryDelayedClaimReview as Review, User
from conftest import ORIGIN
from test_foundry_claim_coach import linked, submit
from test_foundry_claim_practice import ledger, quiz
from test_foundry_lab import base
from test_fresh_claim import check, fixtures, practice_path
from test_followups import advance, schedule as cka_schedule
from test_network_followups import offer_policy

DASHBOARD = "/v1/dashboard/scheduled-reviews"
EMPTY = dict(practice_id=None, item=None, prior_exposure=None, checks=[])


def day(offset=0):
    return (date.fromisoformat(followups.today(main.now())) + timedelta(days=offset)).isoformat()


def key(item):
    items = fixtures()
    for candidate in json.loads(fresh_claim.DELAYED_ITEMS.read_bytes()):
        items[candidate["id"]] = candidate
    return items[item["id"]]["supported"]


def source(app, client, attempt, choices):
    submit(app, client, attempt, choices)
    path = practice_path(client, attempt)
    immediate = client.post(path, json={}).raise_for_status().json()
    correct = key(immediate["item"])
    delayed = path + "/delayed-review"
    assert client.get(delayed).status_code == 404
    check(client, path, not correct, 0).raise_for_status()
    assert client.get(delayed).status_code == 404
    corrected = check(client, path, correct, 1).raise_for_status().json()
    return path, corrected, delayed


def schedule(client, target, command, revision, **kwargs):
    return client.post(target + "/schedule", json={"command":command, "revision":revision, **kwargs})


def unrelated(engine):
    rows = ledger(engine)
    rows.pop(Check.__tablename__)
    rows.pop(Review.__tablename__)
    return rows


@pytest.mark.parametrize("choices", [("extra","exact"),("exact","miss")])
def test_upgrade26_offer_explicit_schedule_due_start_resume_and_persistence(app, client, base, choices, advance):
    engine = app.state.engine
    course, _, _, attempt = linked(app, client, base)
    path, corrected, target = source(app, client, attempt, choices)
    # Real prior schema contains the immutable immediate correction and no delayed-review rows.
    old = ledger(engine)
    with engine.begin() as db:
        Check.__table__.drop(db)
        Review.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=26 WHERE id=1"))
    initialize(engine)
    initialize(engine)
    assert ledger(engine) == old
    before = ledger(engine)
    offer = client.get(target).raise_for_status().json()
    assert offer["practice"] == EMPTY and offer["id"] == corrected["practice_id"]
    assert offer["source_check_number"] == 2 and offer["suggested_date"] == day(3)
    assert corrected["item"]["claim"].rstrip(".!?") in offer["reason"] and offer["revision"] == 1
    assert client.get(DASHBOARD).json() == {"reviews":[]}
    assert client.post(target + "/start", json={}).status_code == check(client, target, True, 0).status_code == 409
    assert ledger(engine) == before
    # Keep an ordinary unfinished activity and separate full-assessment retry deadline in place.
    quiz(client, course, "check-plan")
    full_retry = client.post(attempt + "/claim-practice-coach/retry",json={"expected_resume_id":None}).raise_for_status().json()
    lesson = client.put(course+"/study-plan",json={"lesson_id":"supported-claims","revision":0,"scheduled_date":day(6)}).raise_for_status().json()
    old_rows = unrelated(engine)
    with ThreadPoolExecutor(2) as pool:
        accepted = list(pool.map(lambda _: schedule(client,target,"accept",1).raise_for_status().json(),range(2)))
    saved = accepted[0]
    assert saved == accepted[1] and saved["practice"] == EMPTY and saved["scheduled_date"] == day(3)
    assert client.post(target + "/start", json={}).status_code == 409
    plan = client.get(course + "/study-plan").json()
    assert plan["entries"] == lesson["entries"] and plan["claim_reviews"] == [{k:v for k,v in saved.items() if k!="practice"}]
    assert client.get(DASHBOARD).json()["reviews"][0]["id"] == saved["id"]
    assert not client.get(DASHBOARD).json()["reviews"][0]["available"]
    assert schedule(client,target,"reschedule",1,scheduled_date=day(1)).status_code == 409
    saved = schedule(client,target,"reschedule",saved["revision"],scheduled_date=day()).raise_for_status().json()
    with ThreadPoolExecutor(2) as pool:
        started = list(pool.map(lambda _: client.post(target+"/start",json={}).raise_for_status().json(), range(2)))
    assert started[0] == started[1]
    review = started[0]
    assignment = review["practice"]
    assert assignment["item"]["id"] != corrected["item"]["id"] and assignment["practice_id"] != corrected["practice_id"]
    assert assignment["prior_exposure"] is False and assignment["checks"] == []
    correct = key(assignment["item"])
    missed = check(client,target,not correct,0).raise_for_status().json()
    assert missed["status"] == "needs_repair" and missed["practice"]["checks"][0]["outcome"] == "incorrect"
    moved = schedule(client,target,"reschedule",missed["revision"],scheduled_date=day(1)).raise_for_status().json()
    assert not moved["available"] and moved["practice"] == missed["practice"]
    assert check(client,target,correct,1).status_code == 409
    assert client.post(target + "/start", json={}).status_code == 409
    assert client.get(target).json() == moved
    assert unrelated(engine) == old_rows
    advance(1)
    reopened = main.create_app(engine.url.render_as_string(hide_password=False),{ORIGIN})
    try:
        with TestClient(reopened) as browser:
            browser.cookies.update(client.cookies)
            browser.headers.update(client.headers)
            resumed = browser.post(target+"/start",json={}).raise_for_status().json()
            assert resumed["available"] and resumed["practice"] == missed["practice"]
            result = check(browser,target,correct,1).raise_for_status().json()
            assert result["status"] == "completed" and not result["available"]
            assert [c["outcome"] for c in result["practice"]["checks"]] == ["incorrect","correction"]
            assert check(browser,target,not correct,0).json() == result
            assert check(browser,target,correct,2).status_code == 409
            assert browser.get(path).json() == corrected
            assert browser.get(course+"/study-plan").json()["claim_reviews"][0]["status"] == "completed"
            assert browser.get(DASHBOARD).json() == {"reviews":[]}
            assert browser.get(attempt+"/claim-practice-coach").json()["retry_deadline_at"] == full_retry["retry_deadline_at"]
    finally:
        reopened.state.engine.dispose()


def test_skip_old_offer_dashboard_cka_order_and_isolation(app, client, base, advance):
    engine = app.state.engine
    course, _, _, attempt = linked(app,client,base)
    _, _, target = source(app,client,attempt,("extra","exact"))
    cka, _, _ = offer_policy(client)
    advance(4)
    historical = client.get(target).raise_for_status().json()
    assert historical["suggested_date"] == day()
    cka = cka_schedule(client,cka,scheduled_date=day(2)).raise_for_status().json()
    assert schedule(client,target,"accept",1,scheduled_date=day(-1)).status_code == 409
    booked = schedule(client,target,"accept",1,scheduled_date=day(2)).raise_for_status().json()
    entries = client.get(DASHBOARD).raise_for_status().json()["reviews"]
    assert [(e["scheduled_date"],e["id"]) for e in entries] == sorted([(day(2),booked["id"]),(day(2),cka["id"])])
    assert {e["kind"] for e in entries} == {"ai103_claim","cka_followup"}
    assert [r["id"] for r in client.get(course + "/study-plan").json()["claim_reviews"]] == [booked["id"]]
    source_plan = client.get("/v1/coach/followups").json()
    with write_session(engine) as db:
        db.add(User(id="delayed-peer",owner_slot=2,email="delayed@example.test",display_name="Peer",password_hash="unused"))
        db.flush()
        peer = Enrollment(id=str(uuid4()),owner_id="delayed-peer",vendor_id=lab.EDITION[0],certification_id=lab.EDITION[1],
                          exam_version=lab.EDITION[2],package_revision=3)
        db.add(peer)
        db.add(AuthSession(token_hash=main.token_hash("delayed-peer-session"),csrf_token="delayed-peer-csrf",
                           user_id="delayed-peer",expires_at=main.now()+600))
        db.flush()
        peer_course = "/v1/enrollments/"+peer.id
    with TestClient(app) as peer:
        assert peer.get(DASHBOARD).status_code == 401
        peer.cookies.set(main.COOKIE,"delayed-peer-session")
        peer.headers.update({"Origin":ORIGIN,"X-CSRF-Token":"delayed-peer-csrf"})
        assert peer.get(DASHBOARD).json() == {"reviews":[]}
        assert not peer.get(peer_course+"/study-plan").json().get("claim_reviews")
        for denied in (target,target.replace(course,peer_course)):
            assert peer.get(denied).status_code == 404
            assert schedule(peer,denied,"accept",1).status_code == 404
            assert peer.post(denied+"/start",json={}).status_code == check(peer,denied,False,0).status_code == 404
    skipped = schedule(client,target,"skip",booked["revision"]).raise_for_status().json()
    assert skipped["status"] == "skipped" and skipped["scheduled_date"] is None and skipped["practice"] == EMPTY
    assert schedule(client,target,"skip",booked["revision"]).json() == skipped
    assert schedule(client,target,"accept",1).status_code == 409
    assert [entry["id"] for entry in client.get(DASHBOARD).json()["reviews"]] == [cka["id"]]
    assert client.get("/v1/coach/followups").json() == source_plan


@pytest.mark.parametrize(("choices","mistake"), [(("extra","exact"),"extra_unsupported"),(("miss","exact"),"missed_supported")])
def test_scoped_shared_exposure_both_polarities_and_exhausted_pool(app, client, base, choices, mistake, monkeypatch):
    from hashlib import sha256
    course, _, _, attempt = linked(app,client,base)
    v1 = {k for k,v in fixtures().items() if v["mistake"] == mistake}
    v2 = {v["id"] for v in json.loads(fresh_claim.DELAYED_ITEMS.read_bytes()) if v["mistake"] == mistake}
    assert len(v1) == len(v2) == 2 and v1.isdisjoint(v2)
    parent_id = attempt.split("/")[-1]
    def rank(seed,item):
        return sha256(f"{seed}:{item}".encode()).digest(), item
    first_immediate = min(v1, key=lambda item:rank(parent_id,item))
    other_immediate, = v1 - {first_immediate}
    unseen = v2 | {other_immediate}
    # Pin a legal synthetic source UUID for which the delayed pool picks the other immediate item.
    # The next immediate assignment must consequently recognize prior exposure to *both* v1 IDs.
    seed = next(UUID(int=i) for i in range(1,1000)
                if min(unseen, key=lambda item:rank(UUID(int=i),item)) == other_immediate)
    seen = []
    delayed_items = []
    for index in range(5):
        with monkeypatch.context() as patch:
            if not index:
                patch.setattr(fresh_claim,"uuid4",lambda:seed)
            _, corrected, target = source(app,client,attempt,choices)
        original_item = corrected["item"]["id"]
        assert corrected["prior_exposure"] == (original_item in seen)
        seen.append(original_item)
        schedule(client,target,"accept",1,scheduled_date=day()).raise_for_status()
        delayed = client.post(target+"/start",json={}).raise_for_status().json()
        assigned = delayed["practice"]
        item = assigned["item"]["id"]
        assert assigned["prior_exposure"] == (item in seen)
        expected = min(v1 | v2, key=lambda k:(seen.count(k),*rank(delayed["id"],k)))
        assert item == expected
        seen.append(item)
        delayed_items.append(item)
        if not index:
            assert item == other_immediate
        exposed = assigned["prior_exposure"]
        if index == 4:
            assert exposed
            check(client,target,not key(assigned["item"]),0).raise_for_status()
            graded = check(client,target,key(assigned["item"]),1).raise_for_status().json()["practice"]
            assert graded["prior_exposure"] and graded["checks"][1]["outcome"] == "correction"
        else:
            first = check(client,target,key(assigned["item"]),0).raise_for_status().json()["practice"]["checks"][0]
            assert first["outcome"] == ("repeat" if exposed else "first_unassisted")
        if index < 4:
            child = client.post(attempt+"/claim-practice-coach/retry",
                                json={"expected_resume_id":None}).raise_for_status().json()["retry_attempt_id"]
            attempt = course+"/attempts/"+child
    assert other_immediate == delayed_items[0] and set(delayed_items[1:3]) == v2
    assert {key({"id":i}) for i in delayed_items[:3]} == {True, False}
