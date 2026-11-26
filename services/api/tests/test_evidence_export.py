"""Portable CKA evidence pair exports using disposable, synthetic timed observations."""
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from cloudforge import main
from cloudforge.database import write_session
from cloudforge.models import AuthSession, Enrollment, LiveLabEvent, LiveLabRun, LivePractical, User
from conftest import ORIGIN
from test_live_lab import URL, current, local
from test_live_practical import graded_retry, practical_success, ready

OBJECTIVES = {"service": "troubleshooting-05", "policy": "networking-02", "volume": "storage-03"}
FINDING_KEYS = {"finding", "provenance", "observation"}
PROVENANCE = {"event_id", "attempt_number", "variant", "checked_at", "fixture_revision", "adapter_id",
              "adapter_revision", "package_revision", "assistance", "prior_exposure", "attempt_outcome"}


def path(requirement, action):
    return f"/v1/objectives/{OBJECTIVES[requirement]}/evidence/export/{action}"


def item(event_id, requirement):
    return f"timed:{event_id}:{requirement}"


def create_pair(ready, requirement="volume"):
    engine, browser, _, harbor = ready
    browser.post(f"{URL}/{harbor}/hint", json={}).raise_for_status()
    practical_success(engine, harbor, "submit", miss=requirement)
    orchard = graded_retry(engine, browser, harbor)
    miss = current(browser, harbor)["practical"]["result"]["event_id"]
    resolution = current(browser, orchard)["practical"]["result"]["event_id"]
    return harbor, orchard, {"miss_id": item(miss, requirement), "resolution_id": item(resolution, requirement)}


def preview(browser, pair, requirement="volume"):
    return browser.post(path(requirement, "preview"), json=pair).raise_for_status().json()


def download(browser, pair, token, requirement="volume"):
    return browser.post(path(requirement, "download"), json={**pair, "preview_token": token})


def rejected(response, code):
    assert response.status_code == code
    assert "content-disposition" not in response.headers
    assert response.headers["cache-control"] == "private, no-store"
    assert set(response.json()) == {"code", "message"}


@pytest.mark.parametrize("requirement,observations", [
    ("service", ({"ready_endpoints": 0, "api_targets_only": False, "client_access": False},
                 {"ready_endpoints": 2, "api_targets_only": True, "client_access": True})),
    ("policy", ({"api_listeners_verified": 2, "worker_denied_count": 0, "worker_denied": False},
                {"api_listeners_verified": 2, "worker_denied_count": 2, "worker_denied": True})),
    ("volume", ({"marker_recovered": False, "replacement_mount": "emptyDir", "marker_present": False},
                {"marker_recovered": True, "replacement_mount": None, "marker_present": None})),
])
def test_allowlist_readonly_exact_historical_pair(ready, requirement, observations):
    engine, browser, _, _ = ready
    harbor, orchard, pair = create_pair(ready, requirement)
    with engine.connect() as conn:
        owner = conn.scalar(select(LiveLabRun.enrollment_id).where(LiveLabRun.id == harbor))
        revision = conn.scalar(select(Enrollment.package_revision).where(Enrollment.id == owner))
    sql = []

    def collect(_conn, _cursor, statement, *_):
        sql.append(statement)
    event.listen(engine, "before_cursor_execute", collect)
    try:
        projection = browser.get(f"/v1/objectives/{OBJECTIVES[requirement]}/evidence").json()["items"]
        selected = {entry["id"]: entry for entry in projection}
        assert selected[pair["miss_id"]]["resolved_by"]["href"] == selected[pair["resolution_id"]]["href"]
        approved = preview(browser, pair, requirement)
        response = download(browser, pair, approved["preview_token"], requirement)
        assert response.status_code == 200 and response.content == approved["json_text"].encode()
        assert response.headers["content-type"] == "application/json"
        assert response.headers["content-disposition"] == 'attachment; filename="cloudforge-cka-evidence-v1.json"'
        assert response.headers["cache-control"] == "private, no-store"
    finally:
        event.remove(engine, "before_cursor_execute", collect)
    assert sql and all(s.lstrip().startswith("SELECT") for s in sql)
    data = response.json()
    assert data["course"] == {"vendor_id": "cncf", "certification_id": "cka", "exam_version": "v1.37",
                              "enrollment_package_revision": revision}
    assert data["objective"]["id"] == OBJECTIVES[requirement]
    assert data["evidence_type"] == "timed_live" and data["schema_version"] == 1 and data["requirement"] == requirement
    assert set(data) == {"course", "objective", "schema_version", "evidence_type", "miss", "resolution", "requirement"}
    for idx, role in enumerate(("miss", "resolution")):
        row = data[role]
        assert set(row) == FINDING_KEYS and set(row["provenance"]) == PROVENANCE
        assert row["finding"] == ("miss", "met")[idx] and row["observation"] == observations[idx]
        p = row["provenance"]
        assert p["event_id"] == pair[role + "_id"].split(":")[1] and p["attempt_number"] == idx + 1
        assert p["checked_at"] == selected[pair[role + "_id"]]["at"]
        assert (p["variant"], p["assistance"], p["attempt_outcome"]) == (
            ("harbor", "hint_requested", "miss"), ("orchard", "no_hint_requested", "retry_pass"))[idx]
        assert p["prior_exposure"] is None and p["package_revision"] is None
    assert not any(value in approved["json_text"] for value in (harbor, orchard, owner, "feedback",
                   "server_version", "https:", "apiVersion", "kubeconfig", "claim_uid", "namespace_uid", "review_lesson_id"))


