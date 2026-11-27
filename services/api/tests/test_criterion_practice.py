"""Exercise the reviewed remediation mapping through real release-3 assessment submissions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, date

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from cloudforge import criterion_practice as practice, followups, main
from cloudforge.ai103_decisions import FORMS
from cloudforge.database import SCHEMA_VERSION, initialize, write_session
from cloudforge.models import Attempt, AuthSession, CriterionAssignment, CriterionPractice, SchemaVersion, User
from conftest import ORIGIN
from test_foundry_claim_practice import ledger, quiz
from test_foundry_lab import base


def course_path(base):
    return base.removesuffix("/foundry-lab/attempts")


def finding(course, attempt, item):
    return f'{course}/attempts/{attempt["id"]}/findings/{item["id"]}/criterion-practice'


def submitted(client, course, form):
    exam = quiz(client, course, form)
    return client.post(f'{course}/attempts/{exam["id"]}/submit',
                       json={"revision": exam["revision"]}).raise_for_status().json()


def command(client, path, view, name, **fields):
    return client.post(path, json=dict(command=name, revision=view["revision"], **fields)).raise_for_status().json()


def legacy_rows(engine):
    data = ledger(engine)
    del data[CriterionAssignment.__tablename__], data[CriterionPractice.__tablename__]
    return data


def test_all_real_criteria_both_variants_each_answer_grade_and_privacy(app, client, base):
    course = course_path(base)
    bank = practice.fixtures()["criteria"]
    assert len(bank) == 23
    paths = {}
    for form in sorted(FORMS):
        exam = submitted(client, course, form)
        assert exam["score"] == 0
        for item in exam["questions"]:
            assert item["item_id"] not in paths
            paths[item["item_id"]] = finding(course, exam, item)
    assert paths.keys() == bank.keys()
    before = legacy_rows(app.state.engine)
    day = followups.today(main.now())
    all_items = set()
    for source_id, path in paths.items():
        ready = client.get(path).raise_for_status().json()
        assert ready["item"] is ready["hint"] is ready["review"] is None
        assert ready["source_item_id"] == source_id and ready["objective_id"] == bank[source_id]["objective_id"]
        for phase in ("immediate", "delayed"):
            item = bank[source_id][phase]
            assert item["id"] not in all_items
            all_items.add(item["id"])
            url = path + "?phase=" + phase
            view = command(client, url, ready, "start")
            assert view["item"] == {field: item[field] for field in ("id", "revision", "scenario", "prompt", "options")}
            assert view["prior_exposure"] is False and not view["hint"] and not view["checks"]
            assert item["hint"] not in str(view) and item["explanation"] not in str(view)
            for distractor in [o["id"] for o in item["options"] if o["id"] != item["answer"]]:
                view = command(client, url, view, "check", answer=distractor)
                assert view["checks"][-1]["outcome"] == "incorrect"
            view = command(client, url, view, "check", answer=item["answer"])
            assert view["checks"][-1]["outcome"] == "correction"
            assert view["checks"][-1]["explanation"] == item["explanation"]
            if phase == "immediate":
                assert view["review"]["status"] == "offered"
                ready = command(client, url, view, "accept", scheduled_date=day)
            else:
                assert view["review"]["status"] == "completed"
    assert len(all_items) == 46
    assert legacy_rows(app.state.engine) == before


def test_parallel_replays_hint_history_due_date_freshness_and_repeat(app, client, base, monkeypatch):
    clock = main.now()
    monkeypatch.setattr(main, "now", lambda: clock)
    course = course_path(base)
    exam = submitted(client, course, "check-vision")
    item = exam["questions"][0]
    path = finding(course, exam, item)
    bank = practice.fixtures()["criteria"][item["item_id"]]
    delayed = path + "?phase=delayed"
    initial = client.get(path).raise_for_status().json()

    def both(path, view, name, **fields):
        def send(_):
            with TestClient(app, cookies=client.cookies, headers=client.headers) as parallel:
                return command(parallel, path, view, name, **fields)
        with ThreadPoolExecutor(2) as pool:
            left, right = pool.map(send, range(2))
        assert left == right
        return left

    started = both(path, initial, "start")
    assert client.post(path, json=dict(command="check", revision=started["revision"], answer="foreign")).status_code == 422
    wrong = next(o["id"] for o in bank["immediate"]["options"] if o["id"] != bank["immediate"]["answer"])
    missed = both(path, started, "check", answer=wrong)
    assert missed["checks"][0]["hint_used"] is False
    assert client.post(path, json=dict(command="check", revision=started["revision"],
                       answer=bank["immediate"]["answer"])).status_code == 409
    hinted = both(path, missed, "hint")
    assert hinted["hint"] == bank["immediate"]["hint"] and hinted["checks"] == missed["checks"]
    fixed = both(path, hinted, "check", answer=bank["immediate"]["answer"])
    assert [(c["number"], c["outcome"], c["hint_used"]) for c in fixed["checks"]] == [
        (1, "incorrect", False), (2, "correction", True)]
    scheduled = both(path, fixed, "accept")
    today = date.fromisoformat(followups.today(clock))
    assert scheduled["review"]["scheduled_date"] == (today + timedelta(days=3)).isoformat()
    assert client.post(delayed, json=dict(command="start", revision=scheduled["revision"])).status_code == 409
    rescheduled = command(client, delayed, scheduled, "reschedule", scheduled_date=today.isoformat())
    fresh = command(client, delayed, rescheduled, "start")
    result = command(client, delayed, fresh, "check", answer=bank["delayed"]["answer"])
    assert result["checks"][0]["outcome"] == "first_unassisted" and result["checks"][0]["hint_used"] is False
    assert result["review"]["id"] == fixed["review"]["id"] and result["review"]["status"] == "completed"
    later_exam = submitted(client, course, "check-vision")
    repeated_item = next(i for i in later_exam["questions"] if i["item_id"] == item["item_id"])
    later = finding(course, later_exam, repeated_item)
    repeat = command(client, later, {"revision": 0}, "start")
    assert repeat["prior_exposure"] and repeat["item"] == started["item"]
    repeat = command(client, later, repeat, "check", answer=bank["immediate"]["answer"])
    assert repeat["checks"][-1]["outcome"] == "repeat"
    repeat = command(client, later, repeat, "accept", scheduled_date=today.isoformat())
    later_delayed = later + "?phase=delayed"
    repeat = command(client, later_delayed, repeat, "start")
    repeat = command(client, later_delayed, repeat, "check", answer=bank["delayed"]["answer"])
    assert repeat["checks"][0]["outcome"] == "repeat"
    reopened = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(reopened, cookies=client.cookies, headers=client.headers) as restarted:
            assert restarted.get(delayed).raise_for_status().json() == result
            assert restarted.get(path).raise_for_status().json()["checks"] == fixed["checks"]
            assert restarted.get(later_delayed).raise_for_status().json() == repeat
    finally:
        reopened.state.engine.dispose()


def test_scoping_ineligible_sources_and_schema27_upgrade(app, client, base):
    course = course_path(base)
    exam = quiz(client, course, "integrated-capstone")
    correct_item, missed_item = exam["questions"][:2]
    path = finding(course, exam, missed_item)
    assert client.get(path).status_code == 404
    with Session(app.state.engine) as db:
        answer = next(q for q in db.get(Attempt, exam["id"]).snapshot if q["id"] == correct_item["id"])["correct_option_id"]
    saved = client.put(f'{course}/attempts/{exam["id"]}/responses/{correct_item["id"]}',
                       json={"revision": exam["revision"], "option_id": answer}).raise_for_status().json()
    result = client.post(f'{course}/attempts/{exam["id"]}/submit', json={"revision": saved["revision"]}).raise_for_status().json()
    assert result["score"] == 1 and client.get(finding(course, exam, correct_item)).status_code == 404
    unrelated = submitted(client, course, "supported-claims")
    assert client.get(finding(course, unrelated, unrelated["questions"][0])).status_code == 404
    with write_session(app.state.engine) as db:
        db.add(User(id="criterion-peer", owner_slot=2, email="other@example.org", display_name="Other", password_hash="test"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("criterion-other-session"), csrf_token="peer-csrf",
                           user_id="criterion-peer", expires_at=main.now() + 600))
    with TestClient(app) as peer:
        assert peer.get(path).status_code == 401
        peer.cookies.set(main.COOKIE, "criterion-other-session")
        peer.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "peer-csrf"})
        assert peer.get(path).status_code == 404
        assert peer.post(path, json={"command": "start", "revision": 0}).status_code == 404
    assert client.post(path, json={"command": "start", "revision": 0}, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    before = legacy_rows(app.state.engine)
    with app.state.engine.begin() as conn:
        CriterionAssignment.__table__.drop(conn)
        CriterionPractice.__table__.drop(conn)
        conn.execute(text("UPDATE schema_version SET version=27 WHERE id=1"))
    initialize(app.state.engine)
    with Session(app.state.engine) as db:
        assert db.scalar(select(SchemaVersion.version)) == SCHEMA_VERSION
    assert legacy_rows(app.state.engine) == before
    began = command(client, path, {"revision": 0}, "start")
    hinted = command(client, path, began, "hint")
    bank = practice.fixtures()["criteria"][missed_item["item_id"]]
    graded = command(client, path, hinted, "check", answer=bank["immediate"]["answer"])
    assert graded["checks"][0]["outcome"] == "assisted" and graded["checks"][0]["hint_used"]
    skipped = command(client, path, graded, "skip")
    assert skipped["review"]["status"] == "skipped" and skipped["review"]["scheduled_date"] is None


def test_historical_assignment_keeps_its_pair_without_reselecting_from_current_bank(client, base, monkeypatch):
    course = course_path(base)
    exam = submitted(client, course, "check-text")
    item = exam["questions"][0]
    path = finding(course, exam, item)
    bank = practice.fixtures()["criteria"][item["item_id"]]
    immediate = command(client, path, {"revision": 0}, "start")
    monkeypatch.setattr(practice, "fixtures", lambda: {"revision": 2, "criteria": {}})
    assert client.get(path).raise_for_status().json() == immediate
    checked = command(client, path, immediate, "check", answer=bank["immediate"]["answer"])
    assert checked["checks"][0]["explanation"] == bank["immediate"]["explanation"]
    scheduled = command(client, path, checked, "accept", scheduled_date=followups.today(main.now()))
    delayed = command(client, path + "?phase=delayed", scheduled, "start")
    assert delayed["item"]["id"] == bank["delayed"]["id"] and delayed["item"]["revision"] == bank["delayed"]["revision"]


def test_unreviewed_asset_cannot_start_new_practice_or_change_saved_work(app, client, base, monkeypatch):
    course = course_path(base)
    attempt = submitted(client, course, "check-gen")
    first, second = [finding(course, attempt, item) for item in attempt["questions"]]
    frozen = command(client, first, {"revision": 0}, "start")
    practice.fixtures.cache_clear()
    monkeypatch.setattr(practice, "REVIEWED_V1_SHA256", "0" * 64)
    assert client.get(first).raise_for_status().json() == frozen
    denied = client.post(second, json={"command": "start", "revision": 0})
    assert denied.status_code == 503 and "scenario" not in denied.json()
