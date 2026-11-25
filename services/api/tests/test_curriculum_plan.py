from collections import defaultdict
import concurrent.futures
from datetime import date
import json
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import cloudforge.main as main
from cloudforge.catalog import DEFAULT_LESSON_ID, LESSONS, LESSON_BY_ID, OBJECTIVE_DOMAINS, QUESTION_BANKS
from cloudforge.content import LESSON as ORIGINAL_LESSON
from cloudforge.database import write_session
from cloudforge.models import Attempt, AuthSession, StudyPlan, User
from conftest import ORIGIN, PASSWORD, anonymous_client
from test_api import clone_client, private_snapshot


def begin(client, lesson_id, key=None):
    response = client.post("/v1/attempts", json={"lesson_id": lesson_id}, headers={"Idempotency-Key": key or str(uuid.uuid4())})
    assert response.status_code == 200, response.text
    return response.json()


def create_plan(client, minutes=60, revision=None):
    response = client.put("/v1/study-plan", json={"weekly_minutes": minutes, "start_date": "2026-11-24", "revision": revision})
    assert response.status_code == 200, response.text
    return response.json()["plan"]


def test_published_lessons_original_service_and_official_objective_map(app, client):
    response = client.get("/v1/lessons")
    assert response.status_code == 200
    catalog = response.json()["lessons"]
    assert [lesson["id"] for lesson in catalog] == [lesson["id"] for lesson in LESSONS]
    assert len(catalog) == 24
    assert sum(lesson["question_count"] for lesson in catalog) == 120
    for index, lesson in enumerate(catalog):
        assert lesson["best_score"] is None and lesson["attempt_count"] == 0
        assert lesson["completed"] is False
        assert lesson["minutes"] <= 20
        assert set(lesson["prerequisite_ids"]) <= {item["id"] for item in catalog[:index]}
        detail = client.get(f"/v1/lessons/{lesson['id']}").json()
        assert detail["sections"] and detail["sources"]
        assert "correct_option_id" not in json.dumps(detail)
    legacy = client.get("/v1/lesson").json()
    assert legacy == client.get("/v1/lessons/cka-service-selectors").json()
    for field in ("id", "title", "subtitle", "minutes", "domain"):
        assert legacy[field] == ORIGINAL_LESSON[field]
    for public, original in zip(legacy["sections"][1:], ORIGINAL_LESSON["sections"]):
        for key, value in original.items():
            assert public[key] == value
    objective_map = client.get("/v1/objectives").json()
    assert "Every pinned objective" in objective_map["scope"]
    assert objective_map["curriculum_revision"] == "v1.37" and objective_map["pack_revision"] == 4
    assert [d["weight_percent"] for d in objective_map["domains"]] == [25, 15, 20, 10, 30]
    outcomes = [item for domain in objective_map["domains"] for item in domain["objectives"]]
    assert len(outcomes) == 27
    assert all(item["coverage"] == "lesson_and_practice" for item in outcomes)
    for lesson in catalog:
        for objective_id in lesson["objective_ids"]:
            outcome = next(item for item in outcomes if item["id"] == objective_id)
            assert lesson["id"] in outcome["lesson_ids"]
    progress = client.get("/v1/progress").json()
    assert progress["total_lessons"] == 24 and progress["available_questions"] == 120
    assert progress["completed_lessons"] == 0
    assert client.get("/v1/lessons/missing").status_code == 404
    assert client.put("/v1/lessons/missing/completion", json={"completed": True}).status_code == 404