def test_saved_pair_cannot_be_substituted_or_claim_another_owner(ready):
    engine, browser, _, _ = ready
    _, orchard, pair = create_pair(ready)
    original = preview(browser, pair)
    later_miss_run = graded_retry(engine, browser, orchard, "volume")
    later_pass_run = graded_retry(engine, browser, later_miss_run)
    later_miss = current(browser, later_miss_run)["practical"]["result"]["event_id"]
    later_pass = current(browser, later_pass_run)["practical"]["result"]["event_id"]
    later_pair = {"miss_id": item(later_miss, "volume"), "resolution_id": item(later_pass, "volume")}
    assert preview(browser, pair) == original
    assert download(browser, pair, original["preview_token"]).content == original["json_text"].encode()
    rejected(download(browser, later_pair, original["preview_token"]), 409)
    for invalid in [
            {**pair, "resolution_id": later_pair["resolution_id"]},
            {**pair, "resolution_id": pair["miss_id"]},
            {**pair, "resolution_id": item(str(uuid4()), "volume")},
            {**pair, "resolution_id": pair["resolution_id"].replace("volume", "policy")},
            {"miss_id": pair["resolution_id"], "resolution_id": pair["miss_id"]},
            {**pair, "miss_id": "exercise:example"}, {**pair, "miss_id": "expired:example"}]:
        rejected(browser.post(path("volume", "preview"), json=invalid), 404)
        rejected(download(browser, invalid, original["preview_token"]), 404)
    with write_session(engine) as db:
        db.add(User(id="other", owner_slot=2, email="other@local.test", display_name="Other", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-session"), user_id="other", csrf_token="other-csrf",
                           expires_at=main.now()+600))
    with TestClient(browser.app) as other:
        other.headers["Origin"] = ORIGIN
        rejected(other.post(path("volume", "preview"), json=pair), 401)
        other.cookies.set(main.COOKIE, "other-session")
        other.headers["X-CSRF-Token"] = "other-csrf"
        rejected(other.post(path("volume", "preview"), json=pair), 404)
        rejected(download(other, pair, original["preview_token"]), 404)
    rejected(browser.post(path("volume", "preview"), json=pair, headers={"Origin": "https://other.invalid"}), 403)
    rejected(browser.post(path("volume", "download"), json={**pair, "preview_token": original["preview_token"]},
                          headers={"X-CSRF-Token": "incorrect"}), 403)
    for endpoint in ("preview", "download"):
        assert browser.get(path("volume", endpoint)).status_code == 405
        head = browser.head(path("volume", endpoint))
        assert head.status_code == 405 and not head.content and "content-disposition" not in head.headers


def test_consecutive_misses_each_resolve_at_first_checked_pass(ready):
    engine, browser, _, harbor = ready
    practical_success(engine, harbor, "submit", miss="volume")
    second = graded_retry(engine, browser, harbor, "volume")
    third = graded_retry(engine, browser, second)
    resolving_item = item(current(browser, third)["practical"]["result"]["event_id"], "volume")
    for missed in (harbor, second):
        failed_item = item(current(browser, missed)["practical"]["result"]["event_id"], "volume")
        artifact = json.loads(preview(browser, {"miss_id": failed_item, "resolution_id": resolving_item})["json_text"])
        assert artifact["miss"]["provenance"]["event_id"] in failed_item
        assert artifact["resolution"]["provenance"]["event_id"] in resolving_item


