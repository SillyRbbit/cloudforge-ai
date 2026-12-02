"""Practice-history privacy and persisted review activities."""

from collections import defaultdict
import concurrent.futures
from datetime import date, timedelta
import json
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

import cloudforge.main as main
from cloudforge.database import write_session
from cloudforge.models import Attempt, AuthSession, StudyPlan, User
from conftest import ORIGIN, PASSWORD, anonymous_client
from test_api import clone_client
from test_curriculum_plan import begin, create_plan


def finish(client, lesson_id="cka-contexts"):
    attempt = begin(client, lesson_id)
    response = client.post(f"/v1/attempts/{attempt['id']}/submit", json={})
    assert response.status_code == 200
    return response.json()


def add_review(client, attempt, revision, scheduled_date="2026-11-24"):
    return client.post("/v1/study-plan/reviews", json={
        "attempt_id": attempt["id"], "scheduled_date": scheduled_date, "revision": revision,
    })


def test_history_empty_active_filter_sort_expiry_and_no_keys(app, client, monkeypatch):
    assert client.get("/v1/practice-history").json() == {"attempts": []}
    base = main.now()
    monkeypatch.setattr(main, "now", lambda: base)
    first = begin(client, "cka-contexts")
    assert client.get("/v1/practice-history").json() == {"attempts": []}
    monkeypatch.setattr(main, "now", lambda: base + 10)
    client.post(f"/v1/attempts/{first['id']}/submit", json={})
    second = begin(client, "cka-rbac")
    monkeypatch.setattr(main, "now", lambda: base + 20)
    client.post(f"/v1/attempts/{second['id']}/submit", json={})
    overdue = begin(client, "cka-deployments")
    monkeypatch.setattr(main, "now", lambda: base + 621)
    active = begin(client, "cka-storage")
    response = client.get("/v1/practice-history")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    history = response.json()["attempts"]
    assert [item["id"] for item in history] == [overdue["id"], second["id"], first["id"]]
    assert active["id"] not in {item["id"] for item in history}
    expected_fields = {"id", "lesson_id", "lesson_title", "status", "submitted_at", "score", "total"}
    assert all(set(item) == expected_fields for item in history)
    assert history[0]["status"] == "expired"
    assert all(item["score"] == 0 and item["total"] == 5 for item in history)
    assert "correct_option_id" not in response.text and "explanation" not in response.text
    with Session(app.state.engine) as db:
        expired = db.get(Attempt, overdue["id"])
        assert expired.status == "expired" and expired.score == 0
        assert expired.submitted_at == expired.deadline_at
    # The existing owned attempt endpoint remains the complete frozen review.
    frozen = client.get(f"/v1/attempts/{first['id']}").json()
    assert frozen["status"] == "submitted" and len(frozen["review"]) == 5


def test_scheduling_review_preserves_existing_edits_and_rejects_duplicates(app, client):
    plan = create_plan(client, 60)
    base_entry = plan["entries"][0]
    edited = client.patch(f"/v1/study-plan/entries/{base_entry['id']}", json={"revision": 1, "scheduled_date": "2026-12-20", "skipped": True}).json()["plan"]
    attempt = finish(client)
    response = add_review(client, attempt, 2)
    assert response.status_code == 200
    updated = response.json()["plan"]
    assert updated["revision"] == 3
    assert updated["entries"][:-1] == edited["entries"]
    review = updated["entries"][-1]
    assert review["source_attempt_id"] == attempt["id"]
    assert review["lesson_id"] == attempt["lesson_id"]
    assert review["estimated_minutes"] == 10
    assert review["title"].startswith("Review: ")
    assert review["completed"] is False and review["skipped"] is False
    assert updated["remaining_minutes"] == edited["remaining_minutes"] + 10
    stale = add_review(client, attempt, 2)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_plan"
    duplicate = add_review(client, attempt, 3)
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "review_already_scheduled"
    assert client.get("/v1/study-plan").json()["plan"] == updated
    with Session(app.state.engine) as db:
        assert len(db.scalar(select(StudyPlan)).entries) == len(edited["entries"]) + 1


