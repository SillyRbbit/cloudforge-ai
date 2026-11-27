"""Course-wide coaching against an installed release and disposable, normally scored attempts."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from cloudforge import followups, main
from cloudforge.models import Attempt, FoundryLabRun
from test_delayed_claim import key, schedule, source
from test_foundry_claim_coach import linked, submit
from test_foundry_claim_practice import ledger, quiz
from test_foundry_lab import base, start
from test_fresh_claim import check


def state(client, course, scope="course"):
    return client.get(course + "/coach", params={"scope": scope}).raise_for_status().json()


def grade(app, client, course, form, missed=()):
    attempt = quiz(client, course, form)
    path = course + "/attempts/" + attempt["id"]
    with app.state.engine.connect() as db:
        items = db.scalar(select(Attempt.snapshot).where(Attempt.id == attempt["id"]))
    revision = attempt["revision"]
    for i, item in enumerate(items):
        if i not in missed:
            answer = ({"option_ids": item["correct_option_ids"]} if "correct_option_ids" in item
                      else {"option_id": item["correct_option_id"]})
            revision = client.put(path + "/responses/" + item["id"], json={**answer, "revision": revision}
                                  ).raise_for_status().json()["revision"]
    scored = client.post(path + "/submit", json={"revision": revision}).raise_for_status().json()
    assert scored["score"] == len(items) - len(missed)
    return scored, items


def test_curriculum_entry_and_explicit_scope_reads(app, client, base):
    course = base.removesuffix("/foundry-lab/attempts")
    before = ledger(app.state.engine)
    initial = state(client, course)
    scopes = [s["id"] for s in initial["scopes"]]
    assert len(set(scopes)) == len(scopes) == 71  # 64 official objectives and one retained pilot objective
    assert initial["recommendation"]["href"].endswith("/lessons/group-01")
    assert initial["unfinished"] is None
    for scope, lesson in [("planning", "group-01"), ("generative-and-agentic", "group-05"),
                          ("vision", "group-08"), ("text", "group-11"), ("extraction", "group-13"),
                          ("extract-08", "group-14"), ("gen-12", "group-06")]:
        candidate = state(client, course, scope)["recommendation"]
        assert candidate["href"].endswith("/lessons/" + lesson)
        assert not candidate["evidence_href"]
    grounding = state(client, course, "assess-response-grounding-and-relevance")["recommendation"]
    assert grounding["href"].endswith("/lessons/evaluate-grounded-answers")
    assert client.get(course + "/coach?scope=unknown").status_code == 404
    assert ledger(app.state.engine) == before


def test_domain_cumulative_and_capstone_findings_stay_distinct(app, client, base):
    course = base.removesuffix("/foundry-lab/attempts")
    for name, scope in [("check-plan", "planning"), ("check-gen", "generative-and-agentic"),
                        ("check-vision", "vision"), ("check-text", "text"), ("check-extract", "extraction")]:
        result, items = grade(app, client, course, name, (0,))
        action = state(client, course, scope)["recommendation"]
        assert action["kind"] == "review_lesson"
        assert action["href"].endswith("/lessons/" + items[0]["review_lessons"][0]["id"])
        assert action["evidence_href"].endswith(f'/attempts/{result["id"]}/findings/{items[0]["id"]}')
        assert f'{result["score"]}/{result["total"]}' in action["reason"]

    cumulative, found = grade(app, client, course, "cumulative-check", (4,))
    capstone, cap = grade(app, client, course, "integrated-capstone", (2,))
    assert found[4]["objective_ids"] == cap[2]["objective_ids"] == ["vision-11"]
    scoped = state(client, course, "vision-11")["recommendation"]
    assert scoped["evidence_href"].endswith(f'/{capstone["id"]}/findings/{cap[2]["id"]}')
    assert state(client, course)["recommendation"] == scoped
    client.put(course + "/lessons/group-09/completion", json={"completed": True}).raise_for_status()
    practice = state(client, course, "vision-11")["recommendation"]
    assert practice["kind"] == "practice" and practice["href"].endswith("/lessons/group-09")
    assert practice["evidence_href"] == scoped["evidence_href"]
    assert state(client, course)["recommendation"]["href"].endswith("/lessons/integrated-capstone")
    grade(app, client, course, "integrated-capstone")
    retained = state(client, course, "vision-11")["recommendation"]
    assert retained["evidence_href"].endswith(f'/{cumulative["id"]}/findings/{found[4]["id"]}')
    grade(app, client, course, "cumulative-check")
    assert state(client, course, "vision-11")["recommendation"]["kind"] == "complete"
    assert state(client, course, "extraction")["recommendation"]["kind"] == "review_lesson"


def test_exact_delayed_miss_then_own_correction_and_deadline(app, client, base):
    course, lab_path, lab_result, attempt = linked(app, client, base)
    _, _, review = source(app, client, attempt, ("extra", "exact"))
    current = quiz(client, course, "check-text")
    assert state(client, course)["recommendation"]["deadline_at"] == current["deadline_at"]
    day = followups.today(main.now())
    schedule(client, review, "accept", 1, scheduled_date=day).raise_for_status()
    due = state(client, course)
    assert due["recommendation"]["kind"] == "due_review" and day in due["recommendation"]["reason"]
    assert due["unfinished"]["href"].endswith(current["id"])
    assigned = client.post(review + "/start", json={}).raise_for_status().json()
    correct = key(assigned["practice"]["item"])
    missed = check(client, review, not correct, 0).raise_for_status().json()
    action = state(client, course)["recommendation"]
    assert action["kind"] == "delayed_miss" and action["href"].endswith("/delayed-review/checks/1/coach")
    assert state(client, course, "text")["recommendation"]["href"].endswith(current["id"])
    future = (date.fromisoformat(day) + timedelta(days=2)).isoformat()
    moved = schedule(client, review, "reschedule", missed["revision"], scheduled_date=future).raise_for_status().json()
    action = state(client, course)["recommendation"]
    assert action["href"].endswith("/delayed-review/checks/1") and future in action["reason"]
    schedule(client, review, "reschedule", moved["revision"], scheduled_date=day).raise_for_status()
    check(client, review, correct, 1).raise_for_status()
    resumed = state(client, course)["recommendation"]
    assert resumed["href"] == due["unfinished"]["href"] and resumed["deadline_at"] == current["deadline_at"]
    assert resumed["evidence_href"].endswith("/delayed-review/checks/2") and "after a miss" in resumed["reason"]
    assert client.get(lab_path).json() == lab_result


def test_study_after_miss_offers_explicit_retry_with_original_finding(app, client, base):
    course = base.removesuffix("/foundry-lab/attempts")
    lesson = course + "/lessons/group-09/completion"
    client.put(lesson, json={"completed": True}).raise_for_status()
    _, items = grade(app, client, course, "check-vision", (0,))
    action = state(client, course, "vision")["recommendation"]
    target = items[0]["review_lessons"][0]["id"]
    assert action["kind"] == "review_lesson" and action["href"].endswith("/lessons/" + target)
    lesson = course + "/lessons/" + target + "/completion"
    client.put(lesson, json={"completed": False}).raise_for_status()
    client.put(lesson, json={"completed": True}).raise_for_status()
    before = ledger(app.state.engine)
    retry = state(client, course, "vision")["recommendation"]
    assert retry["kind"] == "practice" and retry["href"].endswith("/lessons/check-vision")
    assert retry["evidence_href"] == action["evidence_href"]
    assert ledger(app.state.engine) == before


def test_saved_reading_and_self_reported_study_without_an_objective_grade(client, base):
    course = base.removesuffix("/foundry-lab/attempts")
    client.put(course + "/position", json={"lesson_id": "group-08"}).raise_for_status()
    assert state(client, course)["unfinished"]["href"].endswith("/lessons/group-08")
    plan = state(client, course, "planning")
    assert plan["unfinished"]["href"].endswith("/lessons/group-08")
    assert plan["recommendation"]["href"].endswith("/lessons/group-01")
    client.put(course + "/lessons/group-08/completion", json={"completed": True}).raise_for_status()
    scoped = state(client, course, "vision-01")
    assert scoped["unfinished"] is None and scoped["recommendation"]["kind"] == "practice"
    assert scoped["recommendation"]["href"].endswith("/lessons/group-08")


@pytest.mark.parametrize("mistake", [False, True])
def test_completed_delay_evidence_labels_and_no_invented_credit(app, client, base, mistake):
    course, _, _, attempt = linked(app, client, base)
    _, _, review = source(app, client, attempt, ("extra", "exact"))
    retry = client.post(attempt + "/claim-practice-coach/retry", json={"expected_resume_id": None}).json()["retry_attempt_id"]
    submit(app, client, f"{course}/attempts/{retry}", ("exact", "exact"))
    schedule(client, review, "accept", 1, scheduled_date=followups.today(main.now())).raise_for_status()
    assigned = client.post(review + "/start", json={}).raise_for_status().json()
    correct = key(assigned["practice"]["item"])
    if mistake:
        check(client, review, not correct, 0).raise_for_status()
    check(client, review, correct, int(mistake)).raise_for_status()
    action = state(client, course)["recommendation"]
    assert action["kind"] == "study_lesson"
    assert ("after a miss" if mistake else "fresh first unassisted pass") in action["reason"]
    assert action["evidence_href"].endswith("/delayed-review/checks/" + str(1 + mistake))


def test_live_or_rehearsal_is_only_a_resume_link_and_expiry_is_ungraded(app, client, base, monkeypatch):
    course = base.removesuffix("/foundry-lab/attempts")
    run = start(client, base).raise_for_status().json()
    before = ledger(app.state.engine)
    coach = state(client, course)
    assert coach["recommendation"]["kind"] == "resume_lab"
    assert coach["recommendation"]["href"].endswith("/foundry-lab/" + run["id"])
    assert coach["unfinished"]["deadline_at"] == run["deadline_at"]
    vision = state(client, course, "vision")
    assert vision["recommendation"]["kind"] == "study_lesson" and vision["unfinished"] == coach["unfinished"]
    with app.state.engine.connect() as db:
        run_epoch = db.scalar(select(FoundryLabRun.deadline).where(FoundryLabRun.id == run["id"]))
    monkeypatch.setattr(main, "now", lambda: run_epoch)
    assert state(client, course)["unfinished"] is None
    assert ledger(app.state.engine) == before


def test_tied_reviews_and_first_correct_on_exhausted_pool(app, client, base):
    course, _, _, attempt = linked(app, client, base)
    day = followups.today(main.now())
    booked = []
    for _ in range(4):
        _, _, review = source(app, client, attempt, ("extra", "exact"))
        accepted = schedule(client, review, "accept", 1, scheduled_date=day).raise_for_status().json()
        attempt_id = client.post(attempt + "/claim-practice-coach/retry", json={"expected_resume_id": None}
                                 ).raise_for_status().json()["retry_attempt_id"]
        attempt = f"{course}/attempts/{attempt_id}"
        booked.append((accepted["id"], review))
    seen_marks = []
    for _, review in sorted(booked):
        action = state(client, course)["recommendation"]
        href = "#" + review.removeprefix("/v1/").replace("/claim-practice-coach/", "/coach/")
        assert action["href"] == href
        assigned = client.post(review + "/start", json={}).raise_for_status().json()["practice"]
        result = check(client, review, key(assigned["item"]), 0).raise_for_status().json()
        seen_marks.append(result["practice"]["checks"][0]["outcome"])
    assert seen_marks == ["first_unassisted", "first_unassisted", "repeat", "repeat"]
    resumed = state(client, course)["recommendation"]
    assert resumed["kind"] == "resume_assessment" and "repeat practice pass" in resumed["reason"]
    assert resumed["evidence_href"] == href + "/checks/1"
