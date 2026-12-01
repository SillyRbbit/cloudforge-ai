"""Opt-in integration tests using cached PostgreSQL 16 and only run-owned data."""
from contextlib import contextmanager
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

import pytest

from scripts import rehearse_beta_postgres_restore as beta_rehearsal
from scripts import recovery_postgres as postgres
from scripts import rehearse_recovery as rehearsal


@pytest.fixture(scope="module")
def witness(tmp_path_factory):
    # An independent learner database and container must survive every rehearsal.
    workspace = tmp_path_factory.mktemp("pg-witness")
    with postgres.disposable_server(workspace) as server:
        sql(server, server.source, "CREATE TABLE witness AS SELECT 17 AS marker")
        yield server
        assert sql(server, server.source, "SELECT marker FROM witness") == "17"


def sql(server, database, statement):
    return server.cli("exec", "--user", "postgres", server.container, "psql", "-XAt",
                      "-v", "ON_ERROR_STOP=1", "-d", database, "-c", statement)


def assert_clean(witness, container, scratch):
    assert not witness.cli("ps", "-aq", "--filter", f"id={container}")
    assert sql(witness, witness.source, "SELECT marker FROM witness") == "17"
    assert not list(scratch.iterdir())


@pytest.mark.parametrize("fault,failed_stage", [
    (None, None),
    ("bad dump", "PostgreSQL dump restored into a new empty database"),
    ("wrong database", "Archived API and fresh sign-in"),
    ("wrong score", "Historical result"),
])
def test_postgres_journey(tmp_path, witness, monkeypatch, capsys, fault, failed_stage):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    # These hostile defaults must never redirect the API, host libpq or Docker.
    for key in ("PGHOSTADDR", "PGSERVICE", "PGPASSFILE", "CLOUDFORGE_DATABASE_URL",
                "CLOUDFORGE_PACKAGE_REGISTRY", "DOCKER_HOST", "DOCKER_CONTEXT"):
        monkeypatch.setenv(key, "unrelated-invalid-fixture")
    original_restore = postgres.Server.restore
    original_api = rehearsal.api
    server = None
    observed_offline = False

    def restore(resource, dump):
        nonlocal server
        server = resource
        if fault == "bad dump":
            dump.write_bytes(b"synthetic invalid archive")
        original_restore(server, dump)
        if fault == "wrong score":
            assert sql(server, server.target, """
                WITH changed AS (UPDATE attempts SET score = CASE WHEN score = 0 THEN 1 ELSE 0 END
                    WHERE status = 'submitted' RETURNING 1) SELECT count(*) FROM changed
            """) == "1"

    @contextmanager
    def observe(app, env):
        nonlocal observed_offline
        if app != rehearsal.ROOT:
            assert env["PGDATABASE"] == server.target
            assert not (server.workspace / "source").exists()
            with pytest.raises(subprocess.CalledProcessError):
                sql(server, server.source, "SELECT 1")
            assert sql(server, server.target, "SELECT 1") == "1"
            observed_offline = True
            if fault == "wrong database":
                # Keep the working target URL but contradict its expected identity.
                env = {**env, "PGDATABASE": server.source}
        with original_api(app, env) as client:
            yield client

    monkeypatch.setattr(postgres.Server, "restore", restore)
    monkeypatch.setattr(rehearsal, "api", observe)
    assert rehearsal.main(["--postgres"]) == (1 if fault else 0)
    output = capsys.readouterr()
    assert output.err == (f"FAIL {failed_stage}\n" if fault else "")
    assert observed_offline == (fault != "bad dump")
    if not fault:
        assert "PASS Historical result\nPASS Draft continuity\n" in output.out
    assert server.password not in output.out + output.err
    assert_clean(witness, server.container, scratch)


def test_existing_postgres_roundtrip(tmp_path):
    # Exercise the repository's existing all-table comparison with empty DBs.
    with postgres.disposable_server(tmp_path) as server:
        server.create_database(server.target)
        env = {**rehearsal.environment(tmp_path, tmp_path), **server.environment(server.source)}
        env.update(PYTHONPATH=str(rehearsal.ROOT / "services/api"),
                   CLOUDFORGE_BACKUP_TEST_POSTGRES_URL=env["CLOUDFORGE_DATABASE_URL"],
                   CLOUDFORGE_BACKUP_TEST_POSTGRES_RESTORE_DB=server.target)
        result = subprocess.run([
            sys.executable, "-m", "pytest", "-o", "addopts=", "-q",
            "services/api/tests/test_backup_recovery.py::test_postgres_dump_restore_preserves_all_rows_and_exact_links",
        ], cwd=rehearsal.ROOT, env=env, capture_output=True, text=True, timeout=120)
        if result.returncode or "1 passed" not in result.stdout:
            pytest.fail("Existing PostgreSQL all-table roundtrip did not pass; private output withheld")