def test_review_completion_is_manual_and_cannot_change_lesson_completion(app, client):
    plan = create_plan(client, 60)
    lesson_id = plan["entries"][0]["lesson_id"]
    attempt = finish(client, lesson_id)
    completion = f"/v1/lessons/{lesson_id}/completion"
    client.put(completion, json={"completed": True})
    plan = add_review(client, attempt, 1).json()["plan"]
    assert plan["entries"][0]["completed"] is True
    review = plan["entries"][-1]
    assert review["completed"] is False
    rejected = client.patch(f"/v1/study-plan/entries/{plan['entries'][0]['id']}", json={"revision": 2, "completed": False})
    assert rejected.status_code == 422 and rejected.json()["code"] == "lesson_completion_derived"
    completed = client.patch(f"/v1/study-plan/entries/{review['id']}", json={"revision": 2, "completed": True}).json()["plan"]
    assert completed["entries"][-1]["completed"] is True
    assert completed["remaining_minutes"] == plan["remaining_minutes"] - 10
    client.put(completion, json={"completed": False})
    current = client.get("/v1/study-plan").json()["plan"]
    assert current["entries"][0]["completed"] is False
    assert current["entries"][-1]["completed"] is True
    reopened = client.patch(f"/v1/study-plan/entries/{review['id']}", json={"revision": 3, "completed": False, "skipped": True, "scheduled_date": "2026-12-01"}).json()["plan"]
    assert reopened["entries"][-1]["completed"] is False
    assert reopened["entries"][-1]["skipped"] is True
    assert reopened["entries"][-1]["scheduled_date"] == "2026-12-01"
    assert reopened["remaining_minutes"] == current["remaining_minutes"]
    assert client.get(f"/v1/attempts/{attempt['id']}").json()["score"] == attempt["score"]


def test_regeneration_preserves_reviews_and_accounts_for_fixed_cost_and_date(app, client):
    plan = create_plan(client, 30)
    attempt = finish(client)
    plan = add_review(client, attempt, 1).json()["plan"]
    review = plan["entries"][-1]
    response = client.put("/v1/study-plan", json={"weekly_minutes": 30, "start_date": "2026-11-24", "revision": 2})
    assert response.status_code == 200
    regenerated = response.json()["plan"]
    assert regenerated["entries"][-1] == review
    first = regenerated["entries"][0]
    # The review occupies day one and consumes ten minutes of that week's budget.
    offset = 7 if first["estimated_minutes"] + review["estimated_minutes"] > 30 else 1
    assert first["scheduled_date"] == (date.fromisoformat(review["scheduled_date"]) + timedelta(days=offset)).isoformat()
    assert len({entry["scheduled_date"] for entry in regenerated["entries"]}) == len(regenerated["entries"])
    weekly = defaultdict(int)
    for entry in regenerated["entries"]:
        bucket = (date.fromisoformat(entry["scheduled_date"]) - date.fromisoformat(regenerated["start_date"])).days // 7
        weekly[bucket] += entry["estimated_minutes"]
    assert max(weekly.values()) <= 30
    rejected = client.put("/v1/study-plan", json={"weekly_minutes": 60, "start_date": "2026-11-25", "revision": 3})
    assert rejected.status_code == 422 and rejected.json()["code"] == "review_before_start"
    assert client.get("/v1/study-plan").json()["plan"] == regenerated


def test_reviews_do_not_replace_prerequisites_and_overload_is_visible(app, client):
    plan = create_plan(client, 30)
    first, second = finish(client), finish(client)
    plan = add_review(client, first, 1).json()["plan"]
    plan = add_review(client, second, 2).json()["plan"]
    assert any("above your" in warning for warning in plan["warnings"])
    # A completed review cannot satisfy the original lesson's prerequisite activity.
    review_id = plan["entries"][-1]["id"]
    plan = client.patch(f"/v1/study-plan/entries/{review_id}", json={"revision": 3, "completed": True}).json()["plan"]
    first_base_id = plan["entries"][0]["id"]
    plan = client.patch(f"/v1/study-plan/entries/{first_base_id}", json={"revision": 4, "skipped": True}).json()["plan"]
    assert any("which is skipped" in warning for warning in plan["warnings"])