def test_all_published_questions_private_and_one_active_per_lesson(app, client):
    ids = []
    prompts = []
    for lesson in LESSONS:
        first = begin(client, lesson["id"], f"first-{lesson['id']}")
        again = begin(client, lesson["id"])
        assert first["id"] == again["id"]
        assert first["lesson_id"] == lesson["id"] and first["lesson_revision"] == lesson["revision"]
        assert first["lesson_title"] == lesson["title"]
        assert first["score"] is None and first["review"] is None
        assert "correct_option_id" not in json.dumps(first)
        assert "explanation" not in json.dumps(first)
        ids.append(first["id"])
        prompts.extend(question["prompt"] for question in first["questions"])
    assert len(set(ids)) == 24
    assert len(prompts) == len(set(prompts)) == 120
    mismatch = client.post("/v1/attempts", json={"lesson_id": "cka-rbac"}, headers={"Idempotency-Key": "first-cka-contexts"})
    assert mismatch.status_code == 409
    assert mismatch.json()["code"] == "idempotency_conflict"
    default = client.post("/v1/attempts", json={}, headers={"Idempotency-Key": "default-alias"}).json()
    assert default["id"] == ids[list(LESSON_BY_ID).index(DEFAULT_LESSON_ID)] and default["lesson_id"] == DEFAULT_LESSON_ID
    assert client.post("/v1/attempts", json={"lesson_id": "missing"}, headers={"Idempotency-Key": "missing"}).status_code == 404
    assert len({lesson["active_attempt_id"] for lesson in client.get("/v1/lessons").json()["lessons"]}) == 24


def test_per_lesson_scoring_and_objective_status(app, client):
    attempt = begin(client, "cka-rbac")
    outcomes = client.get("/v1/objectives").json()["domains"][0]["objectives"]
    assert outcomes[0]["status"] == "in_progress"
    revision = attempt["revision"]
    for item in private_snapshot(app, attempt["id"]):
        saved = client.put(f"/v1/attempts/{attempt['id']}/responses/{item['id']}", json={"option_id": item["correct_option_id"], "revision": revision})
        assert saved.status_code == 200
        revision = saved.json()["revision"]
    assert client.post(f"/v1/attempts/{attempt['id']}/submit", json={}).json()["score"] == 5
    client.put("/v1/lessons/cka-rbac/completion", json={"completed": True})
    catalog = client.get("/v1/lessons").json()["lessons"]
    rbac = next(lesson for lesson in catalog if lesson["id"] == "cka-rbac")
    assert rbac["best_score"] == 5 and rbac["attempt_count"] == 1
    assert all(lesson["best_score"] is None for lesson in catalog if lesson["id"] != "cka-rbac")
    assert client.get("/v1/objectives").json()["domains"][0]["objectives"][0]["status"] == "studied"
    progress = client.get("/v1/progress").json()
    assert progress["completed_lessons"] == 1
    assert progress["lesson_completed"] is False  # Legacy field is Service only.


@pytest.mark.parametrize("lesson_id", list(LESSON_BY_ID))
def test_every_lesson_bank_scores_all_five_server_keys(app, client, lesson_id):
    attempt = begin(client, lesson_id)
    for item in private_snapshot(app, attempt["id"]):
        response = client.put(f"/v1/attempts/{attempt['id']}/responses/{item['id']}", json={"option_id": item["correct_option_id"], "revision": attempt["revision"]})
        assert response.status_code == 200
        attempt = response.json()
        assert attempt["score"] is None and attempt["review"] is None
    result = client.post(f"/v1/attempts/{attempt['id']}/submit", json={}).json()
    assert result["score"] == 5 and len(result["review"]) == 5
    assert all(item["correct"] for item in result["review"])
    summary = next(item for item in client.get("/v1/lessons").json()["lessons"] if item["id"] == lesson_id)
    assert summary["best_score"] == 5 and summary["attempt_count"] == 1


