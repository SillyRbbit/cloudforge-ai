"""Exercise the private beta rehearsal against real disposable loopback APIs."""
from contextlib import closing, contextmanager
import sqlite3
import tempfile

import pytest

from scripts import rehearse_beta_restore as rehearsal
from scripts.rehearse_recovery import RehearsalError


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    path = tmp_path / "scratch"
    path.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(path))
    return path


def test_beta_restore_preserves_ownership_and_reapplies_revocation(scratch, tmp_path, monkeypatch, capsys):
    personal = tmp_path / "personal.sqlite3"
    personal.write_bytes(b"untouched")
    monkeypatch.setenv("CLOUDFORGE_DATABASE_URL", f"sqlite:///{personal}")
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(personal))
    monkeypatch.setenv("CLOUDFORGE_BETA_INVITES", "true")
    phases = []
    real_api = rehearsal.api

    @contextmanager
    def observed(app, env):
        phases.append((app == rehearsal.ROOT, env["CLOUDFORGE_BETA_INVITES"]))
        database = env["CLOUDFORGE_DATABASE_URL"].removeprefix("sqlite:///")
        assert database.startswith(str(scratch.resolve()) + "/")
        with real_api(app, env) as client:
            yield client

    monkeypatch.setattr(rehearsal, "api", observed)
    assert rehearsal.main([]) == 0
    assert phases == [(True, "true"), (False, "false"), (False, "true")]
    assert "Beta enabled still denies the revoked learner and the owner reopens original work" in capsys.readouterr().out
    assert personal.read_bytes() == b"untouched"
    assert not list(scratch.iterdir())


def test_beta_is_never_enabled_when_reconciliation_does_not_take_effect(scratch, monkeypatch):
    restored_flags = []
    real_api = rehearsal.api
    real_terminal = rehearsal.terminal

    @contextmanager
    def observed(app, env):
        if app != rehearsal.ROOT:
            restored_flags.append(env["CLOUDFORGE_BETA_INVITES"])
        with real_api(app, env) as client:
            yield client

    def skip_restored_revocation(app, env, action, email):
        if app != rehearsal.ROOT and action == "revoke-beta-learner":
            return "Induced no-op"
        return real_terminal(app, env, action, email)

    monkeypatch.setattr(rehearsal, "api", observed)
    monkeypatch.setattr(rehearsal, "terminal", skip_restored_revocation)
    with pytest.raises(RehearsalError, match="Operator reapplies revocation before enabling beta access"):
        rehearsal.rehearse()
    assert restored_flags == ["false"]
    assert not list(scratch.iterdir())


def test_beta_restore_rejects_changed_attempt_ownership(scratch, monkeypatch):
    real_backup = rehearsal.backup

    def cross_ownership(env, action, *args):
        real_backup(env, action, *args)
        if action == "restore":
            path = args[-1] / "application" / ".data" / rehearsal.LEARNER
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("""
                    UPDATE attempts SET enrollment_id = (SELECT id FROM users WHERE owner_slot = 1)
                    WHERE enrollment_id = (SELECT id FROM users WHERE owner_slot = 2)
                """)

    monkeypatch.setattr(rehearsal, "backup", cross_ownership)
    with pytest.raises(RehearsalError, match="Separate restore preserves both accounts"):
        rehearsal.rehearse()
    assert not list(scratch.iterdir())
