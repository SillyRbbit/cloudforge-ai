"""Objective projections on disposable ledgers; terminal observations are synthetic fixtures."""
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from cloudforge import coach, main, service_case
from cloudforge.database import write_session
from cloudforge.models import AuthSession, LivePractical, User
from test_followups import advance, schedule
from test_live_lab import URL as LIVE, current, local
from test_live_practical import graded_retry, practical_success, ready
from test_live_storage import storage_success
from test_network_followups import check_review, end, metrics_policy, offer_policy
from test_note_practice import start as start_note, submit as predict
from test_outage import start as start_outage, submit as check_outage, solution
from test_selector_notes import check as check_selector, save as save_note
from test_service_case import URL as SERVICE, document, saved_check
from test_storage_practice import accept, miss_path


def detail(client, objective):
    return client.get(f"/v1/objectives/{objective}/evidence").raise_for_status().json()


def by_id(view):
    return {i["id"]: i for i in view["items"]}


def test_empty_coverage_auth_scope_and_no_writes(client, app):
    engine = app.state.engine
    statements = []
    def collect(conn, cursor, statement, parameters, context, many):
        statements.append(statement)
    event.listen(engine, "before_cursor_execute", collect)
    try:
        for objective in (coach.TROUBLE, coach.NETWORKING, "storage-03"):
            first = detail(client, objective)
            assert first == detail(client, objective)
            assert first["items"] == [] and first["remaining"]
            coverage = first["coverage"]
            assert coverage["lesson_count"] == len(coverage["lessons"]) > 0
            assert first["next_action"]["href"] == coverage["lessons"][0]["href"]
        assert client.get("/v1/objectives/workloads-02/evidence").status_code == 404
    finally:
        event.remove(engine, "before_cursor_execute", collect)
    assert all(s.lstrip().upper().startswith("SELECT") for s in statements)
    _, saved = saved_check(client, document({"tier": "api"}), "selector")
    assert len(detail(client, coach.TROUBLE)["items"]) == 1
    with write_session(engine) as db:
        db.add(User(id="isolated", owner_slot=2, email="other@example.test", display_name="Other", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("second-session"), csrf_token="csrf", user_id="isolated",
                           expires_at=main.now() + 600))
    with TestClient(app) as other:
        assert other.get("/v1/objectives/troubleshooting-05/evidence").status_code == 401
        other.cookies.set(main.COOKIE, "second-session")
        assert detail(other, coach.TROUBLE)["items"] == []
        assert other.get("/v1/exercise-results/" + saved["id"]).status_code == 404


def test_network_original_repair_and_fresh_delayed_result(client, advance):
    review, miss, repaired = offer_policy(client, hinted=True)
    schedule(client, review).raise_for_status()
    end(client, coach.NETWORKING)
    advance(3)
    due = detail(client, coach.NETWORKING)
    assert due["next_action"]["href"] == "#coach-review/" + review["id"]
    first, _ = check_review(client, review, metrics_policy())
    rows = by_id(detail(client, coach.NETWORKING))
    failure = rows["exercise:" + miss["id"]]
    repair = rows["exercise:" + repaired["id"]]
    delayed = rows["exercise:" + first["id"]]
    assert failure["resolved_by"]["href"] == repair["href"]
    assert failure["assistance"] == "Help requested for this miss" and failure["finding"] == "miss"
    assert repair["assistance"] == "Assistance used" and repair["outcome"] == "Assisted repair"
    assert delayed["outcome"] == "First unassisted pass" and delayed["related"][0]["href"] == repair["href"]
    assert delayed["href"] == f"#coach-review/{review['id']}/result/{first['id']}"
    assert all(row["kind"] == "manifest" for row in rows.values())


