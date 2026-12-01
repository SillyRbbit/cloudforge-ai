"""Recovery uses only disposable synthetic learners, never the operator's database."""
from contextlib import closing
import json
import io
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts import backup_recovery as recovery
from cloudforge.database import SCHEMA_VERSION, initialize
from cloudforge.main import create_app
from conftest import ORIGIN
from test_enrolled_courses import catalog, card, enroll, start, publish

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def app(tmp_path):
    # These cases exercise SQLite file handling even when the general API suite
    # is configured for PostgreSQL. The separate PG case below uses its own DBs.
    application = create_app(f"sqlite:///{tmp_path / 'learner.sqlite3'}", {ORIGIN})
    initialize(application.state.engine)
    yield application
    application.state.engine.dispose()


def rows(path):
    with closing(sqlite3.connect(path)) as db:
        names = db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        return {name: db.execute('SELECT * FROM "' + name.replace('"', '""') + '"').fetchall()
                for name, in names}


def create(tmp_path, app, registry=None, **kwargs):
    return recovery.create_bundle(tmp_path / "backup", app_root=ROOT,
                                  sqlite_path=Path(app.state.engine.url.database), registry=registry,
                                  writers_stopped=True, **kwargs)


def test_roundtrip_preserves_every_record_and_exact_enrollment_links(app, client, catalog, tmp_path, monkeypatch):
    from test_coach import quiz, start as start_coach
    from test_curriculum_plan import create_plan
    quiz(client, 2)
    create_plan(client)
    start_coach(client)
    url = "/v1/enrollments/" + enroll(client, card(client, "north")).json()["enrollment_id"]
    attempt = start(client, url).raise_for_status().json()
    client.put(url + "/lessons/intro/completion", json={"completed": True}).raise_for_status()
    before = rows(app.state.engine.url.database)
    registry_before = rows(catalog.path)
    create(tmp_path, app, catalog.path)
    manifest = recovery.verify_bundle(tmp_path / "backup")
    assert manifest["database"]["schema_version"] == SCHEMA_VERSION
    assert rows(app.state.engine.url.database) == before
    assert rows(catalog.path) == registry_before
    recovery.restore_bundle(tmp_path / "backup", tmp_path / "restored")
    restored = tmp_path / "restored/application"
    assert rows(restored / ".data/cloudforge.sqlite3") == before
    assert rows(restored / ".data/certification-packages.sqlite3") == registry_before
    assert (restored / "services/api/cloudforge/content_packs/index.json").is_file()
    assert not (restored / ".git").exists()
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(restored / ".data/certification-packages.sqlite3"))
    app2 = create_app(f"sqlite:///{restored / '.data/cloudforge.sqlite3'}", {ORIGIN})
    try:
        with TestClient(app2) as viewer:
            viewer.cookies.update(client.cookies)
            saved = viewer.get(url + "/attempts/" + attempt["id"]).raise_for_status().json()
            assert saved["id"] == attempt["id"]
            assert saved["deadline_at"] == attempt["deadline_at"]
            assert saved["revision"] == attempt["revision"]
            assert viewer.get(url + "/lessons/intro").json()["title"] == "north lesson 1"
    finally:
        app2.state.engine.dispose()
    assert rows(app.state.engine.url.database) == before
    for path in (tmp_path / "backup").rglob("*"):
        assert path.stat().st_mode & 0o077 == 0


def test_wal_commits_are_included_without_checkpointing_source(app, client, tmp_path):
    path = Path(app.state.engine.url.database)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("UPDATE users SET display_name='Committed WAL fixture'")
        writer.commit()
        assert Path(str(path) + "-wal").stat().st_size > 0
        before = path.read_bytes()
        create(tmp_path, app)
        assert path.read_bytes() == before
        assert rows(tmp_path / "backup/learner.sqlite3") == rows(path)


def test_requires_quiescent_writers_and_never_overwrites(app, client, tmp_path):
    with pytest.raises(recovery.RecoveryError, match="writers"):
        recovery.create_bundle(tmp_path / "backup", app_root=ROOT,
                               sqlite_path=Path(app.state.engine.url.database), writers_stopped=False)
    assert not (tmp_path / "backup").exists()
    create(tmp_path, app)
    with pytest.raises(recovery.RecoveryError, match="exist"):
        create(tmp_path, app)
    destination = tmp_path / "restore"
    destination.mkdir()
    (destination / "saved-work").write_text("untouched")
    with pytest.raises(recovery.RecoveryError, match="exist"):
        recovery.restore_bundle(tmp_path / "backup", destination)
    assert (destination / "saved-work").read_text() == "untouched"


