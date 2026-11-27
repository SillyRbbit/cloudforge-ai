"""Read-only release-3 evidence from real assessment submissions and numbered checks."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from cloudforge import criterion_practice, followups, main
from cloudforge.database import write_session
from cloudforge.models import AuthSession, Attempt, CriterionAssignment, User
from conftest import ORIGIN
from test_ai103_decisions import grade
from test_competency_connections import INSTALL, course_path as enroll
from test_criterion_practice import command, course_path, finding
from test_criterion_recheck_coach import client_hash, source
from test_foundry_claim_practice import ledger, quiz
from test_foundry_lab import base

FORMS = {
    "check-plan": ["plan-09", "plan-16"],
    "check-gen": ["gen-04", "gen-11"],
    "check-vision": ["vision-13", "vision-04"],
    "check-text": ["text-04", "text-06"],
    "check-extract": ["extract-04", "extract-06"],
    "cumulative-check": ["plan-07", "plan-13", "gen-12", "gen-16", "vision-11", "text-02", "extract-02", "extract-08"],
    "integrated-capstone": ["plan-12", "extract-06", "vision-11", "text-08", "gen-11"],
}
PUBLIC_EVENT = {"kind", "outcome", "hint_used", "number", "checked_at", "href", "coach_href", "source_href"}
DOMAIN = {"plan": "planning", "gen": "generative-and-agentic", "vision": "vision", "text": "text", "extract": "extraction"}


def view(client, course):
    return client.get(course + "/criterion-evidence").raise_for_status().json()


def by_item(body):
    return {r["item_id"]: r for d in body["domains"] for r in d["criteria"]}


def test_exact_mapping_and_scored_findings_for_all_seven_forms(app, client, base):
    course = course_path(base)
    empty = view(client, course)
    assert len(empty["domains"]) == 5 and len(by_item(empty)) == 23
    assert [d["id"] for d in empty["domains"]] == list(DOMAIN.values())
    for domain in empty["domains"]:
        for row in domain["criteria"]:
            assert domain["id"] == DOMAIN[row["objective_id"].split("-")[0]]
            assert row["latest"] is None and row["independent_passes"] == row["history"] == []
    expected = {}
    for form, objectives in FORMS.items():
        exam, items = grade(app, client, course, form, (0,))
        for n, objective in enumerate(objectives):
            item = items[n]
            item_id = f"{form}-q{n+1:02d}"
            exact = client_hash(finding(course, exam, item).removesuffix("/criterion-practice"))
            expected[item_id] = (objective, form, exact, "missed" if n == 0 else "met", item["lesson_title"])
    before = ledger(app.state.engine)
    result = by_item(view(client, course))
    assert result.keys() == expected.keys()
    for item_id, (objective, form, exact, outcome, title) in expected.items():
        row = result[item_id]
        assert (row["objective_id"], row["form_id"], row["form_title"], row["item_revision"]) == (objective, form, title, 1)
        event, = row["history"]
        assert set(event) == PUBLIC_EVENT and row["latest"] == event
        assert event["kind"] == "assessment" and event["outcome"] == outcome
        assert event["href"] == event["source_href"] == exact and event["coach_href"] is None
        assert event["hint_used"] is event["number"] is None and event["checked_at"] is not None
    assert ledger(app.state.engine) == before


def test_practice_histories_newer_miss_independent_pass_legacy_time_and_preservation(app, client, base):
    course = course_path(base)
    exam, questions = grade(app, client, course, "check-vision", (0, 1))
    q = questions[0]
    bank = criterion_practice.fixtures()["criteria"][q["item_id"]]
    path = finding(course, exam, q)
    href = client_hash(path)
    read = lambda: by_item(view(client, course))[q["item_id"]]
    started = command(client, path, {"revision": 0}, "start")
    immediate = bank["immediate"]
    wrong = next(o["id"] for o in immediate["options"] if o["id"] != immediate["answer"])
    missed = command(client, path, started, "check", answer=wrong)
    assert read()["history"][0]["outcome"] == "incorrect" and read()["latest"]["kind"] == "assessment"
    hinted = command(client, path, missed, "hint")
    assert read()["history"][0]["hint_used"] is False
    fixed = command(client, path, hinted, "check", answer=immediate["answer"])
    row = read()
    assert row["latest"]["outcome"] == "missed" and not row["independent_passes"]
    assert [(c["number"], c["hint_used"], c["outcome"]) for c in row["history"][:2]] == [
        (2, True, "correction"), (1, False, "incorrect")]
    assert row["history"][0]["href"] == href + "/immediate/checks/2"
    # Another question's skipped review keeps its successful immediate check visible.
    other = finding(course, exam, questions[1])
    other_item = criterion_practice.fixtures()["criteria"][questions[1]["item_id"]]["immediate"]
    other_start = command(client, other, {"revision": 0}, "start")
    other_check = command(client, other, other_start, "check", answer=other_item["answer"])
    command(client, other, other_check, "skip")
    other_row = by_item(view(client, course))[questions[1]["item_id"]]
    assert len(other_row["history"]) == 2 and other_row["independent_passes"] == []
    accepted = command(client, path, fixed, "accept", scheduled_date=followups.today(main.now()))
    assert read() == row
    delayed = path + "?phase=delayed"
    begun = command(client, delayed, accepted, "start")
    assert read() == row
    command(client, delayed, begun, "check", answer=bank["delayed"]["answer"])
    original_pass = read()["latest"]
    assert original_pass["href"] == href + "/delayed/checks/1" and original_pass["coach_href"] == original_pass["href"] + "/coach"
    assert original_pass["outcome"] == "first_unassisted" and original_pass["hint_used"] is False
    later, qs = grade(app, client, course, "check-vision", (0,))
    new_path = finding(course, later, qs[0])
    assert read()["latest"]["href"] == client_hash(new_path.removesuffix("/criterion-practice"))
    assert read()["independent_passes"] == [original_pass]
    retry = command(client, new_path, {"revision": 0}, "start")
    correct = command(client, new_path, retry, "check", answer=immediate["answer"])
    scheduled = command(client, new_path, correct, "accept", scheduled_date=followups.today(main.now()))
    retry = command(client, new_path+"?phase=delayed", scheduled, "start")
    command(client, new_path+"?phase=delayed", retry, "check", answer=bank["delayed"]["answer"])
    assert read()["latest"]["outcome"] == "repeat" and read()["independent_passes"] == [original_pass]
    with write_session(app.state.engine) as db:
        for assignment in db.scalars(select(CriterionAssignment)):
            assignment.checks = [{k: v for k, v in check.items() if k != "checked_at"} for check in assignment.checks]
    quiz(client, course, "check-gen")
    before = ledger(app.state.engine)
    historical = read()
    assert historical["latest"]["outcome"] == "repeat" and historical["latest"]["checked_at"] is None
    assert historical["independent_passes"][0]["href"] == original_pass["href"]
    assert historical["independent_passes"][0]["checked_at"] is None
    assert view(client, course) == view(client, course)
    assert ledger(app.state.engine) == before


def test_account_release_and_frozen_source_boundaries(app, client, base):
    course = course_path(base)
    result, items = grade(app, client, course, "check-plan", (0,))
    path = course + "/criterion-evidence"
    assert client.post(path, json={}).status_code == 405
    cka = enroll(client, "cka")
    assert client.get(cka + "/criterion-evidence").status_code == 404
    with write_session(app.state.engine) as db:
        db.add(User(id="evidence-peer", owner_slot=2, email="peer@example.test", display_name="Peer", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("evidence-peer-session"), csrf_token="csrf", user_id="evidence-peer",
                           expires_at=main.now() + 600))
    with TestClient(app) as peer:
        assert peer.get(path).status_code == 401
        peer.cookies.set(main.COOKIE, "evidence-peer-session")
        peer.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "csrf"})
        foreign = peer.get(path)
        assert foreign.status_code == 404 and result["id"] not in foreign.text
        own = enroll(peer, "ai-103")
        assert all(not row["history"] for row in by_item(view(peer, own)).values())
    with write_session(app.state.engine) as db:
        original = db.get(Attempt, result["id"])
        original.snapshot = [{**item, "item_revision": 2} for item in items]
    assert all(not row["history"] for row in by_item(view(client, course)).values())
    with write_session(app.state.engine) as db:
        original = db.get(Attempt, result["id"])
        original.snapshot = [{**items[0], "pack_revision": 2}, {**items[1], "objective_ids": ["wrong"]}]
    assert all(not row["history"] for row in by_item(view(client, course)).values())


def test_recheck_order_matches_coach_across_overlapping_attempts_when_schedule_moves(app, client, base):
    from datetime import date, timedelta

    course = course_path(base)
    old, old_items = grade(app, client, course, "check-plan", (0,))
    new, new_items = grade(app, client, course, "check-plan", (0,))
    # The newer source finishes its review first. Schedule order and check order now differ.
    b_path, b_started, item = source(client, course, new, new_items[0])
    command(client, b_path, b_started, "check", answer=item["answer"])
    a_path, a_started, _ = source(client, course, old, old_items[0])
    wrong = next(o["id"] for o in item["options"] if o["id"] != item["answer"])
    miss = command(client, a_path, a_started, "check", answer=wrong)
    future = (date.fromisoformat(followups.today(main.now())) + timedelta(days=4)).isoformat()
    command(client, a_path, miss, "reschedule", scheduled_date=future)
    row = by_item(view(client, course))["check-plan-q01"]
    fresh, = row["independent_passes"]
    assert new["id"] in fresh["href"] and old["id"] in row["latest"]["href"]
    assert row["latest"]["kind"] == "delayed" and row["latest"]["outcome"] == "incorrect"
    choice = client.get(course + "/coach", params={"recheck": fresh["href"]}).raise_for_status().json()
    assert choice["recommendation"]["href"] == row["latest"]["href"]
    # GET must also preserve overdue but unsubmitted attempts without materializing expiry.
    draft = quiz(client, course, "check-text")
    with write_session(app.state.engine) as db:
        db.get(Attempt, draft["id"]).deadline_at = main.now() - 5
    before = ledger(app.state.engine)
    assert by_item(view(client, course))["check-text-q01"]["latest"] is None
    assert ledger(app.state.engine) == before


@pytest.mark.parametrize("revision", [1, 2])
def test_historical_ai103_enrollments_have_no_release_three_evidence_view(tmp_path, monkeypatch, app, client, revision):
    registry = tmp_path / "ai103-versions.sqlite3"
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(registry))
    INSTALL(registry, revision)
    course = enroll(client, "ai-103")
    before = ledger(app.state.engine)
    assert client.get(course + "/criterion-evidence").status_code == 404
    assert ledger(app.state.engine) == before