@pytest.mark.parametrize("minutes", [30, 31, 45, 60, 125, 600])
def test_plan_deterministic_budget_and_prerequisite_order(app, client, minutes):
    assert client.get("/v1/study-plan").json() == {"plan": None}
    with Session(app.state.engine) as db:
        assert list(db.scalars(select(StudyPlan))) == []
    plan = create_plan(client, minutes)
    assert plan["revision"] == 1
    assert len(plan["entries"]) == len(LESSONS)
    assert len({entry["scheduled_date"] for entry in plan["entries"]}) == len(LESSONS)
    assert [entry["lesson_id"] for entry in plan["entries"]] == list(LESSON_BY_ID)
    dates = [entry["scheduled_date"] for entry in plan["entries"]]
    assert dates == sorted(dates)
    weekly = defaultdict(int)
    for entry in plan["entries"]:
        bucket = (date.fromisoformat(entry["scheduled_date"]) - date.fromisoformat(plan["start_date"])).days // 7
        weekly[bucket] += entry["estimated_minutes"]
    assert max(weekly.values()) <= minutes
    assert plan["remaining_minutes"] == sum(lesson["minutes"] + 10 for lesson in LESSONS)
    assert plan["warnings"] == []
    regenerated = create_plan(client, minutes, revision=1)
    assert regenerated["revision"] == 2
    assert regenerated["entries"] == plan["entries"]


def test_manual_dates_skips_warnings_cas_and_restart(app, client):
    original = create_plan(client, 30)
    entry = original["entries"][-1]
    response = client.patch(f"/v1/study-plan/entries/{entry['id']}", json={"revision": 1, "scheduled_date": original["start_date"]})
    assert response.status_code == 200
    edited = response.json()["plan"]
    assert edited["entries"][:-1] == original["entries"][:-1]
    assert edited["entries"][-1]["scheduled_date"] == original["start_date"]
    assert any("above your" in warning for warning in edited["warnings"])
    assert any("suggested learning order" in warning for warning in edited["warnings"])
    first_id = original["entries"][0]["id"]
    skipped = client.patch(f"/v1/study-plan/entries/{first_id}", json={"revision": 2, "skipped": True}).json()["plan"]
    assert skipped["remaining_minutes"] == original["remaining_minutes"] - original["entries"][0]["estimated_minutes"]
    assert any("which is skipped" in warning for warning in skipped["warnings"])
    assert client.patch(f"/v1/study-plan/entries/{first_id}", json={"revision": 1, "skipped": False}).status_code == 409
    assert client.put("/v1/study-plan", json={"weekly_minutes": 30, "start_date": "2026-11-24", "revision": None}).status_code == 409
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    resumed = clone_client(restarted, client)
    assert resumed.get("/v1/study-plan").json()["plan"] == skipped
    resumed.put("/v1/lessons/cka-rbac/completion", json={"completed": True})
    assert [entry["scheduled_date"] for entry in resumed.get("/v1/study-plan").json()["plan"]["entries"]] == [entry["scheduled_date"] for entry in skipped["entries"]]
    restored = resumed.patch(f"/v1/study-plan/entries/{first_id}", json={"revision": 3, "skipped": False}).json()["plan"]
    assert restored["remaining_minutes"] == original["remaining_minutes"]
    regenerated = create_plan(resumed, 30, revision=4)
    assert regenerated["entries"] == original["entries"]
    restarted.state.engine.dispose()


def test_plan_activity_requires_lesson_and_submitted_practice(app, client, monkeypatch):
    plan = create_plan(client, 30)
    client.put("/v1/lessons/cka-cluster-preflight/completion", json={"completed": True})
    assert client.get("/v1/study-plan").json()["plan"]["entries"][0]["completed"] is False
    expired = begin(client, "cka-cluster-preflight")
    with Session(app.state.engine) as db:
        deadline = db.get(Attempt, expired["id"]).deadline_at
    clock = main.now
    monkeypatch.setattr(main, "now", lambda: deadline + 1)
    assert client.get(f"/v1/attempts/{expired['id']}").json()["status"] == "expired"
    assert client.get("/v1/study-plan").json()["plan"]["entries"][0]["completed"] is False
    monkeypatch.setattr(main, "now", clock)
    submitted = begin(client, "cka-cluster-preflight")
    client.post(f"/v1/attempts/{submitted['id']}/submit", json={})
    done = client.get("/v1/study-plan").json()["plan"]
    assert done["entries"][0]["completed"] is True
    assert done["remaining_minutes"] == plan["remaining_minutes"] - done["entries"][0]["estimated_minutes"]
    assert [entry["scheduled_date"] for entry in done["entries"]] == [entry["scheduled_date"] for entry in plan["entries"]]
    regenerated = create_plan(client, 30, revision=1)
    # Completed rows cost zero, so the next lesson fits into the first week.
    assert regenerated["entries"][1]["scheduled_date"] == "2026-11-25"
    client.put("/v1/lessons/cka-cluster-preflight/completion", json={"completed": False})
    assert client.get("/v1/study-plan").json()["plan"]["entries"][0]["completed"] is False
    assert client.get(f"/v1/attempts/{submitted['id']}").json()["status"] == "submitted"