def test_schedule_validation_owner_auth_and_csrf(app, client):
    attempt = finish(client)
    no_plan = add_review(client, attempt, 1)
    assert no_plan.status_code == 409 and no_plan.json()["code"] == "plan_required"
    create_plan(client)
    active = begin(client, "cka-rbac")
    assert add_review(client, active, 1).json()["code"] == "attempt_not_finalized"
    for invalid_date in ["2026-11-23", "2026-02-30", "20261124"]:
        assert add_review(client, attempt, 1, invalid_date).status_code == 422
    assert add_review(client, {"id": "missing"}, 1).status_code == 404
    request = {"attempt_id": attempt["id"], "scheduled_date": "2026-11-24", "revision": 1}
    assert client.post("/v1/study-plan/reviews", json=request, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert client.post("/v1/study-plan/reviews", json=request, headers={"Origin": "https://untrusted.example"}).status_code == 403
    assert anonymous_client(app).get("/v1/practice-history").status_code == 401
    with write_session(app.state.engine) as db:
        user = User(id=str(uuid.uuid4()), owner_slot=2, email="foreign@example.com", display_name="Fixture", password_hash=main.HASHER.hash(PASSWORD))
        db.add(user)
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("foreign-history-session"), csrf_token="foreign-csrf", user_id=user.id, expires_at=main.now() + 3600))
    foreign = TestClient(app)
    foreign.cookies.set(main.COOKIE, "foreign-history-session")
    foreign.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "foreign-csrf"})
    assert foreign.get("/v1/practice-history").json() == {"attempts": []}
    assert foreign.get(f"/v1/attempts/{attempt['id']}").status_code == 404
    assert foreign.post("/v1/study-plan/reviews", json=request).status_code == 404
    own_plan = add_review(client, attempt, 1).json()["plan"]
    assert foreign.patch(f"/v1/study-plan/entries/{own_plan['entries'][-1]['id']}", json={"revision": 2, "completed": True}).status_code == 404


def test_due_attempt_can_be_scheduled_as_expired_review(app, client, monkeypatch):
    create_plan(client)
    attempt = begin(client, "cka-contexts")
    with Session(app.state.engine) as db:
        deadline = db.get(Attempt, attempt["id"]).deadline_at
    monkeypatch.setattr(main, "now", lambda: deadline)
    response = add_review(client, attempt, 1)
    assert response.status_code == 200
    assert response.json()["plan"]["entries"][-1]["source_attempt_id"] == attempt["id"]
    assert client.get("/v1/practice-history").json()["attempts"][0]["status"] == "expired"


def test_review_history_and_plan_survive_logout_login_and_restart(app, client):
    create_plan(client)
    attempt = finish(client, "cka-storage")
    plan = add_review(client, attempt, 1, "2026-12-02").json()["plan"]
    entry_id = plan["entries"][-1]["id"]
    plan = client.patch(f"/v1/study-plan/entries/{entry_id}", json={"revision": 2, "completed": True, "scheduled_date": "2026-12-03"}).json()["plan"]
    history = client.get("/v1/practice-history").json()
    result = client.get(f"/v1/attempts/{attempt['id']}").json()
    assert client.post("/v1/auth/logout").status_code == 200
    assert client.get("/v1/practice-history").status_code == 401
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    signed_in = anonymous_client(restarted)
    response = signed_in.post("/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD})
    assert response.status_code == 200
    signed_in.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    assert signed_in.get("/v1/practice-history").json() == history
    assert signed_in.get("/v1/study-plan").json()["plan"] == plan
    resumed = signed_in.get(f"/v1/attempts/{attempt['id']}").json()
    for field in ("questions", "review", "score", "status", "submitted_at", "deadline_at"):
        assert resumed[field] == result[field]
    restarted.state.engine.dispose()


def test_concurrent_duplicate_review_scheduling_creates_one_row(app, client):
    create_plan(client)
    attempt = finish(client)
    clients = [clone_client(app, client), clone_client(app, client)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda index: add_review(clients[index], attempt, 1), [0, 1]))
    assert sorted(response.status_code for response in outcomes) == [200, 409]
    plan = client.get("/v1/study-plan").json()["plan"]
    assert plan["revision"] == 2
    assert len([entry for entry in plan["entries"] if entry["source_attempt_id"] == attempt["id"]]) == 1


def test_dashboard_and_saved_result_projection_preserve_overdue_attempt(app, client, monkeypatch):
    timestamp = main.now()
    monkeypatch.setattr(main, "now", lambda: timestamp)
    original = finish(client)
    overdue = begin(client, "cka-rbac")
    monkeypatch.setattr(main, "now", lambda: timestamp + 900)
    active = begin(client, "cka-storage")
    paths = ["lessons", "progress", "objectives", "practice-history", "attempts/" + original["id"]]
    for path in paths:
        client.get("/v1/" + path + "?projected=true").raise_for_status()
    dashboard = client.get("/v1/dashboard/courses").raise_for_status()
    assert "correct_option" not in dashboard.text and "explanation" not in dashboard.text
    course, = dashboard.json()
    by_id = {row["id"]: row for row in course["attempts"]}
    assert by_id[active["id"]]["deadline_at"] == active["deadline_at"]
    assert by_id[overdue["id"]]["status"] == "expired"
    assert {row["attempt_id"] for row in course["review_topics"]} == {original["id"], overdue["id"]}
    with Session(app.state.engine) as db:
        saved = db.get(Attempt, overdue["id"])
        assert (saved.status, saved.submitted_at, saved.score, saved.revision) == ("in_progress", None, None, overdue["revision"])
