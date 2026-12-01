"""Exercise the installed terminal command against synthetic, verified restores."""
from contextlib import ExitStack, closing
from hashlib import sha256
import secrets
import sqlite3
import subprocess
import sys

import httpx
import pytest

from scripts import recovery_postgres
from scripts import rehearse_recovery as recovery


COOKIE = "cf_session"
ACTION = "invalidate-restored-sessions"
TABLES = {
    "users": "id",
    "enrollments": "id",
    "attempts": "id",
    "beta_invitation": "id",
    "auth_sessions": "token_hash",
}


def cli(app, env, action, *args, prompt=None):
    return subprocess.run([sys.executable, "-B", "-m", "cloudforge", action, *args],
                          cwd=app / "services/api", env=env, input=prompt, capture_output=True,
                          text=True, check=False, timeout=30)


def peer(client, **options):
    return httpx.Client(base_url=client.base_url, headers=client.headers, trust_env=False, timeout=3, **options)


def make_beta(client, env, credentials):
    issued = cli(recovery.ROOT, env, "issue-beta-invite", prompt=credentials["email"] + "\n")
    assert issued.returncode == 0
    marker = "Invitation code (expires in 24 hours): "
    assert marker in issued.stdout
    code = issued.stdout.split(marker, 1)[1].strip()
    session = recovery.get(client, "/v1/auth/session")
    response = client.post("/v1/auth/beta-invitations/redeem", headers={"X-CSRF-Token": session["csrf_token"]},
                           json={**credentials, "code": code, "display_name": "Beta learner"})
    assert response.status_code == 204
    assert recovery.authenticate(client, credentials)["beta_learner"] is True


def save_practice(client, lesson_id, *, submit):
    draft = client.post("/v1/attempts", json={"lesson_id": lesson_id},
                        headers={"Idempotency-Key": secrets.token_hex(16)}).raise_for_status().json()
    link = "/v1/attempts/" + draft["id"]
    first = draft["questions"][0]
    saved = client.put(link + "/responses/" + first["id"], json={
        "option_id": first["options"][0]["id"], "revision": draft["revision"],
    }).raise_for_status().json()
    if submit:
        saved = client.post(link + "/submit", json={}).raise_for_status().json()
    return link, recovery.evidence(saved)


def fingerprint(data, pg, database=None):
    """Compare learner state and credentials without printing their values."""
    if pg:
        statements = [
            f"SELECT COALESCE(jsonb_agg(to_jsonb(t) ORDER BY {key}), '[]') FROM {table} t"
            for table, key in TABLES.items()
        ]
        # Each aggregate is one JSON line from psql in unaligned tuple mode.
        lines = pg.cli("exec", "--user", "postgres", pg.container, "psql", "-XAt",
                       "-v", "ON_ERROR_STOP=1", "-d", database, "-c", ";".join(statements)).splitlines()
        assert len(lines) == len(TABLES)
        return {table: sha256(line.encode()).hexdigest() for table, line in zip(TABLES, lines)}
    with recovery.backup_recovery.sqlite_read(data / recovery.LEARNER) as db:
        return {table: sha256(repr(db.execute(f"SELECT * FROM {table} ORDER BY {key}").fetchall()).encode()).hexdigest()
                for table, key in TABLES.items()}


