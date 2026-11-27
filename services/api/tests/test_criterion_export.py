"""Locally submitted release-3 findings, exact optional checks and portable export boundaries."""
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from cloudforge import main
from cloudforge.database import write_session
from cloudforge.models import AuthSession, CriterionAssignment, User
from conftest import ORIGIN
from test_ai103_decisions import grade
from test_competency_connections import course_path as enroll
from test_criterion_evidence import FORMS, by_item, view
from test_criterion_practice import command, course_path
from test_criterion_recheck_coach import source
from test_foundry_claim_practice import ledger, quiz
from test_foundry_lab import base


def choice(attempt, item, number=None):
    return dict(form_id=attempt["lesson_id"], item_id=item["item_id"], attempt_id=attempt["id"],
                question_id=item["id"], delayed_check_number=number)


def preview(client, course, selected):
    return client.post(course + "/criterion-evidence/export/preview", json=selected)


def download(client, course, selected, token):
    return client.post(course + "/criterion-evidence/export/download", json={**selected, "preview_token": token})


def read_pair(client, course, selected):
    approved = preview(client, course, selected).raise_for_status().json()
    attachment = download(client, course, selected, approved["preview_token"]).raise_for_status()
    assert attachment.content == approved["json_text"].encode()
    assert attachment.headers["content-disposition"] == 'attachment; filename="cloudforge-ai103-criterion-evidence-v1.json"'
    assert attachment.headers["cache-control"] == "private, no-store"
    return approved, attachment.json()


def denied(response, status):
    assert response.status_code == status
    assert set(response.json()) == {"code", "message"}
    assert "content-disposition" not in response.headers
    assert response.headers["cache-control"] == "private, no-store"


def test_export_every_scored_form_and_criterion_without_private_fields(app, client, base):
    course = course_path(base)
    mapped = set()
    for form, objectives in FORMS.items():
        attempt, items = grade(app, client, course, form, (0,))
        for i, (item, objective) in enumerate(zip(items, objectives, strict=True)):
            selected = choice(attempt, item)
            approved, doc = read_pair(client, course, selected)
            assert set(doc) == {"schema_version", "evidence_type", "course", "assessment", "criterion", "delayed_check"}
            assert doc["delayed_check"] is None and doc["schema_version"] == 1 and doc["evidence_type"] == "ai103_criterion"
            assert doc["course"] == dict(vendor_id="microsoft", certification_id="ai-103", exam_version="2026-04-16",
                                         package_revision=3)
            assert doc["assessment"] == dict(form_id=form, title=attempt["lesson_title"], attempt_id=attempt["id"],
                                              submitted_at=attempt["submitted_at"], score=len(items)-1, total=len(items))
            earned = int(i != 0)
            assert doc["criterion"] == dict(item_id=item["item_id"], item_revision=1, objective_id=objective,
                title=doc["criterion"]["title"], question_id=item["id"], score=earned, total=1,
                outcome="met" if earned else "missed", hint_used=None, prior_exposure=None)
            assert doc["criterion"]["title"]
            mapped.add((form, item["item_id"]))
            for private in [item["prompt"], item["options"][0]["id"], course.split("/")[-1], "://", "/enrollments/"]:
                assert private not in approved["json_text"]
    assert len(mapped) == 23


def test_all_23_numbered_delayed_checks_export_their_exact_source(app, client, base):
    course = course_path(base)
    completed = set()
    for form, objectives in FORMS.items():
        attempt, items = grade(app, client, course, form, range(len(objectives)))
        for item, objective in zip(items, objectives, strict=True):
            path, started, bank = source(client, course, attempt, item)
            checked = command(client, path, started, "check", answer=bank["answer"])
            assert checked["checks"][0]["outcome"] == "first_unassisted"
            selected = choice(attempt, item, 1)
            _, doc = read_pair(client, course, selected)
            assert (doc["assessment"]["form_id"], doc["assessment"]["attempt_id"]) == (form, attempt["id"])
            assert (doc["criterion"]["item_id"], doc["criterion"]["question_id"], doc["criterion"]["objective_id"]) == (
                item["item_id"], item["id"], objective)
            assert doc["criterion"]["score"] == 0
            assert doc["delayed_check"]["number"] == 1 and doc["delayed_check"]["outcome"] == "first_unassisted"
            assert doc["delayed_check"]["prior_exposure"] is False and doc["delayed_check"]["hint_used"] is False
            completed.add((form, item["item_id"]))
    assert len(completed) == 23


