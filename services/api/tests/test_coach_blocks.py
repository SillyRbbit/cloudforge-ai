"""Dashboard bookings through the owner API, with independent capacity and migration checks."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from cloudforge import coach, coach_blocks, main
from cloudforge.catalog import LESSONS
from cloudforge.database import initialize, write_session
from cloudforge.models import AuthSession, User
from conftest import ORIGIN, anonymous_client
from test_coach import post
from test_coach_scopes import policy, saved, start
from test_followups import advance, schedule
from test_network_followups import offer_policy

BLOCKS = "/v1/coach/blocks"
PLAN = "/v1/study-plan"


def plan(client, weekly=60, days_ago=None):
    # The booking tests require a free current week, regardless of catalog size.
    if days_ago is None:
        days_ago = 7 * (len(LESSONS) + 1)
    day = date.fromtimestamp(main.now()) - timedelta(days=days_ago)
    return client.put(PLAN, json={"revision": None, "weekly_minutes": weekly, "start_date": str(day)}).raise_for_status().json()["plan"]


def proposal(client, session):
    return client.get(BLOCKS + "/proposal", params={"session_id": session["id"]}).raise_for_status().json()


def booking(offer, day=None):
    return {"session_id": offer["session_id"], "decision_key": offer["decision_key"],
            "scheduled_date": day or offer["suggested_date"]}


def test_capacity_includes_whole_plan_weeks_even_days_outside_the_horizon():
    start = "2026-11-23"
    entries = [{"scheduled_date": "2026-11-23", "estimated_minutes": 16},
               {"scheduled_date": "2026-11-27", "estimated_minutes": 10},
               {"scheduled_date": "2026-11-30", "estimated_minutes": 24, "completed": True},
               {"scheduled_date": "2026-12-01", "estimated_minutes": 20, "skipped": True}]
    # Three reservations in the first week leave fewer than 15 minutes. The
    # second has another lesson outside the seven-day horizon that still counts.
    extra = [{"scheduled_date": "2026-11-28", "estimated_minutes": 15}]
    entries.append({"scheduled_date": "2026-12-06", "estimated_minutes": 30})
    dates, reason = coach_blocks.available_dates({"weekly_minutes": 50, "start_date": start, "entries": entries},
                                                extra, "2026-11-27")
    assert list(dates) == ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]
    assert "20 of your 50" in reason


def test_missing_plan_full_week_and_unavailable_alternate_leave_calendar_unchanged(client):
    session = start(client, coach.DASHBOARD)
    offer = proposal(client, session)
    assert offer["plan_required"] and offer["suggested_date"] is None and "Create a study plan" in offer["date_reason"]
    before = plan(client, weekly=30, days_ago=0)
    offer = proposal(client, session)
    assert not offer["plan_required"] and offer["available_dates"] == [] and "No open date" in offer["date_reason"]
    assert client.post(BLOCKS, json=booking(offer, str(date.today()))).status_code == 409
    assert client.get(BLOCKS).json() == {"blocks": []}
    assert client.get(PLAN).json()["plan"] == before
    scoped = start(client, coach.NETWORKING)
    assert client.get(BLOCKS + "/proposal", params={"session_id": scoped["id"]}).status_code == 404


def test_duplicate_accept_reserved_dates_regeneration_and_finish(client, app):
    original = plan(client)
    session = start(client, coach.DASHBOARD)
    offer = proposal(client, session)
    assert len(offer["available_dates"]) == 7 and offer["suggested_date"] == str(date.today())
    chosen = offer["available_dates"][2]
    assert chosen in offer["date_reasons"][chosen]
    with ThreadPoolExecutor(max_workers=2) as pool:
        repeated = list(pool.map(lambda _: client.post(BLOCKS, json=booking(offer, chosen)).raise_for_status().json(), range(2)))
    block = repeated[0]
    assert repeated[1] == block and block["date_reason"] == offer["date_reasons"][chosen]
    assert proposal(client, session)["block"] == block
    assert client.get(BLOCKS).json() == {"blocks": [block]}
    assert client.post(BLOCKS, json=booking(offer, offer["available_dates"][1])).status_code == 409
    after = client.get(PLAN).json()["plan"]
    assert after["entries"] == original["entries"] and after["remaining_minutes"] == original["remaining_minutes"] + 15
    moved = client.put(PLAN, json={"revision": after["revision"], "start_date": str(date.today()), "weekly_minutes": 600}).raise_for_status().json()["plan"]
    assert chosen not in [item["scheduled_date"] for item in moved["entries"]]
    path = BLOCKS + "/" + block["id"]
    ended = client.post(path + "/finish", json={"revision": block["revision"]}).raise_for_status().json()
    assert ended["status"] == "finished" and ended["activity"] == block["activity"]
    assert client.post(path + "/finish", json={"revision": block["revision"]}).json() == ended
    assert client.get(PLAN).json()["plan"]["remaining_minutes"] == moved["remaining_minutes"] - 15
    assert client.get(BLOCKS + "/" + str(uuid4())).status_code == 404
    with anonymous_client(app) as signed_out:
        assert signed_out.get(path).status_code == 401
        assert signed_out.get(BLOCKS).status_code == 401


@pytest.mark.parametrize("already_started", [False, True])
def test_quiz_resumes_exact_attempt_after_submission_another_attempt_and_restart(client, app, already_started):
    plan(client)
    session = start(client, coach.DASHBOARD)
    def new_quiz():
        return client.post("/v1/attempts", json={"lesson_id": session["target_id"]},
                           headers={"Idempotency-Key": str(uuid4())}).raise_for_status().json()
    started = new_quiz() if already_started else None
    offer = proposal(client, session)
    block = client.post(BLOCKS, json=booking(offer)).raise_for_status().json()
    assert block["attempt_id"] == (started["id"] if started else None)
    path = BLOCKS + "/" + block["id"]
    assert client.post(path + "/attempt", json={"revision": block["revision"] + 1}).status_code == 409
    quiz = client.post(path + "/attempt", json={"revision": block["revision"]}).raise_for_status().json()
    if started:
        assert started["id"] == quiz["id"]
    closed = client.post("/v1/attempts/" + quiz["id"] + "/submit", json={}).raise_for_status().json()
    assert new_quiz()["id"] != quiz["id"]
    rebuilt = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(rebuilt) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert viewer.get(path).json()["activity"] == block["activity"]
            replay = viewer.post(path + "/attempt", json={}).raise_for_status().json()
            assert (replay["id"], replay["status"], replay["review"]) == (closed["id"], closed["status"], closed["review"])
    finally:
        rebuilt.state.engine.dispose()


def test_block_candidate_uses_new_miss_without_changing_existing_dashboard_or_date(client):
    plan(client)
    held = start(client, coach.DASHBOARD)
    offer = proposal(client, held)
    block = client.post(BLOCKS, json=booking(offer)).raise_for_status().json()
    miss = policy(client, False)
    path = BLOCKS + "/" + block["id"]
    current = client.get(path).raise_for_status().json()
    assert current["candidate"]["target_id"] == coach.NETWORK and current["candidate"]["action"] == "repair"
    assert current["candidate"]["evidence"][0]["result_id"] == miss["id"]
    assert current["activity"] == block["activity"] and len(client.get(BLOCKS).json()["blocks"]) == 1
    assert client.post(path + "/switch", json={"revision": 1, "decision_key": "0"*64}).status_code == 409
    switched = client.post(path + "/switch", json={"revision": current["revision"],
                                                  "decision_key": current["candidate_key"]}).raise_for_status().json()
    assert switched["activity"] == current["candidate"] and switched["scheduled_date"] == block["scheduled_date"]
    assert switched["id"] == block["id"] and switched["candidate"] is None
    assert saved(client, session_id=held["id"])["target_id"] == held["target_id"]


def test_due_review_keeps_its_date_and_precedes_newer_miss_in_booked_block(client, advance):
    plan(client)
    review, _, _ = offer_policy(client)
    scheduled = schedule(client, review).raise_for_status().json()
    session = start(client, coach.DASHBOARD)
    offer = proposal(client, session)
    assert scheduled["scheduled_date"] not in offer["available_dates"] and "45 of your 60" in offer["date_reason"]
    block = client.post(BLOCKS, json=booking(offer)).raise_for_status().json()
    policy(client, False)
    advance(3)
    path = BLOCKS + "/" + block["id"]
    current = client.get(path).raise_for_status().json()
    assert current["activity"] == block["activity"] and current["candidate"]["action"] == "followup"
    assert current["candidate"]["target_id"] == scheduled["id"]
    assert client.post(path + "/switch", json={"revision": current["revision"],
                                              "decision_key": current["candidate_key"]}).status_code == 409
    assert client.get("/v1/coach/followups/" + scheduled["id"]).json()["scheduled_date"] == scheduled["scheduled_date"]
    assert client.get(BLOCKS + "/proposal", params={"session_id": session["id"]}).status_code == 409
    active = saved(client, session_id=session["id"])
    deferred = post(client, active, "defer_review", review_id=scheduled["id"]).raise_for_status().json()["session"]
    assert client.get(path).json()["candidate"]["action"] == "repair"
    post(client, deferred, "end").raise_for_status()
    assert client.get(path).json()["candidate"]["target_id"] == scheduled["id"]


def test_version_eight_upgrade_preserves_plan_and_existing_coach_decision(client, app):
    entries = plan(client)
    session = start(client, coach.DASHBOARD)
    with app.state.engine.begin() as db:
        db.execute(text("DROP TABLE coach_blocks"))
        db.execute(text("UPDATE schema_version SET version=8 WHERE id=1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    assert "coach_blocks" in inspect(app.state.engine).get_table_names()
    assert client.get(PLAN).json()["plan"] == entries
    assert saved(client, session_id=session["id"]) == session
    assert client.get(BLOCKS).json() == {"blocks": []}


def test_accept_rechecks_occupancy_after_preview_and_rejects_another_owners_access(client, app):
    existing = plan(client)
    held = start(client, coach.DASHBOARD)
    offer = proposal(client, held)
    request = booking(offer)
    moved = client.patch(PLAN + "/entries/" + existing["entries"][0]["id"], json={
        "scheduled_date": request["scheduled_date"], "revision": existing["revision"],
    }).raise_for_status().json()["plan"]
    assert client.post(BLOCKS, json=request).status_code == 409
    assert client.get(PLAN).json()["plan"] == moved
    offer = proposal(client, held)
    block = client.post(BLOCKS, json=booking(offer)).raise_for_status().json()
    path = BLOCKS + "/" + block["id"]
    with write_session(app.state.engine) as db:
        db.add(User(id="other", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-block-cookie"), csrf_token="other-csrf",
                           user_id="other", expires_at=main.now()+300))
    with TestClient(app) as other:
        other.cookies.set(main.COOKIE, "other-block-cookie")
        other.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "other-csrf"})
        assert other.get(BLOCKS).json()["blocks"] == []
        assert other.get(path).status_code == 404
        assert other.get(BLOCKS + "/proposal", params={"session_id": held["id"]}).status_code == 404
        assert other.post(BLOCKS, json=booking(offer)).status_code == 404
        assert other.post(path + "/switch", json={"revision": 1, "decision_key": offer["decision_key"]}).status_code == 404
        assert other.post(path + "/finish", json={"revision": 1}).status_code == 404
        assert other.post(path + "/attempt", json={}).status_code == 404
    assert client.post(path + "/finish", json={"revision": 1}, headers={"X-CSRF-Token": "bad"}).status_code == 403
