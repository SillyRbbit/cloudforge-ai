"""A learner can defer a due review across both AI-103 review families without rescheduling it."""
from cloudforge import criterion_practice, followups, main
from test_ai103_coach import command
from test_ai103_decisions import grade
from test_delayed_claim import schedule, source
from test_foundry_claim_coach import linked
from test_foundry_claim_practice import quiz
from test_foundry_lab import base


def test_mixed_reviews_tie_break_scope_and_session_deferral(app, client, base):
    course, _, _, attempt = linked(app, client, base)
    _, _, claim_path = source(app, client, attempt, ("extra", "exact"))
    today = followups.today(main.now())
    schedule(client, claim_path, "accept", 1, scheduled_date=today).raise_for_status()
    submitted, items = grade(app, client, course, "check-vision", (0,))
    item = items[0]
    path = f'{course}/attempts/{submitted["id"]}/findings/{item["id"]}/criterion-practice'
    started = client.post(path, json={"command": "start", "revision": 0}).raise_for_status().json()
    answer = criterion_practice.fixtures()["criteria"][item["item_id"]]["immediate"]["answer"]
    checked = client.post(path, json={"command": "check", "revision": started["revision"], "answer": answer}).raise_for_status().json()
    client.post(path, json={"command": "accept", "revision": checked["revision"], "scheduled_date": today}).raise_for_status()
    plan_path = course + "/study-plan"
    plan = client.get(plan_path).raise_for_status().json()
    criterion, = plan["criterion_reviews"]
    claim, = plan["claim_reviews"]
    coach = course + "/coach"
    draft = quiz(client, course, "check-text")
    text = client.get(coach, params={"scope": "text"}).raise_for_status().json()
    active = client.post(coach + "?scope=text", json=command(text, "start")).raise_for_status().json()["active"]
    assert active["deadline_at"] == draft["deadline_at"]
    vision = client.get(coach, params={"scope": "vision"}).raise_for_status().json()
    assert vision["recommendation"]["href"] == criterion["href"]
    original = client.get(coach).raise_for_status().json()
    target = original["recommendation"]["href"]
    assert (target == criterion["href"]) == (criterion["id"] < claim["id"])
    assert original["can_defer"] and not original["has_deferrals"]
    following = client.post(coach, json=command(original, "defer")).raise_for_status().json()
    assert following["recommendation"]["href"] != target and following["can_defer"]
    assert following["active"] == active and following["has_deferrals"]
    assert client.post(coach, json=command(original, "defer")).status_code == 409
    deferred = client.post(coach, json=command(following, "defer")).raise_for_status().json()
    assert not deferred["can_defer"] and deferred["has_deferrals"] and deferred["active"] == active
    assert deferred["unfinished"]["deadline_at"] == draft["deadline_at"]
    assert client.get(coach).json() == deferred
    ended = client.post(coach, json=command(deferred, "end")).raise_for_status().json()
    assert not ended["has_deferrals"] and ended["recommendation"] == original["recommendation"]
    assert client.get(plan_path).json() == plan