def test_pinned_delayed_outcomes_newer_results_stale_tokens_and_legacy_nulls(app, client, base):
    course = course_path(base)
    exam, items = grade(app, client, course, "check-vision", (0,))
    item = items[0]
    path, started, bank = source(client, course, exam, item)
    wrong = next(o["id"] for o in bank["options"] if o["id"] != bank["answer"])
    missed = command(client, path, started, "check", answer=wrong)
    original = choice(exam, item, 1)
    approved, doc = read_pair(client, course, original)
    delayed = doc["delayed_check"]
    assert delayed == dict(number=1, outcome="incorrect", hint_used=False, prior_exposure=False,
                           fixture_revision=1, checked_at=delayed["checked_at"])
    assert delayed["checked_at"]
    hint = command(client, path, missed, "hint")
    command(client, path, hint, "check", answer=bank["answer"])
    correction = choice(exam, item, 2)
    _, result = read_pair(client, course, correction)
    assert result["delayed_check"]["hint_used"] and result["delayed_check"]["outcome"] == "correction"
    denied(download(client, course, correction, approved["preview_token"]), 409)
    denied(download(client, course, choice(exam, item), approved["preview_token"]), 409)

    later, later_items = grade(app, client, course, "check-vision", (0,))
    repeat_path, restart, repeat = source(client, course, later, later_items[0])
    command(client, repeat_path, restart, "check", answer=repeat["answer"])
    _, repeated = read_pair(client, course, choice(later, later_items[0], 1))
    assert repeated["delayed_check"]["outcome"] == "repeat" and repeated["delayed_check"]["prior_exposure"]
    assert download(client, course, original, approved["preview_token"]).content == approved["json_text"].encode()

    with write_session(app.state.engine) as db:
        assignment = db.scalar(select(CriterionAssignment).where(CriterionAssignment.phase == "delayed",
                               CriterionAssignment.prior_exposure.is_(False)))
        first, second = assignment.checks
        assignment.checks = [{**{k:v for k,v in first.items() if k not in ("checked_at", "hint_used", "outcome")},
                              "private": "private-synthetic-text"}, second]
    denied(download(client, course, original, approved["preview_token"]), 409)
    sanitized, doc = read_pair(client, course, original)
    assert doc["delayed_check"] == {**delayed, "hint_used": None, "checked_at": None, "outcome": None}
    assert "private-synthetic-text" not in sanitized["json_text"]
    history = by_item(view(client, course))[item["item_id"]]["history"]
    unknown = next(c for c in history if c["kind"] == "delayed" and c["source_href"].endswith(item["id"]) and c["number"] == 1)
    assert unknown["hint_used"] is None and unknown["outcome"] is None


def test_fresh_and_hinted_checks_reselect_after_signing_key_rotation(app, client, base):
    course = course_path(base)
    attempt, items = grade(app, client, course, "check-text", (0, 1))
    for i, item in enumerate(items):
        path, started, bank = source(client, course, attempt, item)
        if i:
            started = command(client, path, started, "hint")
        command(client, path, started, "check", answer=bank["answer"])
        selected = choice(attempt, item, 1)
        original, doc = read_pair(client, course, selected)
        assert doc["delayed_check"]["outcome"] == ("assisted" if i else "first_unassisted")
        assert doc["delayed_check"]["hint_used"] is bool(i)
    before = ledger(app.state.engine)
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted, cookies=client.cookies, headers=client.headers) as reopened:
            denied(download(reopened, course, selected, original["preview_token"]), 409)
            fresh, reopened_doc = read_pair(reopened, course, selected)
            assert reopened_doc == doc and fresh["json_text"] == original["json_text"]
            assert fresh["preview_token"] != original["preview_token"]
    finally:
        restarted.state.engine.dispose()
    assert ledger(app.state.engine) == before


def test_exact_identity_ownership_csrf_and_readonly_queries(app, client, base):
    course = course_path(base)
    exam, items = grade(app, client, course, "cumulative-check", (4,))
    selected = choice(exam, items[4])
    capstone, twins = grade(app, client, course, "integrated-capstone", (2,))
    assert items[4]["objective_ids"] == twins[2]["objective_ids"]
    active = quiz(client, course, "check-plan")
    with write_session(app.state.engine) as db:
        db.add(User(id="criterion-export-peer", owner_slot=2, email="peer@example.test", display_name="Peer", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("criterion-export-session"), csrf_token="peer-csrf",
                           user_id="criterion-export-peer", expires_at=main.now()+600))
    with TestClient(app) as peer:
        peer.cookies.set(main.COOKIE, "criterion-export-session")
        peer.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "peer-csrf"})
        own = enroll(peer, "ai-103")
        cka = enroll(client, "cka")
        before = ledger(app.state.engine)
        statements = []
        def collect(_conn, _cursor, sql, *_):
            statements.append(sql)
        event.listen(app.state.engine, "before_cursor_execute", collect)
        try:
            original, _ = read_pair(client, course, selected)
            token = original["preview_token"]
            for payload in [{**selected, "form_id":capstone["lesson_id"]}, {**selected, "item_id":twins[2]["item_id"]},
                            {**selected, "attempt_id":capstone["id"]}, {**selected, "question_id":twins[2]["id"]},
                            {**selected, "delayed_check_number":1}, choice(active, active["questions"][0])]:
                denied(preview(client, course, payload), 404)
                denied(download(client, course, payload, token), 404)
            for who, target in [(peer, course), (peer, own), (client, cka)]:
                denied(preview(who, target, selected), 404)
                denied(download(who, target, selected, token), 404)
            peer.headers["X-CSRF-Token"] = "invalid"
            denied(preview(peer, own, selected), 403)
            with TestClient(app, headers={"Origin": ORIGIN}) as anonymous:
                denied(preview(anonymous, course, selected), 401)
        finally:
            event.remove(app.state.engine, "before_cursor_execute", collect)
    assert statements and all(s.lstrip().startswith("SELECT") for s in statements)
    assert ledger(app.state.engine) == before