def test_supplied_snapshots_preserve_source_and_hinted_repair(client):
    miss = check_selector(client, {"tier": "backend"})
    practice = start_note(client, save_note(client, miss))
    wrong = predict(client, practice, ["ledger-preview"])
    passed = predict(client, wrong, [])
    client.post(SERVICE + "/hint", json={"exercise_revision": 1, "result_id": miss["id"]}).raise_for_status()
    before = by_id(detail(client, coach.TROUBLE))
    checked = before["exercise:" + miss["id"]]
    assert checked["resolved_by"] is None  # A correct prediction did not repair the submitted Service.
    result = before["prediction:" + passed["results"][0]["id"]]
    assert result["related"][0]["href"] == checked["href"] and result["outcome"] == "Correct retry"
    revision = client.get(SERVICE).json()["draft"]["revision"]
    _, repaired = saved_check(client, document({"tier": "api"}), "selector", revision)
    after = by_id(detail(client, coach.TROUBLE))
    assert after[checked["id"]]["resolved_by"]["href"].endswith(repaired["id"])
    assert after["exercise:" + repaired["id"]]["outcome"] == "Hinted repair"
    assert all(row["kind"] == "snapshot" for row in after.values())
    for private in ("starter_manifest", "PodList", "targetRef", "correct_option_id", "intended_pods"):
        assert private not in str(after)


def test_neutral_assigned_checkpoint_and_checked_cause(client):
    first = start_outage(client)
    for obj in (coach.NETWORKING, coach.TROUBLE):
        view = detail(client, obj)
        assert view["next_action"]["href"] == "#checkpoint/" + first["id"] and not view["items"]
    missed = check_outage(client, first)
    for obj in (coach.NETWORKING, coach.TROUBLE):
        assert "checkpoint:" + missed["id"] in by_id(detail(client, obj))
    graded = check_outage(client, solution(client, first))
    assert graded["outcome"] == "unassisted_repair"
    troubleshooting = by_id(detail(client, coach.TROUBLE))
    assert troubleshooting["checkpoint:" + missed["id"]]["resolved_by"]["href"].endswith(graded["id"])
    assert not detail(client, coach.NETWORKING)["items"]


def test_live_link_readback_cleanup_historical_resolution_and_newer_miss(ready):
    engine, browser, _, harbor = ready
    browser.post(f"{LIVE}/{harbor}/hint", json={}).raise_for_status()
    practical_success(engine, harbor, "submit", miss="volume")
    source = current(browser, harbor)["practical"]["result"]
    guided = accept(browser, miss_path(browser, harbor)).raise_for_status().json()["storage_run_id"]
    for stage in ("preflight", "write", "replace", "cleanup"):
        storage_success(engine, guided, stage)
    value = detail(browser, "storage-03")
    original_id = "timed:" + source["event_id"] + ":volume"
    original = by_id(value)[original_id]
    assert original["assistance"] == "Hint requested" and original["resolved_by"] is None
    related = {r["label"]: r["href"] for r in original["related"]}
    by_href = {r["href"]: r for r in value["items"]}
    assert by_href[related["Guided readback"]]["kind"] == "guided_live"
    assert by_href[related["Guided cleanup"]]["kind"] == "cleanup"
    orchard = graded_retry(engine, browser, harbor)
    orchard_event = current(browser, orchard)["practical"]["result"]["event_id"]
    repeat = graded_retry(engine, browser, orchard, miss="volume")
    latest = current(browser, repeat)["practical"]["result"]["event_id"]
    rows = by_id(detail(browser, "storage-03"))
    assert rows[original_id]["resolved_by"]["href"] == rows["timed:" + orchard_event + ":volume"]["href"]
    assert rows["timed:" + orchard_event + ":volume"]["exposure"] == "Retry variant"
    assert rows["timed:" + latest + ":volume"]["finding"] == "miss"
    assert rows["timed:" + latest + ":volume"]["resolved_by"] is None
    assert rows["timed:" + latest + ":volume"]["exposure"] == "Repeat variant"
    assert "2/3" in original["detail"] and "emptydir" in original["detail"].lower()
    assert "api_endpoint" not in str(rows) and "cloudforge-" + guided not in str(rows)
    assert source == current(browser, harbor)["practical"]["result"]


def test_elapsed_deadline_is_read_only_and_exact_cleanup_available(ready):
    engine, browser, _, run_id = ready
    with write_session(engine) as db:
        db.get(LivePractical, run_id).deadline = main.now() - 1
    view = detail(browser, "storage-03")
    assert view == detail(browser, "storage-03")
    assert [i["finding"] for i in view["items"]] == ["ungraded"]
    assert view["next_action"]["href"] == "#live-practical/" + run_id and "cleanup" in view["next_action"]["label"]
    with engine.connect() as conn:
        assert conn.scalar(select(LivePractical.expired_at).where(LivePractical.run_id == run_id)) is None