def test_plan_invalid_inputs_and_ownership(app, client):
    for minutes in [29, 601, 30.5, True, "30"]:
        assert client.put("/v1/study-plan", json={"weekly_minutes": minutes, "start_date": "2026-11-24", "revision": None}).status_code == 422
    for start in ["2026-02-30", "20261124", "not-a-date", "9999-12-31"]:
        assert client.put("/v1/study-plan", json={"weekly_minutes": 60, "start_date": start, "revision": None}).status_code == 422
    plan = create_plan(client)
    entry = plan["entries"][0]
    for payload in [{"revision": 1}, {"revision": 1, "scheduled_date": "2026-11-23"}, {"revision": 1, "scheduled_date": "2026-02-30"}, {"revision": 1, "skipped": None}]:
        assert client.patch(f"/v1/study-plan/entries/{entry['id']}", json=payload).status_code == 422
    assert client.patch("/v1/study-plan/entries/missing", json={"revision": 1, "skipped": True}).status_code == 404
    unauth = anonymous_client(app)
    for route in ["/v1/lessons", "/v1/objectives", "/v1/study-plan"]:
        assert unauth.get(route).status_code == 401
    assert client.put("/v1/study-plan", json={"weekly_minutes": 60, "start_date": "2026-11-24", "revision": 1}, headers={"Origin": "https://untrusted.example"}).status_code == 403
    with write_session(app.state.engine) as db:
        second = User(id=str(uuid.uuid4()), owner_slot=2, email="second@example.com", display_name="Fixture", password_hash=main.HASHER.hash(PASSWORD))
        db.add(second)
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("second-session"), csrf_token="second-csrf", user_id=second.id, expires_at=main.now() + 3600))
    client.put("/v1/lessons/cka-contexts/completion", json={"completed": True})
    foreign = TestClient(app)
    foreign.cookies.set(main.COOKIE, "second-session")
    foreign.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "second-csrf"})
    assert foreign.get("/v1/study-plan").json() == {"plan": None}
    assert foreign.patch(f"/v1/study-plan/entries/{entry['id']}", json={"revision": 1, "skipped": True}).status_code == 404
    assert all(not item["completed"] for item in foreign.get("/v1/lessons").json()["lessons"])


def test_concurrent_plan_creates_have_one_winner(app, client):
    clients = [clone_client(app, client), clone_client(app, client)]
    def save(index):
        return clients[index].put("/v1/study-plan", json={"weekly_minutes": 60, "start_date": "2026-11-24", "revision": None})
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(save, [0, 1]))
    assert sorted(result.status_code for result in outcomes) == [200, 409]
    assert client.get("/v1/study-plan").json()["plan"]["revision"] == 1


def test_concurrent_plan_edits_have_one_winner(app, client):
    plan = create_plan(client)
    entry = plan["entries"][0]
    clients = [clone_client(app, client), clone_client(app, client)]
    payloads = [{"revision": 1, "skipped": True}, {"revision": 1, "scheduled_date": "2026-12-24"}]
    def edit(index):
        return clients[index].patch(f"/v1/study-plan/entries/{entry['id']}", json=payloads[index])
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(edit, [0, 1]))
    assert sorted(response.status_code for response in outcomes) == [200, 409]
    winner = next(response.json()["plan"] for response in outcomes if response.status_code == 200)
    final = client.get("/v1/study-plan").json()["plan"]
    assert final["revision"] == 2 and final["entries"] == winner["entries"]