@pytest.mark.parametrize("damage", ["modified", "missing", "symlink", "extra", "manifest-path"])
def test_corrupt_bundle_is_rejected_before_restore(app, client, tmp_path, damage):
    create(tmp_path, app)
    bundle = tmp_path / "backup"
    learner = bundle / "learner.sqlite3"
    if damage == "modified":
        with learner.open("ab") as stream:
            stream.write(b"corrupt")
    elif damage == "missing":
        learner.unlink()
    elif damage == "symlink":
        learner.unlink()
        learner.symlink_to(app.state.engine.url.database)
    elif damage == "extra":
        (bundle / "extra").write_text("unexpected")
    else:
        path = bundle / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["files"]["../../escaped"] = manifest["files"].pop("learner.sqlite3")
        path.write_text(json.dumps(manifest))
    with pytest.raises(recovery.RecoveryError):
        recovery.restore_bundle(bundle, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()


def test_missing_registry_fails_for_portable_enrollment(app, client, catalog, tmp_path):
    enroll(client, card(client, "north")).raise_for_status()
    with pytest.raises(recovery.RecoveryError, match="release"):
        create(tmp_path, app)
    assert not (tmp_path / "backup").exists()


def test_interrupted_backup_removes_only_its_partial_output(app, client, tmp_path, monkeypatch):
    before = rows(app.state.engine.url.database)
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt()
    monkeypatch.setattr(recovery, "snapshot_sqlite", interrupted)
    with pytest.raises(KeyboardInterrupt):
        create(tmp_path, app)
    assert not (tmp_path / "backup").exists()
    assert rows(app.state.engine.url.database) == before


def test_historical_release_binding_survives_enrollment_upgrade(app, client, catalog, tmp_path):
    enrollment = enroll(client, card(client, "north")).json()["enrollment_id"]
    start(client, "/v1/enrollments/" + enrollment).raise_for_status()
    publish(tmp_path, catalog, "north", 2)
    # Synthetic post-upgrade fixture: preserve the original attempt and its frozen r1.
    with closing(sqlite3.connect(app.state.engine.url.database)) as db:
        db.execute("UPDATE enrollments SET package_revision=2 WHERE id=?", (enrollment,))
        db.commit()
    manifest = create(tmp_path, app, catalog.path)
    assert ["training", "north", "2026.1", 1] in manifest["database"]["releases"]
    assert ["training", "north", "2026.1", 2] in manifest["database"]["releases"]
    with closing(sqlite3.connect(catalog.path)) as db:
        db.execute("DELETE FROM releases WHERE certification_id='north' AND package_revision=1")
        db.commit()
    with pytest.raises(recovery.RecoveryError):
        recovery.create_bundle(tmp_path / "incomplete", app_root=ROOT,
                               sqlite_path=Path(app.state.engine.url.database), registry=catalog.path,
                               writers_stopped=True)
    assert not (tmp_path / "incomplete").exists()


@pytest.mark.parametrize("name,kind", [("../escape", "file"), ("/escape", "file"),
                                      (".data/saved", "file"), (".git/config", "file"),
                                      (".env", "file"), ("linked", "symlink"), ("linked", "hardlink")])
def test_unsafe_archives_are_rejected_even_with_matching_checksums(app, client, tmp_path, name, kind):
    create(tmp_path, app)
    bundle = tmp_path / "backup"
    with tarfile.open(bundle / "application.tar", "a") as archive:
        member = tarfile.TarInfo(name)
        if kind != "file":
            member.type = tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE
            member.linkname = "../../escape"
        archive.addfile(member, io.BytesIO(b""))
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["application.tar"] = recovery.fingerprint(bundle / "application.tar")
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(recovery.RecoveryError, match="unsafe"):
        recovery.restore_bundle(bundle, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()
    assert not (tmp_path / "escape").exists()


def test_runtime_changes_and_missing_database_fail_without_creating_sources(app, client, tmp_path):
    root = tmp_path / "source"
    subprocess.run(["git", "clone", "--quiet", "--no-hardlinks", str(ROOT), str(root)], check=True)
    # Switching from dev to a production build regenerates this declaration.
    # Back up the committed runtime, then check that a real edit is still refused.
    declaration = "apps/web/next-env.d.ts"
    (root / declaration).write_text('import "./.next/types/routes.d.ts";\n')
    built = tmp_path / "built"
    recovery.create_bundle(built, app_root=root, sqlite_path=Path(app.state.engine.url.database),
                           writers_stopped=True)
    with tarfile.open(built / "application.tar") as archive:
        assert declaration not in archive.getnames()

    (root / "services/api/cloudforge/config.py").write_text("unfinished runtime edit\n")
    with pytest.raises(recovery.RecoveryError, match="runtime"):
        recovery.create_bundle(tmp_path / "dirty", app_root=root,
                               sqlite_path=Path(app.state.engine.url.database), writers_stopped=True)
    assert not (tmp_path / "dirty").exists()
    missing = tmp_path / "does-not-exist.sqlite3"
    with pytest.raises(recovery.RecoveryError, match="missing"):
        recovery.create_bundle(tmp_path / "missing", app_root=ROOT, sqlite_path=missing, writers_stopped=True)
    assert not missing.exists()


def test_cli_never_prints_saved_data_and_reports_verification_limits(app, client, tmp_path, capsys):
    assert recovery.main(["create", str(tmp_path / "backup"), "--sqlite", app.state.engine.url.database,
                          "--without-registry", "--writers-stopped"]) == 0
    assert recovery.main(["verify", str(tmp_path / "backup")]) == 0
    assert recovery.main(["restore", str(tmp_path / "backup"), str(tmp_path / "restore")]) == 0
    output = capsys.readouterr().out
    assert "Application recovery is unverified" in output
    assert "owner@example.com" not in output
    assert "correct_option_id" not in output
    with pytest.raises(SystemExit) as error:
        recovery.main(["verify", str(tmp_path / "absent")])
    assert error.value.code == 1
    output = capsys.readouterr().err
    assert "private details withheld" in output
    assert "Traceback" not in output


@pytest.mark.parametrize("damage", ["schema", "registry-content", "registry-format", "archive-revision", "public-permissions"])
def test_semantic_integrity_checks_reject_rehashed_damage(app, client, catalog, tmp_path, damage):
    create(tmp_path, app, catalog.path)
    bundle = tmp_path / "backup"
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if damage == "schema":
        with closing(sqlite3.connect(bundle / "learner.sqlite3")) as db:
            db.execute("UPDATE schema_version SET version=999 WHERE id=1")
            db.commit()
        manifest["database"]["schema_version"] = 999
    elif damage == "registry-content":
        with closing(sqlite3.connect(bundle / "registry.sqlite3")) as db:
            db.execute("UPDATE staged_blobs SET payload=?", (b"not the reviewed content",))
            db.commit()
    elif damage == "registry-format":
        with closing(sqlite3.connect(bundle / "registry.sqlite3")) as db:
            db.execute("PRAGMA user_version=999")
    elif damage == "archive-revision":
        manifest["application_commit"] = "0" * 40
    else:
        (bundle / "learner.sqlite3").chmod(0o644)
    manifest["files"] = {name: recovery.fingerprint(bundle / name) for name in manifest["files"]}
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(recovery.RecoveryError):
        recovery.restore_bundle(bundle, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()


def test_command_failures_withhold_sensitive_diagnostics():
    with pytest.raises(recovery.RecoveryError) as error:
        recovery.run([sys.executable, "-c", "import sys; sys.stderr.write('PRIVATE SQL OR PASSWORD'); sys.exit(1)"])
    assert "PRIVATE" not in str(error.value)
    with pytest.raises(recovery.RecoveryError, match="unavailable"):
        recovery.run(["/does/not/exist/pg_dump"])


def test_postgres_requires_explicit_database_name(tmp_path, monkeypatch):
    monkeypatch.delenv("PGDATABASE", raising=False)
    with pytest.raises(recovery.RecoveryError, match="PGDATABASE"):
        recovery.postgres_snapshot(tmp_path / "dump")
    monkeypatch.setenv("PGDATABASE", "postgresql://secret:password@example.invalid/live")
    with pytest.raises(recovery.RecoveryError) as error:
        recovery.postgres_snapshot(tmp_path / "dump")
    assert "secret" not in str(error.value) and "password" not in str(error.value)


def test_sqlite_backup_timeout_cleans_output_and_preserves_source(app, client, tmp_path, monkeypatch):
    before = rows(app.state.engine.url.database)
    clock = iter([0, 61])
    monkeypatch.setattr(recovery.time, "monotonic", lambda: next(clock))
    with pytest.raises(recovery.RecoveryError, match="timed out"):
        create(tmp_path, app)
    assert not (tmp_path / "backup").exists()
    assert rows(app.state.engine.url.database) == before


def test_bundle_change_during_restore_is_rejected(app, client, tmp_path, monkeypatch):
    create(tmp_path, app)
    original = recovery.verify_bundle
    source = tmp_path / "backup"
    def verify_then_change(bundle):
        result = original(bundle)
        if Path(bundle) == source:
            modified = {**result, "created_at": "changed during copy"}
            (source / "manifest.json").write_text(json.dumps(modified))
        return result
    monkeypatch.setattr(recovery, "verify_bundle", verify_then_change)
    with pytest.raises(recovery.RecoveryError, match="changed"):
        recovery.restore_bundle(source, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()


def test_postgres_connection_failure_never_exposes_credentials(tmp_path, monkeypatch):
    psycopg = pytest.importorskip("psycopg")
    monkeypatch.setenv("PGDATABASE", "cloudforge_test_backup")
    def denied(*args, **kwargs):
        raise psycopg.OperationalError("PRIVATE HOST AND CREDENTIALS")
    monkeypatch.setattr(psycopg, "connect", denied)
    with pytest.raises(recovery.RecoveryError) as error:
        recovery.postgres_snapshot(tmp_path / "dump")
    assert "PRIVATE" not in str(error.value)


@pytest.mark.skipif(not os.getenv("CLOUDFORGE_BACKUP_TEST_POSTGRES_URL"), reason="Requires two empty disposable PostgreSQL databases and client tools")
def test_postgres_dump_restore_preserves_all_rows_and_exact_links(tmp_path, monkeypatch):
    import psycopg
    from sqlalchemy.engine import make_url
    from cloudforge.database import initialize
    from conftest import anonymous_client, PASSWORD
    url = make_url(os.environ["CLOUDFORGE_BACKUP_TEST_POSTGRES_URL"])
    target_name = os.environ["CLOUDFORGE_BACKUP_TEST_POSTGRES_RESTORE_DB"]
    assert url.database.startswith("cloudforge_test_backup")
    assert target_name.startswith("cloudforge_test_backup") and target_name != url.database
    monkeypatch.setenv("PGDATABASE", url.database)
    monkeypatch.setenv("PGHOST", url.host)
    monkeypatch.setenv("PGPORT", str(url.port))
    monkeypatch.setenv("PGUSER", url.username)
    if url.password:
        monkeypatch.setenv("PGPASSWORD", url.password)
    def contents(connection):
        tables = connection.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall()
        return {table: sorted(connection.execute(f"SELECT * FROM {recovery.quote(table)}").fetchall(), key=repr)
                for table, in tables}
    with psycopg.connect("") as db:
        assert contents(db) == {}, "Source test database must be empty; nothing will be deleted"
    with psycopg.connect("", dbname=target_name) as db:
        assert contents(db) == {}, "Restore database must be empty; nothing will be deleted"
    application = create_app(url.render_as_string(hide_password=False), {ORIGIN})
    initialize(application.state.engine)
    client = anonymous_client(application)
    try:
        account = client.post("/v1/auth/setup", json={"email": "backup@fixture.test", "password": PASSWORD,
                                                    "display_name": "Recovery fixture"}).raise_for_status().json()
        client.headers["X-CSRF-Token"] = account["csrf_token"]
        attempt = client.post("/v1/attempts", json={}, headers={"Idempotency-Key": "backup"}).raise_for_status().json()
        with psycopg.connect("") as db:
            before = contents(db)
        manifest = recovery.create_bundle(tmp_path / "backup", app_root=ROOT, writers_stopped=True)
        assert manifest["database"]["engine"] == "postgresql"
        recovery.restore_bundle(tmp_path / "backup", tmp_path / "restored")
        dump = tmp_path / "restored/application/.data/learner.dump"
        with dump.open("rb") as stream:
            recovery.run(["pg_restore", "--no-password", "--single-transaction", "--exit-on-error",
                          "--no-owner", "--no-acl", "--dbname=" + target_name], stdin=stream)
        with psycopg.connect("", dbname=target_name) as db:
            assert contents(db) == before
        restored = create_app(url.set(database=target_name).render_as_string(hide_password=False), {ORIGIN})
        try:
            with TestClient(restored) as viewer:
                viewer.cookies.update(client.cookies)
                reopened = viewer.get("/v1/attempts/" + attempt["id"]).raise_for_status().json()
                assert reopened["id"] == attempt["id"]
                assert reopened["deadline_at"] == attempt["deadline_at"]
        finally:
            restored.state.engine.dispose()
        with psycopg.connect("") as db:
            assert contents(db) == before
    finally:
        client.close()
        application.state.engine.dispose()