def test_private_extensions_unknowns_and_changed_preview_restart(ready):
    engine, browser, _, _ = ready
    harbor, _, pair = create_pair(ready)
    initial = preview(browser, pair)
    private = "PRIVATE-kubeconfig@https://machine.example/keeper"
    with write_session(engine) as db:
        exam = db.get(LivePractical, harbor)
        exam.result = {**exam.result, "outcome": {"private": private}, "checked_at": private,
                       "learner_yaml": private, "prior_exposure": private, "package_revision": private,
                       "requirements": [dict(req, feedback=private) for req in exam.result["requirements"]]}
        exam.adapter_id = "private-adapter"
        exam.variant = "private-host"
        ev = db.get(LiveLabEvent, exam.result["event_id"])
        ev.fields = {**ev.fields, "replacement_mount": private, "marker_recovered": 1, "marker_present": private,
                     "marker": private, "kubeconfig": private, "yaml": private, "answer_key": private}
    rejected(download(browser, pair, initial["preview_token"]), 409)
    prepared = preview(browser, pair)
    doc = json.loads(prepared["json_text"])
    assert private not in prepared["json_text"] and "private-host" not in prepared["json_text"]
    assert doc["miss"]["observation"] == {"marker_recovered": None, "marker_present": None, "replacement_mount": None}
    assert all(doc["miss"]["provenance"][key] is None for key in (
        "variant", "attempt_outcome", "prior_exposure", "package_revision", "adapter_id"))
    assert doc["miss"]["provenance"]["checked_at"] == json.loads(initial["json_text"])["miss"]["provenance"]["checked_at"]
    rejected(download(browser, pair, "not-the-preview"), 409)
    restarted = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as reopened:
            reopened.headers.update(browser.headers)
            reopened.cookies.update(browser.cookies)
            rejected(download(reopened, pair, prepared["preview_token"]), 409)
            reopened_preview = preview(reopened, pair)
            assert reopened_preview["json_text"] == prepared["json_text"]
            assert download(reopened, pair, reopened_preview["preview_token"]).content == prepared["json_text"].encode()
    finally:
        restarted.state.engine.dispose()


def test_missing_or_crossed_submission_pointer_never_creates_export(ready):
    engine, browser, _, _ = ready
    _, orchard, pair = create_pair(ready)
    original = preview(browser, pair)
    with write_session(engine) as db:
        result = db.get(LivePractical, orchard)
        result.result = {**result.result, "event_id": pair["miss_id"].split(":")[1]}
    rejected(download(browser, pair, original["preview_token"]), 404)
    rejected(browser.post(path("volume", "preview"), json=pair), 404)


@pytest.mark.parametrize("requirement", ["service", "policy"])
def test_historical_optional_fields_open_in_objective_and_export(ready, requirement):
    engine, browser, _, _ = ready
    harbor, _, pair = create_pair(ready, requirement)
    with write_session(engine) as db:
        exam = db.get(LivePractical, harbor)
        original = exam.result
        exam.result = {"event_id": original["event_id"], "requirements": original["requirements"]}
        event_row = db.get(LiveLabEvent, original["event_id"])
        event_row.fields = {"unrelated_private_snapshot": "historical-private-value"}
    timeline = browser.get(f"/v1/objectives/{OBJECTIVES[requirement]}/evidence").raise_for_status().json()
    by_id = {row["id"]: row for row in timeline["items"]}
    miss = by_id[pair["miss_id"]]
    assert miss["resolved_by"]["href"] == by_id[pair["resolution_id"]]["href"]
    assert "unavailable" in miss["detail"] and "unrecorded" in miss["detail"]
    assert "historical-private-value" not in str(timeline)
    artifact = json.loads(preview(browser, pair, requirement)["json_text"])
    assert artifact["miss"]["provenance"]["attempt_outcome"] is None
    assert artifact["miss"]["provenance"]["checked_at"] == miss["at"]
    assert set(artifact["miss"]["observation"].values()) == {None}


def test_ungraded_expiry_cannot_be_selected_and_does_not_replace_original_pair(ready):
    engine, browser, _, harbor = ready
    practical_success(engine, harbor, "submit", miss="volume")
    source = current(browser, harbor)["practical"]["result"]["event_id"]
    practical_success(engine, harbor, "cleanup")
    expired = browser.post(URL, json={"lab_type": "practical", "previous_run_id": harbor}).raise_for_status().json()["id"]
    for stage in ("preflight", "setup"):
        practical_success(engine, expired, stage)
    with write_session(engine) as db:
        db.get(LivePractical, expired).deadline = main.now() - 10
    elapsed = current(browser, expired)
    assert elapsed["practical"]["result"] is None and elapsed["practical"]["state"] == "expired"
    expiry_event = next(e["id"] for e in elapsed["events"] if e["status"] == "expired")
    later = graded_retry(engine, browser, expired)
    resolver = current(browser, later)["practical"]["result"]["event_id"]
    pair = {"miss_id": item(source, "volume"), "resolution_id": item(resolver, "volume")}
    assert json.loads(preview(browser, pair)["json_text"])["resolution"]["provenance"]["attempt_number"] == 3
    rejected(browser.post(path("volume", "preview"), json={**pair, "resolution_id": item(expiry_event, "volume")}), 404)


def test_one_foreign_enrollment_record_invalidates_approved_pair(ready):
    engine, browser, _, _ = ready
    _, second, pair = create_pair(ready)
    accepted = preview(browser, pair)
    with write_session(engine) as db:
        account = db.get(LiveLabRun, second).enrollment_id
        foreign = Enrollment(id=str(uuid4()), owner_id=account, vendor_id="microsoft", certification_id="ai-103",
                             exam_version="2026-04-16", package_revision=3)
        db.add(foreign)
        db.flush()
        db.get(LiveLabRun, second).enrollment_id = foreign.id
    rejected(download(browser, pair, accepted["preview_token"]), 404)
    rejected(browser.post(path("volume", "preview"), json=pair), 404)
