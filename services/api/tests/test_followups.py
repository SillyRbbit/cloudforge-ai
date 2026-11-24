"""Check scheduling, exact review attribution and freshness through the account API."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from cloudforge import coach, followups, main
from cloudforge.database import initialize
from cloudforge.models import FollowupReview
from conftest import PASSWORD, anonymous_client
from test_coach import check, post, quiz, start

URL = "/v1/coach/followups"


def schedule(client, review, command="accept", **options):
    return client.post(URL + "/" + review["id"], json={"command": command, "revision": review["revision"], **options})


def read(client, review):
    return client.get(URL + "/" + review["id"]).raise_for_status().json()


def make_offer(client, new_owner=True):
    if new_owner:
        quiz(client, 5)
    check(client, coach.SECRET, passing=False, note="# " + str(uuid4()))
    repair = start(client)
    assert repair["action"] == "repair"
    post(client, repair, "hint").raise_for_status()
    result = check(client, coach.SECRET, note="# " + str(uuid4()))
    review = client.get(URL + "/" + result["id"]).raise_for_status().json()
    assert review["status"] == "offered" and "6/6" in review["reason"] and "coach hint" in review["reason"]
    return review


@pytest.fixture
def advance(monkeypatch, client):
    start_at = main.now()
    def plus(days):
        monkeypatch.setattr(main, "now", lambda: start_at + days * 86400)
        session = client.get("/v1/auth/session").raise_for_status().json()
        if not session["user"]:
            client.headers["X-CSRF-Token"] = session["csrf_token"]
            signed = client.post("/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}).raise_for_status().json()
            client.headers["X-CSRF-Token"] = signed["csrf_token"]
    plus(0)
    return plus


def test_offer_schedule_reschedule_and_skip_are_independent_of_plan(client, advance):
    assert client.get(URL).json() == {"reviews": []}
    client.put("/v1/study-plan", json={"weekly_minutes": 90, "start_date": str(date.today()), "revision": None}).raise_for_status()
    review = make_offer(client)
    plan = client.get("/v1/study-plan").json()
    expected = date.fromtimestamp(main.now()) + timedelta(days=3)
    assert review["suggested_date"] == str(expected)
    with ThreadPoolExecutor(max_workers=2) as pool:
        repeated = list(pool.map(lambda _: schedule(client, review).raise_for_status().json(), range(2)))
    scheduled = repeated[0]
    assert repeated[1] == scheduled
    assert client.get(URL).json()["reviews"] == [scheduled]
    assert not scheduled["available"]
    assert client.get("/v1/exercises/" + scheduled["exercise_id"]).status_code == 409
    assert client.get("/v1/exercises/" + followups.TEMPLATE).status_code == 404
    moved = schedule(client, scheduled, "reschedule", scheduled_date=str(expected + timedelta(days=1))).raise_for_status().json()
    assert moved["id"] == review["id"]
    assert schedule(client, scheduled, "reschedule", scheduled_date=str(expected)).status_code == 409
    advance(5)
    assert schedule(client, review).raise_for_status().json()["scheduled_date"] == moved["scheduled_date"]
    skipped = schedule(client, moved, "skip").raise_for_status().json()
    assert skipped["status"] == "skipped" and not skipped["available"]
    assert schedule(client, moved, "skip").json() == skipped
    assert client.get("/v1/study-plan").json() == plan


@pytest.mark.parametrize("first_miss", [False, True])
def test_due_review_scores_exact_workspace_reopens_results_and_replays_check(client, advance, first_miss):
    review = make_offer(client)
    schedule(client, review).raise_for_status()
    assert client.get("/v1/study-plan").json()["plan"] is None
    advance(3)
    assert read(client, review)["available"]
    assert client.get("/v1/exercises/" + review["exercise_id"]).json()["results"] == []
    first = check(client, review["exercise_id"], passing=not first_miss)
    if first_miss:
        missed = read(client, review)
        assert missed["status"] == "needs_repair" and missed["first_result_id"] == first["id"]
        assert "key" in missed["recommendation"]
        assert schedule(client, missed, "reschedule", scheduled_date=missed["scheduled_date"]).status_code == 409
        passed = check(client, review["exercise_id"])
    else:
        passed = first
    finished = read(client, review)
    assert finished["outcome"] == ("after_repair" if first_miss else "first_unassisted")
    assert finished["status"] == "completed" and finished["first_result_id"] == first["id"]
    assert finished["last_result_id"] == passed["id"] and finished["recommendation"] is None
    assert client.get("/v1/exercise-results/" + first["id"]).json() == first
    path = "/v1/exercises/" + review["exercise_id"]
    revision = client.get(path).raise_for_status().json()["draft"]["revision"]
    assert client.post(path + "/check", json={"exercise_revision": 1, "draft_revision": revision}).json() == passed
    assert client.put(path + "/draft", json={"exercise_revision": 1, "revision": revision, "manifest": "# edit"}).status_code == 409


def test_opening_other_review_without_grading_disqualifies_later_review(client, advance):
    first = make_offer(client)
    second = make_offer(client, new_owner=False)
    for review in (first, second):
        schedule(client, review).raise_for_status()
    advance(3)
    assert client.get("/v1/exercises/" + first["exercise_id"]).raise_for_status().json()["draft"] is None
    assert check(client, second["exercise_id"])["score"] == 6
    assert read(client, second)["outcome"] == "practice_pass"
    assert client.get("/v1/exercises/" + first["exercise_id"]).json()["results"] == []


@pytest.mark.parametrize("reschedule", [False, True])
def test_same_day_or_early_exposure_is_practice_only(client, advance, reschedule):
    review = make_offer(client)
    scheduled = schedule(client, review, scheduled_date=str(date.fromtimestamp(main.now()))).raise_for_status().json()
    path = "/v1/exercises/" + review["exercise_id"]
    client.get(path).raise_for_status()
    if reschedule:
        schedule(client, scheduled, "reschedule", scheduled_date=review["suggested_date"]).raise_for_status()
        advance(3)
    assert check(client, review["exercise_id"])["score"] == 6
    assert read(client, review)["outcome"] == "practice_pass"


def test_upgrade_from_schema_four_restores_eligible_offers(client, app):
    offer = make_offer(client)
    with app.state.engine.begin() as conn:
        FollowupReview.__table__.drop(conn)
        conn.execute(text("UPDATE schema_version SET version = 4 WHERE id = 1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    assert client.get(URL).json() == {"reviews": [offer]}


def test_followups_require_identity_and_csrf(client, app):
    with anonymous_client(app) as anon:
        assert anon.get(URL).status_code == 401
    review = make_offer(client)
    assert client.get(URL + "/" + str(uuid4())).status_code == 404
    assert client.post(URL + "/" + review["id"], json={"command": "accept", "revision": 1},
                       headers={"X-CSRF-Token": "bad"}).status_code == 403
    assert schedule(client, review, scheduled_date="2026-02-30").status_code == 422
    assert schedule(client, review, scheduled_date="2000-10-21").status_code == 409
    assert read(client, review)["status"] == "offered"
