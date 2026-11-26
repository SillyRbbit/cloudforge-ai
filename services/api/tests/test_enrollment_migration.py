"""Upgrade disposable populated owner-keyed schemas, with the same checks on both engines."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import MetaData, UniqueConstraint, event, inspect, select, text

from cloudforge import live_practical, main
from cloudforge.catalog import snapshot_questions
from cloudforge.database import SCHEMA_VERSION, initialize
from cloudforge.models import Enrollment
from conftest import ORIGIN
from legacy_database import historical_rows, v19_metadata
import test_coach_blocks as blocks
import test_connection_comparisons as comparisons
import test_course_final as final
import test_note_practice as prediction
import test_outage_rechecks as outages
import test_overlay as overlay
import test_selector_notes as notes
from test_curriculum_plan import begin
from test_followups import schedule
from test_live_lab import URL as LAB, local
from test_live_practical import practical_success
from test_network_followups import offer_policy
from test_service_case import URL as SERVICE
from test_storage_practice import accept, miss_path


def install_historical_schema(engine, version, records):
    legacy = v19_metadata()
    if version == 18:
        # The original v18 runner predates the link from a practical to guided storage.
        legacy.remove(legacy.tables["storage_practice_links"])
    with engine.begin() as conn:
        current = MetaData()
        current.reflect(conn)
        current.drop_all(conn)
        legacy.create_all(conn)
        for table in legacy.sorted_tables:
            if table.name == "schema_version":
                conn.execute(table.insert(), {"id": 1, "version": version})
            elif records.get(table.name):
                conn.execute(table.insert(), records[table.name])
    return legacy


def rekey(columns):
    return tuple("enrollment_id" if name == "owner_id" else name for name in columns)


def read_paths(client, paths):
    return {url: client.get(url).raise_for_status().json() for url in paths}


def seed_activities(app, client, version):
    client.put("/v1/lessons/cka-service-selectors/completion", json={"completed": True}).raise_for_status()
    blocks.plan(client)
    dashboard = blocks.start(client, "dashboard")
    offer = blocks.proposal(client, dashboard)
    block = client.post(blocks.BLOCKS, json=blocks.booking(offer)).raise_for_status().json()
    closed = begin(client, "cka-service-selectors")
    client.post("/v1/attempts/" + closed["id"] + "/submit", json={}).raise_for_status()
    active = begin(client, "cka-contexts", "still-working")
    question = active["questions"][0]
    client.put(f"/v1/attempts/{active['id']}/responses/{question['id']}", json={
        "option_id": question["options"][0]["id"], "revision": active["revision"],
    }).raise_for_status()

    offered, net_miss, net_repair = offer_policy(client, hinted=True)
    review = schedule(client, offered).raise_for_status().json()
    miss = notes.check(client, {"tier": "backend"})
    note = notes.save(client, miss)
    practice = prediction.submit(client, prediction.start(client, note), ["ledger-a"])
    later = notes.check(client, {"app": "inventory", "tier": "backend"})
    assert notes.suggest(client, later)["note"]["id"] == note["id"]
    client.post(notes.suggestion_url(later) + "/dismiss").raise_for_status()
    draft = client.get(SERVICE).raise_for_status().json()["draft"]
    client.put(SERVICE + "/draft", json={
        "revision": draft["revision"], "exercise_revision": 1, "diagnosis": "selector",
        "manifest": draft["manifest"] + "\n# unsent learner edit\n",
    }).raise_for_status()
    policy = comparisons.check(client, comparisons.policy_with_miss("worker"))
    client.post(comparisons.path(policy)).raise_for_status()
    incident, outage_miss, outage_repair, outage_review = outages.original_repair(client, hinted=True)
    schedule(client, outage_review).raise_for_status()
    render = overlay.save(client, overlay.start(client), overlay.SUMMARY)
    overlay.check(client, render).raise_for_status()

    exam = final.start(client)
    exam = final.submit(client, final.saved(client, exam, responses=final.answers(app, exam, 8),
                                            manifests=final.valid_manifests(exam["form_id"])))
    unfinished = final.start(client, exam["id"])
    final.saved(client, unfinished, manifests={"policy": "kind: NetworkPolicy\n# unfinished\n"})

    run = client.post(LAB, json={"lab_type": "practical"}).raise_for_status().json()["id"]
    for stage in ("preflight", "setup"):
        practical_success(app.state.engine, run, stage)
    paths = [
        "/v1/course", "/v1/progress", "/v1/study-plan", "/v1/coach?scope=networking-02",
        "/v1/coach/followups/" + review["id"], "/v1/attempts/" + active["id"],
        "/v1/attempts/" + closed["id"], final.FINAL + "/" + exam["id"], final.FINAL + "/" + unfinished["id"],
        blocks.BLOCKS + "/" + block["id"], comparisons.path(policy), overlay.URL + "/" + render["id"],
        notes.suggestion_url(later), outages.path(incident), "/v1/coach/followups/" + outage_review["id"],
        *(outages.path(incident) + "/results/" + result["id"] for result in (outage_miss, outage_repair)),
        SERVICE, *(f"/v1/exercise-results/{row['id']}" for row in (miss, net_miss, net_repair)),
        "/v1/notes/" + note["id"], prediction.url(practice), LAB + "/" + run,
    ]
    if version == 19:
        practical_success(app.state.engine, run, "submit", miss="volume")
        handoff = miss_path(client, run)
        guided = accept(client, handoff).raise_for_status().json()
        paths += [handoff, LAB + "/" + guided["storage_run_id"]]
    return active, paths


@pytest.mark.parametrize("version", [18, 19])
def test_historical_upgrade_preserves_rows_constraints_and_exact_reopens(app, local, monkeypatch, version):
    engine = app.state.engine
    # The terminal verifier runs only on local SQLite. Transfer those same private
    # synthetic observations into each supported schema before testing its migration.
    source, client, original_service_run = local
    active, paths = seed_activities(client.app, client, version)
    timestamp = main.now()
    monkeypatch.setattr(main, "now", lambda: timestamp)
    monkeypatch.setattr(live_practical, "now", lambda: timestamp)
    paths.append(LAB + "/" + original_service_run)
    expected = read_paths(client, paths)
    records = historical_rows(source, v19_metadata())
    records["login_limits"] = [dict(key="disposable", failures=1, window_started=timestamp, blocked_until=0)]
    legacy = install_historical_schema(engine, version, records)
    schema = inspect(engine)
    assert "enrollments" not in schema.get_table_names()
    assert schema.get_foreign_keys("attempts")[0]["referred_table"] == "users"
    before = historical_rows(engine, legacy)
    assert all(before.values()), [table for table, rows in before.items() if not rows]

    initialize(engine)
    initialize(engine)
    assert historical_rows(engine, legacy) == before
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT version FROM schema_version")) == SCHEMA_VERSION
        enrollment = conn.execute(select(Enrollment.__table__)).mappings().one()
        assert enrollment == dict(id=before["users"][0]["id"], owner_id=before["users"][0]["id"],
                                  vendor_id="cncf", certification_id="cka", exam_version="v1.37", package_revision=4)
        assert set(conn.scalars(text("SELECT package_revision FROM attempts"))) == {4}
        assert set(conn.scalars(text("SELECT package_revision FROM course_finals"))) == {4}
    schema = inspect(engine)
    for table in legacy.tables.values():
        if "owner_id" not in table.c:
            continue
        columns = {c["name"]: c for c in schema.get_columns(table.name)}
        assert "owner_id" not in columns and not columns["enrollment_id"]["nullable"], table.name
        assert any(fk["constrained_columns"] == ["enrollment_id"] and fk["referred_table"] == "enrollments"
                   for fk in schema.get_foreign_keys(table.name)), table.name
        assert tuple(schema.get_pk_constraint(table.name)["constrained_columns"]) == rekey(table.primary_key.columns.keys())
        unique_keys = {tuple(c["column_names"]) for c in schema.get_unique_constraints(table.name)}
        assert unique_keys == {rekey(c.columns.keys()) for c in table.constraints if isinstance(c, UniqueConstraint)}

    restarted = main.create_app(engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert read_paths(viewer, paths) == expected
            assert begin(viewer, "cka-contexts", "still-working") == expected["/v1/attempts/" + active["id"]]
    finally:
        restarted.state.engine.dispose()
    assert historical_rows(engine, legacy) == before


def test_conflicting_and_missing_private_release_provenance(app):
    owner = dict(id="legacy", owner_slot=1, email="legacy@example.test", display_name="Fixture", password_hash="unusable")
    explicit = snapshot_questions(pack_revision=1)
    mixed = [dict(q) for q in explicit]
    mixed[-1]["pack_revision"] = 4
    partial = [dict(q) for q in explicit]
    del partial[-1]["curriculum_revision"]
    def attempt(key, snapshot):
        return dict(id=key, owner_id=owner["id"], lesson_id="cka-service-selectors", lesson_revision=1,
                    status="submitted", revision=2, started_at=100, deadline_at=700, submitted_at=301,
                    score=0, snapshot=snapshot, responses={})
    records = {
        "users": [owner, dict(owner, id="peer", owner_slot=2, email="peer@example.test")],
        "attempts": [attempt("early", explicit), attempt("missing", partial), attempt("bad", mixed)],
        "idempotency_records": [dict(id=1, owner_id="legacy", key="retained", attempt_id="early")],
        "course_finals": [dict(id="unattributed-final", owner_id="legacy", number=1, revision=1,
                               snapshot={}, responses={}, manifests={}, result=None)],
    }
    engine = app.state.engine
    legacy = install_historical_schema(engine, 19, records)
    before = historical_rows(engine, legacy, include_version=True)
    with pytest.raises((RuntimeError, ValueError), match="(?i)conflict"):
        initialize(engine)
    assert historical_rows(engine, legacy, include_version=True) == before
    assert set(inspect(engine).get_table_names()) == set(legacy.tables)
    with engine.begin() as conn:
        conn.execute(legacy.tables["attempts"].update().where(legacy.tables["attempts"].c.id == "bad").values(snapshot=explicit))
        conn.execute(text("UPDATE idempotency_records SET owner_id='peer'"))
    before = historical_rows(engine, legacy, include_version=True)
    with pytest.raises(RuntimeError, match="idempotency_records.attempt_id"):
        initialize(engine)
    assert historical_rows(engine, legacy, include_version=True) == before
    with engine.begin() as conn:
        conn.execute(text("UPDATE idempotency_records SET owner_id='legacy'"))
        # Textual JSON formatting, Unicode, and SQL NULL must survive the table rebuild.
        conn.execute(text("""UPDATE attempts SET responses = '{  "note": "café", "empty": [] }' WHERE id = 'early'"""))
    before = historical_rows(engine, legacy)

    def fail_version_write(_conn, _cursor, stmt, _params, _ctx, _many):
        if stmt.upper().startswith("UPDATE SCHEMA_VERSION"):
            raise RuntimeError("injected final version-write failure")
    event.listen(engine, "before_cursor_execute", fail_version_write)
    try:
        with pytest.raises(RuntimeError, match="injected final"):
            initialize(engine)
    finally:
        event.remove(engine, "before_cursor_execute", fail_version_write)
    assert historical_rows(engine, legacy) == before
    assert set(inspect(engine).get_table_names()) == set(legacy.tables)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(initialize, [engine, engine]))
    assert historical_rows(engine, legacy) == before
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT COUNT(*) FROM enrollments")) == 2
        assert conn.scalar(text("SELECT COUNT(*) FROM course_finals WHERE package_revision IS NULL AND result IS NULL")) == 1
        assert conn.scalar(text("SELECT CAST(responses AS TEXT) FROM attempts WHERE id='early'")) == '{  "note": "café", "empty": [] }'
        assert dict(conn.execute(text("SELECT id, package_revision FROM attempts")).all()) == {
            "early": 1, "missing": None, "bad": 1,
        }