def test_interrupt_closes_api_and_removes_only_owned_container(tmp_path, witness):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    ready = tmp_path / "ready"
    harness = """
from pathlib import Path
import sys, time
from scripts import rehearse_recovery as r
ready = Path(sys.argv.pop())
original_start = r.recovery_postgres.Server.start
def remember(self, image):
    global container
    original_start(self, image)
    container = self.container
def pause(client):
    ready.with_suffix('.tmp').write_text(f'{container} {client.base_url.port}')
    ready.with_suffix('.tmp').replace(ready)
    time.sleep(90)
r.recovery_postgres.Server.start = remember
r.seed = pause
sys.exit(r.main(['--postgres']))
"""
    with subprocess.Popen([sys.executable, "-B", "-c", harness, str(ready)], cwd=rehearsal.ROOT,
                          env={**os.environ, "TMPDIR": str(scratch)}, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, text=True) as child:
        try:
            end = time.monotonic() + 65
            while time.monotonic() < end and child.poll() is None and not ready.exists():
                time.sleep(0.05)
            assert ready.exists(), "Synthetic API did not reach the interruption point"
        finally:
            if child.poll() is None:
                child.send_signal(signal.SIGTERM)
            _, stderr = child.communicate(timeout=40)
    assert child.returncode == 130 and stderr.strip() == "Interrupted PostgreSQL rehearsal"
    container, port = ready.read_text().split()
    with socket.socket() as probe:
        probe.settimeout(1)
        assert probe.connect_ex(("127.0.0.1", int(port))) != 0
    assert_clean(witness, container, scratch)


@pytest.mark.parametrize("args", [["--postgres"], ["--postgres", "--browser"]])
def test_missing_docker(args, monkeypatch, capsys):
    monkeypatch.setattr(postgres.shutil, "which", lambda _: None)
    assert rehearsal.main(args) == 1
    assert "local Docker Unix socket and CLI" in capsys.readouterr().err


def test_postgres_browser_rejects_wrong_visible_grade(tmp_path, witness, monkeypatch, capsys):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    retire = postgres.Server.retire_source
    visit = rehearsal.recovery_browser.visit
    ports = []
    container = None

    def retire_and_check(server):
        nonlocal container
        container = server.container
        retire(server)
        assert not (server.workspace / "source").exists()
        with pytest.raises(subprocess.CalledProcessError):
            sql(server, server.source, "SELECT 1")
        assert sql(server, server.target, "SELECT current_database()") == server.target

    def wrong_grade(app, workspace, sock, api_url, credentials, expected, bookmarks=None):
        ports.extend((sock.getsockname()[1], urlsplit(api_url).port))
        if bookmarks is not None:
            expected = {**expected, "score": expected["score"] + 1}
        return visit(app, workspace, sock, api_url, credentials, expected, bookmarks)

    monkeypatch.setattr(postgres.Server, "retire_source", retire_and_check)
    monkeypatch.setattr(rehearsal.recovery_browser, "visit", wrong_grade)
    assert rehearsal.main(["--postgres", "--browser"]) == 1
    output = capsys.readouterr()
    assert "PASS Historical result\nPASS Draft continuity\n" in output.out
    assert output.err == "FAIL Visible submitted grade on open and reload\n"
    assert len(ports) == 4
    for port in ports:
        with socket.socket() as probe:
            probe.settimeout(1)
            assert probe.connect_ex(("127.0.0.1", port)) != 0
    assert_clean(witness, container, tmp_path)


def test_interrupt_during_container_creation(tmp_path, witness, monkeypatch, capsys):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    original_cli = postgres.Server.cli
    created = []

    def interrupt_after_create(server, *args, **kwargs):
        result = original_cli(server, *args, **kwargs)
        if args[0] == "create":
            created.append(result)
            os.kill(os.getpid(), signal.SIGTERM)
        return result

    monkeypatch.setattr(postgres.Server, "cli", interrupt_after_create)
    assert rehearsal.main(["--postgres"]) == 130
    assert capsys.readouterr().err.strip() == "Interrupted PostgreSQL rehearsal"
    assert len(created) == 1
    assert_clean(witness, created[0], tmp_path)


@pytest.mark.parametrize("skip_replay", [False, True], ids=["reapply", "missing-revocation"])
def test_beta_postgres_restore_requires_revocation_before_reopening(tmp_path, witness, monkeypatch, capsys, skip_replay):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    restore = postgres.Server.restore
    api = rehearsal.api
    operator = beta_rehearsal.operator
    server = None
    restored_flags = []

    def remember(resource, dump):
        nonlocal server
        server = resource
        restore(resource, dump)

    @contextmanager
    def observe(app, env):
        if app != rehearsal.ROOT:
            assert env["PGDATABASE"] == server.target
            restored_flags.append(env["CLOUDFORGE_BETA_INVITES"])
        with api(app, env) as client:
            yield client

    def optionally_skip(app, env, action, email):
        if skip_replay and app != rehearsal.ROOT and action == "revoke-beta-learner":
            # A command that exits successfully without persisting the revocation
            # must not let the rehearsal turn beta back on.
            return "Beta access revoked."
        return operator(app, env, action, email)

    monkeypatch.setattr(postgres.Server, "restore", remember)
    monkeypatch.setattr(rehearsal, "api", observe)
    monkeypatch.setattr(beta_rehearsal, "operator", optionally_skip)
    assert beta_rehearsal.main() == (1 if skip_replay else 0)
    assert restored_flags == (["false"] if skip_replay else ["false", "true"])
    output = capsys.readouterr()
    assert "PASS Restored API with beta disabled denies the restored session and a fresh sign-in" in output.out
    if skip_replay:
        assert output.err == "FAIL Reapply the revocation with beta disabled and confirm session removal\n"
    else:
        assert output.err == ""
        assert "PASS With beta re-enabled, old and fresh beta access stay closed and owner links reopen" in output.out
    assert server.password not in output.out + output.err
    assert_clean(witness, server.container, scratch)