@pytest.mark.parametrize("postgres", [False, True], ids=["sqlite", "postgres"])
@pytest.mark.parametrize("revoked", [False, True], ids=["active-beta", "revoked-beta"])
def test_invalidates_only_restored_sessions(tmp_path, postgres, revoked):
    workspace = tmp_path.resolve()
    data = workspace / "source"
    data.mkdir(mode=0o700)
    owner_credentials = {"email": "owner@example.test", "password": secrets.token_urlsafe(32)}
    beta_credentials = {"email": "beta@example.test", "password": secrets.token_urlsafe(32)}

    with ExitStack() as stack:
        pg = stack.enter_context(recovery_postgres.disposable_server(workspace)) if postgres else None
        source_env = {**recovery.environment(workspace, data), "CLOUDFORGE_BETA_INVITES": "true"}
        if pg:
            source_env.update(pg.environment(pg.source))
        recovery.command(["-m", "cloudforge", "init-db"], recovery.ROOT / "services/api", source_env)
        with recovery.api(recovery.ROOT, source_env) as owner, peer(owner) as beta:
            owner_id = recovery.authenticate(owner, owner_credentials, setup=True)["id"]
            make_beta(beta, source_env, beta_credentials)
            owner_link, owner_result = save_practice(owner, "cka-service-selectors", submit=True)
            beta_link, beta_draft = save_practice(beta, "cka-network-policy", submit=False)
            owner_cookie, beta_cookie = owner.cookies.get(COOKIE), beta.cookies.get(COOKIE)
            assert owner_cookie and beta_cookie and owner_cookie != beta_cookie
            with peer(owner) as anonymous:
                recovery.get(anonymous, "/v1/auth/session")
        if revoked:
            removed = cli(recovery.ROOT, source_env, "revoke-beta-learner", prompt=beta_credentials["email"] + "\n")
            assert removed.returncode == 0
        source_before = fingerprint(data, pg, pg.source if pg else None)

        bundle = workspace / "bundle"
        database_args = ["--postgres"] if pg else ["--sqlite", data / recovery.LEARNER]
        recovery.backup(source_env, "create", bundle, *database_args, "--without-registry",
                        "--app-root", recovery.ROOT, "--writers-stopped")
        destination = workspace / "restored copy"
        recovery.backup(source_env, "restore", bundle, destination)
        app = destination / "application"
        restored = app / ".data"
        restore_env = {**recovery.environment(workspace, restored), "CLOUDFORGE_BETA_INVITES": "false"}
        if pg:
            pg.restore(restored / "learner.dump")
            restore_env.update(pg.environment(pg.target))
        target = pg.target if pg else str(restored / recovery.LEARNER)
        before = fingerprint(restored, pg, pg.target if pg else None)
        assert before == source_before

        refused = cli(app, restore_env, ACTION, "different-database")
        assert refused.returncode == 2 and not refused.stdout
        assert fingerprint(restored, pg, pg.target if pg else None) == before
        if pg:
            misdirected = {**restore_env, "CLOUDFORGE_DATABASE_URL": restore_env["CLOUDFORGE_DATABASE_URL"]
                           + "?dbname=" + pg.source}
            refused = cli(app, misdirected, ACTION, target)
            assert refused.returncode == 2
            assert "connected PostgreSQL database does not match" in refused.stderr
            assert fingerprint(data, pg, pg.source) == source_before
        reset = cli(app, restore_env, ACTION, target)
        assert reset.returncode == 0, reset.stderr
        expected_count = 2 if revoked else 3  # Owner, anonymous, and an active beta session if present.
        assert reset.stdout == f"Invalidated stored sessions: {expected_count}\n"
        repeated = cli(app, restore_env, ACTION, target)
        assert repeated.returncode == 0 and repeated.stdout == "Invalidated stored sessions: 0\n"
        after = fingerprint(restored, pg, pg.target if pg else None)
        assert after["auth_sessions"] != before.pop("auth_sessions")
        assert {table: value for table, value in after.items() if table != "auth_sessions"} == before
        assert fingerprint(data, pg, pg.source if pg else None) == source_before

        with recovery.api(app, {**restore_env, "CLOUDFORGE_BETA_INVITES": "true"}) as owner:
            for cookie, link in ((owner_cookie, owner_link), (beta_cookie, beta_link)):
                with peer(owner, cookies={COOKIE: cookie}) as stale:
                    response = stale.get(link)
                    assert response.status_code == 401 and response.json()["code"] == "authentication_required"
            assert recovery.authenticate(owner, owner_credentials)["id"] == owner_id
            assert recovery.evidence(recovery.get(owner, owner_link)) == owner_result
            with peer(owner) as beta:
                if revoked:
                    session = recovery.get(beta, "/v1/auth/session")
                    response = beta.post("/v1/auth/login", json=beta_credentials,
                                         headers={"X-CSRF-Token": session["csrf_token"]})
                    assert session["beta_invites_enabled"] is True
                    assert response.status_code == 401 and response.json()["code"] == "invalid_credentials"
                else:
                    assert recovery.authenticate(beta, beta_credentials)["beta_learner"] is True
                    assert recovery.evidence(recovery.get(beta, beta_link)) == beta_draft


def test_rejects_an_implicit_database_and_does_not_create_a_missing_sqlite_file(tmp_path):
    path = tmp_path / "absent.sqlite3"
    env = recovery.environment(tmp_path, tmp_path)
    env.pop("CLOUDFORGE_DATABASE_URL")
    implicit = cli(recovery.ROOT, env, ACTION, str(path))
    assert implicit.returncode == 2 and "Set CLOUDFORGE_DATABASE_URL explicitly" in implicit.stderr
    env["CLOUDFORGE_DATABASE_URL"] = f"sqlite:///{path}"
    missing = cli(recovery.ROOT, env, ACTION, str(path))
    assert missing.returncode == 2 and not path.exists()


def test_failed_delete_rolls_back_and_supported_legacy_schema_needs_no_upgrade(tmp_path):
    path = tmp_path / recovery.LEARNER
    env = recovery.environment(tmp_path, tmp_path)
    fixture = recovery.ROOT / "services/api/tests/fixtures/learner-v19.sql"
    with closing(sqlite3.connect(path)) as db:
        db.executescript(fixture.read_text())
        db.executescript("""
            INSERT INTO schema_version (id, version) VALUES (1, 19);
            INSERT INTO auth_sessions (token_hash, csrf_token, expires_at)
                VALUES ('first', 'synthetic', 1), ('second', 'synthetic', 2);
            CREATE TRIGGER fail_reset BEFORE DELETE ON auth_sessions
            WHEN OLD.token_hash = 'second' BEGIN
                SELECT RAISE(FAIL, 'synthetic private diagnostic');
            END;
        """)
        failed = cli(recovery.ROOT, env, ACTION, str(path))
        assert failed.returncode == 2 and failed.stdout == ""
        assert "Could not invalidate sessions" in failed.stderr
        assert "synthetic private diagnostic" not in failed.stderr
        assert db.execute("SELECT count(*) FROM auth_sessions").fetchone() == (2,)

        with db:
            db.execute("DROP TRIGGER fail_reset")
            db.execute("UPDATE schema_version SET version = 9999")
        unsupported = cli(recovery.ROOT, env, ACTION, str(path))
        assert unsupported.returncode == 2 and "requires a supported CloudForge schema" in unsupported.stderr
        assert db.execute("SELECT count(*) FROM auth_sessions").fetchone() == (2,)

        with db:
            db.execute("UPDATE schema_version SET version = 19")
        reset = cli(recovery.ROOT, env, ACTION, str(path))
        assert reset.returncode == 0 and reset.stdout == "Invalidated stored sessions: 2\n"
        assert db.execute("SELECT count(*) FROM auth_sessions").fetchone() == (0,)
        assert db.execute("SELECT version FROM schema_version").fetchone() == (19,)
