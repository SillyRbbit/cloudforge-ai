"""Explicit full-assessment entry from a released criterion and frozen result lookup."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from fastapi.testclient import TestClient

from cloudforge import criterion_practice, followups, main
from cloudforge.database import write_session
from cloudforge.models import Attempt, AuthSession, User
from conftest import ORIGIN
from test_ai103_coach import command as coach_command
from test_ai103_decisions import grade
from test_competency_connections import course_path as enroll
from test_criterion_evidence import FORMS, by_item, view
from test_criterion_practice import command, course_path, finding
from test_foundry_claim_practice import ledger, quiz
from test_foundry_lab import base


def start_path(course, row):
    return f'{course}/criterion-evidence/{row["form_id"]}/{row["item_id"]}/start'


def selection(row):
    return {field: row["assessment_preview"][field] for field in ("previous_attempt_id", "resume_attempt_id")}


def instant(value):
    return datetime.fromisoformat(value).timestamp()


def test_all_23_entries_open_seven_full_forms_and_return_exact_scored_questions(app, client, base):
    course = course_path(base)
    before = ledger(app.state.engine)
    rows = by_item(view(client, course))
    assert ledger(app.state.engine) == before
    old_targets = {}
    for form, objectives in FORMS.items():
        ids = set()
        for i, objective in enumerate(objectives, 1):
            item_id = f"{form}-q{i:02d}"
            row = rows[item_id]
            assert row["objective_id"] == objective
            assert row["assessment_preview"] == dict(question_count=len(objectives), time_limit_seconds=600,
                                                     resume_attempt_id=None, previous_attempt_id=None)
            target = client.post(start_path(course, row), json=selection(row)).raise_for_status().json()
            path = course + "/attempts/" + target["attempt_id"]
            attempt = client.get(path).raise_for_status().json()
            assert attempt["lesson_title"] == row["form_title"] and attempt["lesson_id"] == form
            assert attempt["status"] == "in_progress" and len(attempt["questions"]) == len(objectives)
            assert instant(attempt["deadline_at"]) - instant(attempt["started_at"]) == 600
            question = next(q for q in attempt["questions"] if q["id"] == target["question_id"])
            assert question["item_id"] == item_id and question["item_revision"] == row["item_revision"]
            assert attempt["review"] is None
            assert ({"correct_option_id", "correct_option_ids", "explanation"} & question.keys()) == set()
            old_targets[item_id] = target
            ids.add(attempt["id"])
        assert len(ids) == 1
        client.post(path + "/submit", json={"revision": 0}).raise_for_status()
    assessed = by_item(view(client, course))
    assert len(assessed) == len(old_targets) == 23
    before = ledger(app.state.engine)
    for item_id, target in old_targets.items():
        row = assessed[item_id]
        assert row["assessment_preview"] is None
        assert row["latest"]["href"] == (f'#{course.removeprefix("/v1/")}/attempts/{target["attempt_id"]}'
                                         f'/findings/{target["question_id"]}')
        # A late duplicate click after grading still opens the original frozen question.
        replay = client.post(start_path(course, row), json=selection(rows[item_id])).raise_for_status().json()
        assert replay == target
    assert ledger(app.state.engine) == before


def test_concurrent_start_exact_resume_and_preservation(app, client, base):
    course = course_path(base)
    coach_path = course + "/coach"
    proposed = client.get(coach_path).raise_for_status().json()
    active = client.post(coach_path, json=coach_command(proposed, "start")).raise_for_status().json()["active"]
    prior, items = grade(app, client, course, "check-extract", (0,))
    review = finding(course, prior, items[0])
    practiced = command(client, review, {"revision": 0}, "start")
    answer = criterion_practice.fixtures()["criteria"][items[0]["item_id"]]["immediate"]["answer"]
    correct = command(client, review, practiced, "check", answer=answer)
    command(client, review, correct, "accept", scheduled_date=followups.today(main.now()))
    other = quiz(client, course, "check-plan")
    before = ledger(app.state.engine)
    study_plan = client.get(course + "/study-plan").raise_for_status().json()
    row = by_item(view(client, course))["check-vision-q02"]
    path = start_path(course, row)
    assert ledger(app.state.engine) == before

    def start(_):
        with TestClient(app, cookies=client.cookies, headers=client.headers) as tab:
            return tab.post(path, json=selection(row)).raise_for_status().json()

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(start, range(2))
    assert first == second
    attempt_path = course + "/attempts/" + first["attempt_id"]
    attempt = client.get(attempt_path).raise_for_status().json()
    question = next(q for q in attempt["questions"] if q["id"] == first["question_id"])
    choice = question["options"][0]["id"]
    saved = client.put(attempt_path + "/responses/" + question["id"],
                       json=dict(option_id=choice, revision=0)).raise_for_status().json()
    resume = by_item(view(client, course))[row["item_id"]]
    assert selection(resume) == dict(resume_attempt_id=attempt["id"], previous_attempt_id=attempt["id"])
    assert client.post(path, json=selection(resume)).raise_for_status().json() == first
    reopened = client.get(attempt_path).raise_for_status().json()
    assert reopened["questions"] == saved["questions"] and reopened["deadline_at"] == attempt["deadline_at"]
    assert client.get(coach_path).json()["active"] == active
    assert client.get(course + "/study-plan").json() == study_plan
    after = ledger(app.state.engine)
    for table, records in before.items():
        if table not in {"attempts", "course_positions", "idempotency_records"}:
            assert records == after[table], table
    assert all(existing in after["attempts"] for existing in before["attempts"])
    assert len(after["attempts"]) == len(before["attempts"]) + 1
    assert client.get(course + "/attempts/" + other["id"]).json()["deadline_at"] == other["deadline_at"]


def test_stale_preview_expiry_existing_runner_and_account_boundaries(app, client, base):
    course = course_path(base)
    item = "check-vision-q02"
    empty = by_item(view(client, course))[item]
    path = start_path(course, empty)
    old = quiz(client, course, "check-vision")
    resume = selection(by_item(view(client, course))[item])
    assert resume["resume_attempt_id"] == old["id"]
    assert client.post(path, json=selection(empty)).status_code == 409
    with write_session(app.state.engine) as db:
        db.get(Attempt, old["id"]).deadline_at = main.now() - 1
    before = ledger(app.state.engine)
    refreshed = by_item(view(client, course))[item]
    assert selection(refreshed) == {"resume_attempt_id": None, "previous_attempt_id": old["id"]}
    assert client.post(path, json=resume).json()["attempt_id"] == old["id"]
    assert ledger(app.state.engine) == before
    current = client.post(path, json=selection(refreshed)).raise_for_status().json()
    assert current["attempt_id"] != old["id"]
    assert client.post(path, json=selection(refreshed)).json() == current
    # Mismatched form even when another released form has the same objective.
    bad = course + "/criterion-evidence/check-gen/integrated-capstone-q05/start"
    assert client.post(bad, json=resume).status_code == 404
    assert client.post(path.replace("check-vision-q02", "not-released"), json=resume).status_code == 404
    with write_session(app.state.engine) as db:
        db.add(User(id="entry-peer", owner_slot=2, email="peer@example.test", display_name="Peer", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("entry-peer-session"), csrf_token="csrf", user_id="entry-peer",
                           expires_at=main.now() + 600))
    with TestClient(app) as peer:
        peer.cookies.set(main.COOKIE, "entry-peer-session")
        peer.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "csrf"})
        own = enroll(peer, "ai-103")
        own_path = start_path(own, empty)
        before = ledger(app.state.engine)
        for attack, payload in [(path, selection(empty)), (path, resume), (own_path, resume)]:
            rejected = peer.post(attack, json=payload)
            assert rejected.status_code == 404 and old["id"] not in rejected.text
        assert selection(by_item(view(peer, own))[item]) == selection(empty)
        assert ledger(app.state.engine) == before
