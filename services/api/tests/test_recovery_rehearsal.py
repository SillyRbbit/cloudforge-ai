"""Run-owned SQLite and real loopback HTTP only. Never use the configured learner DB."""
from contextlib import closing, contextmanager
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

import pytest

from scripts import rehearse_recovery as rehearsal


@pytest.fixture
def private_tmp(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    return scratch


def test_roundtrip_offline_source_and_personal_configuration(private_tmp, tmp_path, monkeypatch, capsys):
    sentinel = tmp_path / "personal.sqlite3"
    sentinel.write_bytes(b"personal fixture")
    monkeypatch.setenv("CLOUDFORGE_DATABASE_URL", f"sqlite:///{sentinel}")
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(sentinel))
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "unrelated"))
    original_api = rehearsal.api
    phases = []

    @contextmanager
    def observed(app, env):
        phases.append(app)
        if app != rehearsal.ROOT:
            workspace = app.parents[1]
            assert workspace.parent == private_tmp
            assert not (workspace / "source").exists()
            assert env["CLOUDFORGE_PACKAGE_REGISTRY"] == str(app / ".data" / rehearsal.REGISTRY)
            assert env["CLOUDFORGE_DATABASE_URL"] == f"sqlite:///{app / '.data' / rehearsal.LEARNER}"
        with original_api(app, env) as client:
            yield client

    monkeypatch.setattr(rehearsal, "api", observed)
    rehearsal.rehearse()
    assert len(phases) == 2 and phases[0] == rehearsal.ROOT and phases[1] != phases[0]
    assert capsys.readouterr().out.splitlines() == [
        "PASS Synthetic owner, enrollment, result and draft", "PASS Bundle integrity",
        "PASS Restore", "PASS Archived API and fresh sign-in", "PASS Enrollment and pinned registry lesson",
        "PASS Historical result", "PASS Draft continuity", "PASS API coach continuity",
        "PASS API study-plan continuity", "PASS Stored active coach session ID, enrollment and scope",
    ]
    assert list(private_tmp.iterdir()) == []
    assert sentinel.read_bytes() == b"personal fixture"


@pytest.mark.parametrize(("fault", "stage"), [
    ("missing registry", "Restore"),
    ("unavailable API", "Archived API and fresh sign-in"),
    ("changed score", "Historical result"),
    ("lost answer", "Draft continuity"),
    ("different active session", "API coach continuity"),
    ("wrong active activity", "API coach continuity"),
    ("moved block", "API study-plan continuity"),
    ("missing block", "API study-plan continuity"),
    ("wrong saved scope", "Stored active coach session ID, enrollment and scope"),
])
def test_rejects_broken_restored_copy(private_tmp, monkeypatch, capsys, fault, stage):
    original = rehearsal.backup

    def damage_after_restore(env, command, *args):
        original(env, command, *args)
        if command != "restore":
            return
        app = args[-1] / "application"
        data = app / ".data"
        if fault == "missing registry":
            (data / rehearsal.REGISTRY).unlink()
        elif fault == "unavailable API":
            (app / "services/api/cloudforge/main.py").unlink()
        else:
            with closing(sqlite3.connect(data / rehearsal.LEARNER)) as db:
                mutations = {
                    "changed score": "UPDATE attempts SET score = (score = 0) WHERE status = 'submitted'",
                    "lost answer": "UPDATE attempts SET responses = '{}' WHERE status = 'in_progress'",
                    "different active session": """UPDATE coach_sessions SET id = 'replacement-session'
                        WHERE status = 'active'""",
                    "wrong active activity": """UPDATE coach_sessions SET state =
                        json_set(state, '$.activity.href', '#other-synthetic-lesson') WHERE status = 'active'""",
                    "moved block": "UPDATE coach_blocks SET scheduled_date = date(scheduled_date, '+1 day')",
                    "missing block": "DELETE FROM coach_blocks",
                    "wrong saved scope": """UPDATE coach_sessions SET state =
                        json_set(state, '$.scope', 'vision') WHERE status = 'active'""",
                }
                assert db.execute(mutations[fault]).rowcount == 1
                if fault == "different active session":
                    assert db.execute("UPDATE coach_blocks SET session_id = 'replacement-session'").rowcount == 1
                    assert not db.execute("PRAGMA foreign_key_check").fetchall()
                db.commit()

    monkeypatch.setattr(rehearsal, "backup", damage_after_restore)
    assert rehearsal.main([]) == 1
    output = capsys.readouterr()
    assert output.err == f"FAIL {stage}\n"
    assert f"PASS {stage}\n" not in output.out
    if stage.startswith(("API ", "Stored ")):
        assert "PASS Draft continuity\n" in output.out
    assert list(private_tmp.iterdir()) == []


@pytest.mark.parametrize(("changed_path", "field", "failed_stage"), [
    ("coach", "session_revision", "API coach continuity"),
    ("study-plan", "revision", "API study-plan continuity"),
])
def test_repeat_read_detects_a_revision_change(monkeypatch, changed_path, field, failed_stage):
    activity = {"href": "#synthetic-lesson"}
    block = {"id": "synthetic", "scheduled_date": "2027-01-08", "activity": activity}
    saved = rehearsal.Coaching("coach", "study-plan", activity, 3, 30, block, 1)
    views = {
        saved.coach_link: dict(active=activity, session_revision=3, weekly_minutes=30, blocks=[block]),
        saved.plan_link: dict(revision=1, coach_blocks=[block]),
    }
    reads = []

    def changed_projection(client, path):
        reads.append(path)
        view = views[path]
        if path == changed_path and reads.count(path) == 2:
            return {**view, field: view[field] + 1}
        return view

    monkeypatch.setattr(rehearsal, "get", changed_projection)
    with pytest.raises(rehearsal.RehearsalError, match=failed_stage):
        rehearsal.verify_coaching(None, saved)
    assert reads[:2] == [saved.coach_link, saved.plan_link]
    assert reads.count(changed_path) == 2


def test_interruption_reaps_api_and_removes_workspace(private_tmp, tmp_path):
    # Pause the synthetic seed with an authenticated API still listening. Signal
    # the parent alone so listener shutdown must come from rehearsal cleanup.
    ready = tmp_path / "port"
    harness = """
from pathlib import Path
import sys, time
from scripts import rehearse_recovery as r
port_file = Path(sys.argv.pop())
def pause(client):
    port_file.write_text(str(client.base_url.port))
    time.sleep(60)
r.seed = pause
sys.exit(r.main())
"""
    env = {**os.environ, "TMPDIR": str(private_tmp)}
    with subprocess.Popen([sys.executable, "-B", "-c", harness, str(ready)],
                          cwd=rehearsal.ROOT, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as child:
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline and child.poll() is None:
                if ready.exists() and ready.read_text():
                    break
                time.sleep(0.05)
            else:
                pytest.fail("Synthetic API did not reach the interruption point")
            child.send_signal(signal.SIGTERM)
            stdout, stderr = child.communicate(timeout=12)
            assert child.returncode == 130
            assert stdout == "" and stderr.strip() == "Interrupted SQLite rehearsal"
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
    with socket.socket() as probe:
        probe.settimeout(1)
        assert probe.connect_ex(("127.0.0.1", int(ready.read_text()))) != 0
    assert list(private_tmp.iterdir()) == []
