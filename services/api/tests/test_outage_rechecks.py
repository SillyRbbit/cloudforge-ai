"""Exercise the mixed-objective delayed checkpoint through the account API."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from cloudforge import coach, main, outage
from cloudforge.database import initialize
from cloudforge.models import OutageCheckedResult
from conftest import ORIGIN, anonymous_client
from test_coach import check, post
from test_coach_scopes import policy, saved, start as start_coach
from test_followups import URL, advance, make_offer, read, schedule
from test_network_followups import check_review, end, metrics_policy, offer_policy
from test_outage import BASE, path, save, see, solution, start, submit


def original_repair(client, after=None, hinted=False):
    run = start(client, after)
    miss = submit(client, run)
    if hinted:
        run = client.post(path(run) + "/hint", json={"result_id": miss["id"]}).raise_for_status().json()
    repaired = submit(client, solution(client, run))
    review = client.get(URL + "/" + repaired["id"]).raise_for_status().json()
    assert review["source_miss_id"] == miss["id"] and review["source_run_id"] == run["id"]
    return run, miss, repaired, review


def open_review(client, review):
    return client.post(URL + "/" + review["id"] + "/checkpoint")


def delayed_solution(client, run):
    service = run["case_id"] == "outage-03"
    resource = "service" if service else "policy"
    seen = see(client, run, "endpointslice" if service else "policy")
    doc = yaml.safe_load(run["starters"][resource])
    if service:
        doc["spec"]["selector"] = {"plane": "request"}
    else:
        doc["spec"]["ingress"][0]["from"] = [{"podSelector": {"matchLabels": {"client": "reports"}}}]
    return save(client, seen, diagnosis=resource, resource=resource, manifest=yaml.safe_dump(doc),
                observation="endpoints" if service else "ingress")


def test_concurrent_accept_open_and_exact_resume_after_rescheduling_and_restart(client, app, advance, monkeypatch):
    original, miss, repair, offer = original_repair(client, hinted=True)
    assert "diagnosis" in offer["reason"] and "with a requested hint" in offer["reason"] and "3/3" in offer["reason"]
    assert offer["kind"] == "outage" and "run_id" not in offer and offer["exercise_id"] is None
    assert offer["suggested_date"] == (date.fromtimestamp(main.now()) + timedelta(days=3)).isoformat()
    assert open_review(client, offer).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as workers:
        scheduled = list(workers.map(lambda _: schedule(client, offer).raise_for_status().json(), range(2)))
    assert scheduled[0] == scheduled[1] and client.get(URL).json()["reviews"] == [scheduled[0]]
    assert open_review(client, offer).status_code == 409
    advance(3)
    with ThreadPoolExecutor(max_workers=2) as workers:
        assigned = list(workers.map(lambda _: open_review(client, offer).raise_for_status().json(), range(2)))
    run = assigned[0]
    assert assigned[1] == run and run["review_id"] == offer["id"] and "answer" not in run and "routing" not in run
    assert all(record["id"] != run["id"] for record in client.get(BASE).json()["runs"])
    paused = save(client, run, manifest="# keep this edit")
    next_day = (date.fromtimestamp(main.now()) + timedelta(days=1)).isoformat()
    moved = schedule(client, read(client, offer), "reschedule", scheduled_date=next_day).raise_for_status().json()
    assert not moved["available"] and moved["run_id"] == run["id"]
    assert client.get(path(run)).status_code == open_review(client, offer).status_code == 409
    assert client.post(path(run)+"/check", json={"draft_revision": paused["draft"]["revision"]}).status_code == 409
    advance(4)
    original_loader = outage.load_cases
    def updated(directory=outage.CATALOG):
        cases = original_loader(directory)
        if directory == outage.RECHECK_CATALOG:
            for item in cases.values():
                item.update(revision=2, ticket="Updated ticket")
        return cases
    monkeypatch.setattr(outage, "load_cases", updated)
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert open_review(viewer, offer).raise_for_status().json() == paused
            assert viewer.get(path(run)).json() == paused
            assert read(viewer, offer)["scheduled_date"] == next_day
            for result in (repair, miss):
                assert viewer.get(path(original)+"/results/"+result["id"]).json() == result
    finally:
        restarted.state.engine.dispose()


def test_two_unseen_then_repeat_preserve_all_results_and_offer_only_on_original_repairs(client, advance):
    offers = []
    after = None
    for _ in range(3):
        original, miss, repair, offer = original_repair(client, after)
        assert "without requesting a hint" in offer["reason"]
        after = original["id"]
        offers.append(schedule(client, offer).raise_for_status().json())
    advance(3)
    assignments = []
    for i, offer in enumerate(sorted(offers, key=lambda invitation: invitation["id"])):
        run = open_review(client, offer).raise_for_status().json()
        assignments.append(run)
        if i == 0:
            dashboard = start_coach(client, coach.DASHBOARD)
            assert dashboard["target_id"] == offer["id"] and dashboard["due_review"]["kind"] == "outage"
        if i:
            miss = submit(client, run)
            pending = read(client, offer)
            assert pending["status"] == "needs_repair" and pending["first_result_id"] == miss["id"]
            assert pending["recommendation"] == miss["recommendation"]
            run = client.post(path(run) + "/hint", json={"result_id": miss["id"]}).raise_for_status().json()
        checked = delayed_solution(client, run)
        result = submit(client, checked)
        assert (result["score"], result["total"], result["label"]) == (3, 3, "manifest checked")
        assert result["outcome"] == ["first_unassisted", "hinted_repair", "practice_pass"][i]
        assert result["review_id"] == offer["id"] and len(result["hints"]) == int(bool(i))
        completed = read(client, offer)
        assert completed["last_result_id"] == result["id"] and completed["outcome"] == result["outcome"]
        if i == 0:
            last = saved(client, session_id=dashboard["id"])["last_review"]
            assert (last["id"], last["run_id"], last["result_id"], last["outcome"]) == (
                offer["id"], run["id"], result["id"], "first_unassisted")
        assert submit(client, checked) == result and read(client, offer) == completed
        assert client.get(path(run)+"/results/"+result["id"]).json() == result
        assert client.get(URL+"/"+result["id"]).status_code == 404
    assert {row["case_id"] for row in assignments[:2]} == {"outage-03", "outage-04"}
    assert len({row["id"] for row in assignments}) == 3
    assert all(row["ticket"] == assignments[0]["ticket"] for row in assignments)
    assert len(client.get(URL).json()["reviews"]) == 3
    assert client.get(BASE).json()["runs"][0]["id"] == after


def test_concurrent_exposure_cannot_launder_a_repeat_into_a_first_pass(client, advance):
    original = None
    offers = []
    for _ in range(3):
        original, _, _, offer = original_repair(client, original and original["id"])
        offers.append(schedule(client, offer).raise_for_status().json())
    advance(3)
    a, b, repeated = [open_review(client, offer).raise_for_status().json() for offer in offers]
    source = a if a["case_id"] == repeated["case_id"] else b
    assert submit(client, delayed_solution(client, repeated))["outcome"] == "practice_pass"
    assert submit(client, delayed_solution(client, source))["outcome"] == "practice_pass"


def test_dashboard_mixed_order_scope_deferral_and_unfinished_session(client, advance):
    exercise = schedule(client, make_offer(client)).raise_for_status().json()
    held = start_coach(client, coach.DASHBOARD)
    held = post(client, held, "redirect", target="lesson").raise_for_status().json()["session"]
    _, _, _, offer = original_repair(client)
    delayed = schedule(client, offer).raise_for_status().json()
    assert delayed["scheduled_date"] == exercise["scheduled_date"]
    advance(3)
    current = saved(client, session_id=held["id"])
    ordered = sorted([exercise["id"], delayed["id"]])
    assert current["action"] == "lesson" and current["target_id"] == held["target_id"]
    assert current["due_review"]["id"] == ordered[0]
    assert start_coach(client, coach.NETWORKING)["action"] != "followup"
    assert start_coach(client, coach.TROUBLE)["action"] != "followup"
    assert start_coach(client, coach.WORKLOADS)["due_review"]["id"] == exercise["id"]
    selected = post(client, current, "switch_review", review_id=ordered[0]).raise_for_status().json()["session"]
    assert selected["action"] == "followup" and selected["target_id"] == ordered[0]
    deferred = post(client, selected, "defer_review", review_id=ordered[0]).raise_for_status().json()["session"]
    assert deferred["due_review"]["id"] == ordered[1] and deferred["action"] == "lesson"
    assert read(client, offer)["scheduled_date"] == delayed["scheduled_date"]


def test_skip_is_ineligible_and_first_unassisted_original_has_no_offer(client, app, advance):
    first = start(client)
    passed = submit(client, solution(client, first))
    assert passed["outcome"] == "first_unassisted" and client.get(URL).json()["reviews"] == []
    _, _, _, offer = original_repair(client, first["id"])
    assert schedule(client, offer, "skip").json()["status"] == "skipped"
    advance(4)
    assert start_coach(client, coach.DASHBOARD)["action"] != "followup"
    assert open_review(client, offer).status_code == 409
    with anonymous_client(app) as signed_out:
        assert open_review(signed_out, offer).status_code == 401
    assert client.post(URL+"/"+offer["id"]+"/checkpoint", headers={"X-CSRF-Token":"bad"}).status_code == 403


def test_schema_seven_upgrade_preserves_old_checkpoints_without_retrospective_offers(client, app):
    run = start(client)
    checked = submit(client, solution(client, run))
    with app.state.engine.begin() as db:
        db.execute(text("DROP TABLE outage_reviews"))
        db.execute(text("UPDATE schema_version SET version = 7 WHERE id=1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    assert client.get(path(run)+"/results/"+checked["id"]).json() == checked
    assert client.get(URL).json() == {"reviews":[]}

def test_delayed_network_success_changes_the_dashboard_objective_but_not_map_sessions(client, advance, app):
    check(client, coach.SECRET)
    original, _, _, first_offer = original_repair(client)
    other = start(client, original["id"])
    submit(client, solution(client, other))
    _, _, _, second_offer = original_repair(client, other["id"])
    assert first_offer["objective_id"] == second_offer["objective_id"] == coach.TROUBLE
    for offer in (first_offer, second_offer):
        schedule(client, offer).raise_for_status()

    initial = start_coach(client, coach.DASHBOARD)
    assert initial["objective_id"] == coach.NETWORKING
    end(client, coach.DASHBOARD)
    scoped = start_coach(client, coach.NETWORKING)
    advance(3)
    for offer in (first_offer, second_offer):
        run = open_review(client, offer).raise_for_status().json()
        if run["case_id"] == "outage-03":
            miss = submit(client, run)
            run = client.post(path(run) + "/hint", json={"result_id": miss["id"]}).raise_for_status().json()
            assert submit(client, delayed_solution(client, run))["outcome"] == "hinted_repair"
        else:
            result = submit(client, delayed_solution(client, run))
            assert result["outcome"] == "first_unassisted"
            proof = {"kind": "delayed_review", "objective_id": coach.NETWORKING, "run_id": run["id"],
                     "review_id": offer["id"], "result_id": result["id"], "exercise_id": None, "score": 3, "total": 3,
                     "outcome": "first_unassisted"}
    # Simulate a previously published result whose immutable snapshot predates check timestamps.
    with Session(app.state.engine) as db:
        old = db.get(OutageCheckedResult, proof["result_id"])
        assert "checked_at" in old.snapshot
        old.snapshot = {key: value for key, value in old.snapshot.items() if key != "checked_at"}
        db.commit()
    changed = start_coach(client, coach.DASHBOARD)
    assert changed["objective_id"] == coach.TROUBLE and changed["evidence"] == [proof]
    assert "NetworkPolicy outage recheck" in changed["reason"] and "3/3" in changed["reason"]
    assert start_coach(client, coach.NETWORKING) == scoped
    newer = policy(client, False)
    held = start_coach(client, coach.DASHBOARD)
    assert held["reason"] == changed["reason"] and held["evidence"] == [proof]
    assert held["activity_candidate"]["evidence"][0]["result_id"] == newer["id"]


@pytest.mark.parametrize("ordinary_first", [False, True])
def test_fresh_ordinary_and_outage_evidence_follow_the_durable_check_order(client, advance, ordinary_first):
    ordinary, _, _ = offer_policy(client)
    original, _, _, offer = original_repair(client)
    last_original, _, _, second = original_repair(client, original["id"])
    for review in (offer, second):
        schedule(client, review).raise_for_status()
    scheduled = schedule(client, ordinary).raise_for_status().json()
    if not ordinary_first:
        later = (date.fromisoformat(scheduled["scheduled_date"]) + timedelta(days=3)).isoformat()
        schedule(client, scheduled, "reschedule", scheduled_date=later).raise_for_status()
    advance(3)
    if ordinary_first:
        fresh, _ = check_review(client, ordinary, metrics_policy())
    runs = sorted([open_review(client, review).raise_for_status().json() for review in (offer, second)],
                  key=lambda run: run["case_id"])
    for day, run in enumerate(runs, 4):
        advance(day)
        missed = submit(client, run)
        if run["case_id"] == "outage-04":
            checked = client.post(path(run) + "/hint", json={"result_id": missed["id"]}).raise_for_status().json()
            repaired = submit(client, delayed_solution(client, checked))
            assert repaired["outcome"] == "hinted_repair"
        else:
            assert submit(client, delayed_solution(client, run))["outcome"] == "unassisted_repair"
    if ordinary_first:
        result = start_coach(client, coach.DASHBOARD)
    else:
        held = start_coach(client, coach.DASHBOARD)
        assert held["evidence"][0]["result_id"] == repaired["id"]
        advance(6)
        fresh, _ = check_review(client, ordinary, metrics_policy())
        current = start_coach(client, coach.DASHBOARD)
        assert current["evidence"] == held["evidence"] and current["reason"] == held["reason"]
        candidate = current["activity_candidate"]
        assert candidate["target_id"] == held["target_id"] and candidate["evidence"][0]["result_id"] == fresh["id"]
        result = post(client, current, "switch_activity").raise_for_status().json()["session"]
    assert result["objective_id"] == coach.WORKLOADS
    ordered = [(item["result_id"], item["outcome"]) for item in result["evidence"]]
    if ordinary_first:
        assert ordered == [(repaired["id"], "hinted_repair"), (fresh["id"], "first_unassisted")]
        assert "requested hint" in result["reason"] and "earlier fresh first pass" in result["reason"]
    else:
        assert ordered == [(fresh["id"], "first_unassisted")]
        assert "5/5" in result["reason"] and "fresh first pass" in result["reason"]

    advance(7)
    new_run = start(client, last_original["id"])
    newest = submit(client, solution(client, new_run))
    candidate = start_coach(client, coach.DASHBOARD)["activity_candidate"]
    assert candidate["evidence"][0]["result_id"] == newest["id"] and "3/3" in candidate["reason"]
    assert candidate["evidence"][1:] == result["evidence"]
