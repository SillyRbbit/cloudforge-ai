"""Restore a synthetic pre-revocation PostgreSQL backup and reapply the access decision."""
import json
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import tempfile

import httpx

from . import recovery_postgres
from . import rehearse_recovery as recovery


COOKIE = "cf_session"
ATTEMPTS = """
SELECT jsonb_agg(jsonb_build_object('owner', e.owner_id, 'attempt', to_jsonb(a)) ORDER BY a.id)
FROM attempts a JOIN enrollments e ON e.id = a.enrollment_id
"""
BETA_ACCESS = """
SELECT jsonb_build_object(
    'learner', i.redeemed_user_id,
    'revoked', i.revoked_at IS NOT NULL,
    'has_code', i.code_hash IS NOT NULL,
    'sessions', (SELECT count(*) FROM auth_sessions s WHERE s.user_id = i.redeemed_user_id)
)
FROM beta_invitation i WHERE i.id = 1
"""


def query(pg, database, statement):
    return pg.cli("exec", "--user", "postgres", pg.container, "psql", "-XAt",
                  "-v", "ON_ERROR_STOP=1", "-d", database, "-c", statement)


def operator(app, env, action, email):
    # Issue and revoke through the same terminal command available to an operator.
    # The prompt input and any issued code stay inside the rehearsal process.
    return subprocess.run(
        [sys.executable, "-B", "-m", "cloudforge", action], cwd=app / "services/api",
        env=env, input=email + "\n", text=True, capture_output=True, timeout=30, check=True,
    ).stdout


def peer(client, **options):
    return httpx.Client(base_url=client.base_url, headers={"Origin": str(client.base_url).rstrip("/")},
                        trust_env=False, timeout=3, **options)


def invite(client, env, credentials):
    issued = operator(recovery.ROOT, env, "issue-beta-invite", credentials["email"])
    _, marker, code = issued.partition("Invitation code (expires in 24 hours): ")
    recovery.require(marker and len(code.strip()) == 43)
    session = recovery.get(client, "/v1/auth/session")
    response = client.post("/v1/auth/beta-invitations/redeem",
                           headers={"X-CSRF-Token": session["csrf_token"]},
                           json={**credentials, "code": code.strip(), "display_name": "Beta rehearsal learner"})
    recovery.require(response.status_code == 204)
    learner = recovery.authenticate(client, credentials)
    recovery.require(learner.get("beta_learner") is True)
    return learner


def require_access(pg, database, learner, *, revoked):
    expected = {"learner": learner["id"], "revoked": revoked, "has_code": False,
                "sessions": 0 if revoked else 1}
    recovery.require(json.loads(query(pg, database, BETA_ACCESS)) == expected)


def require_beta_denied(client, credentials, cookie, records, *, enabled):
    # Probe the original authenticated cookie before obtaining a new session.
    with peer(client, cookies={COOKIE: cookie}) as stale:
        for link, _ in records:
            response = stale.get(link)
            recovery.require(response.status_code == 401 and response.json()["code"] == "authentication_required")
    with peer(client) as fresh:
        session = recovery.get(fresh, "/v1/auth/session")
        recovery.require(session["user"] is None and (session.get("beta_invites_enabled") is True) == enabled)
        response = fresh.post("/v1/auth/login", json=credentials, headers={"X-CSRF-Token": session["csrf_token"]})
        recovery.require(response.status_code == 401 and response.json()["code"] == "invalid_credentials")


def rehearse():
    with tempfile.TemporaryDirectory(prefix="cloudforge-beta-pg-restore-") as temporary:
        workspace = Path(temporary).resolve()
        data = workspace / "source"
        data.mkdir(mode=0o700)
        with recovery_postgres.disposable_server(workspace) as pg:
            source_env = {**recovery.environment(workspace, data), **pg.environment(pg.source),
                          "CLOUDFORGE_BETA_INVITES": "true"}
            owner_credentials = {"email": "owner@example.test", "password": secrets.token_urlsafe(32)}
            beta_credentials = {"email": "beta@example.test", "password": secrets.token_urlsafe(32)}
            with recovery.stage("Synthetic owner and terminal-invited beta learner save separate results and drafts"):
                recovery.command(["-m", "cloudforge", "init-db"], recovery.ROOT / "services/api", source_env)
                recovery.command(["scripts/install-ai103-pilot.py", "--revision", "3", "--registry", data / recovery.REGISTRY],
                                 recovery.ROOT, source_env)
                with recovery.api(recovery.ROOT, source_env) as client, peer(client) as beta:
                    owner = recovery.authenticate(client, owner_credentials, setup=True)
                    learner = invite(beta, source_env, beta_credentials)
                    _, owner_release, _, _, owner_result, owner_draft, _ = recovery.seed(client)
                    _, beta_release, _, _, beta_result, beta_draft, _ = recovery.seed(beta, lesson_id="check-vision")
                    cookie = beta.cookies.get(COOKIE)
                    recovery.require(cookie and owner["id"] != learner["id"] and owner_release[-1] != beta_release[-1])
                original = json.loads(query(pg, pg.source, ATTEMPTS))
                expected_owners = {saved["id"]: person["id"]
                                   for person, records in ((owner, (owner_result, owner_draft)),
                                                           (learner, (beta_result, beta_draft)))
                                   for _, saved in records}
                recovery.require({row["attempt"]["id"]: row["owner"] for row in original} == expected_owners)
                require_access(pg, pg.source, learner, revoked=False)
                print("PostgreSQL " + query(pg, pg.source, "SHOW server_version"), flush=True)

            bundle = workspace / "bundle"
            with recovery.stage("Verified backup predates the source revocation"):
                recovery.backup(source_env, "create", bundle, "--postgres", "--registry", data / recovery.REGISTRY,
                                "--app-root", recovery.ROOT, "--writers-stopped")
                recovery.backup(source_env, "verify", bundle)
                operator(recovery.ROOT, source_env, "revoke-beta-learner", beta_credentials["email"])
                require_access(pg, pg.source, learner, revoked=True)

            destination = workspace / "restored"
            app = destination / "application"
            restored = app / ".data"
            with recovery.stage("Restore into a separate PostgreSQL database with original records and ownership"):
                recovery.backup(source_env, "restore", bundle, destination)
                pg.restore(restored / "learner.dump")
                pg.retire_source()
                require_access(pg, pg.target, learner, revoked=False)
                recovery.require(json.loads(query(pg, pg.target, ATTEMPTS)) == original)

            restored_env = {**recovery.environment(workspace, restored), **pg.environment(pg.target),
                            "CLOUDFORGE_BETA_INVITES": "false"}
            with recovery.stage("Restored API with beta disabled denies the restored session and a fresh sign-in"):
                # The API helper verifies current_database() on its app engine before serving.
                with recovery.api(app, restored_env) as client:
                    require_beta_denied(client, beta_credentials, cookie, (beta_result, beta_draft), enabled=False)

            with recovery.stage("Reapply the revocation with beta disabled and confirm session removal"):
                operator(app, restored_env, "revoke-beta-learner", beta_credentials["email"])
                require_access(pg, pg.target, learner, revoked=True)

            with recovery.stage("With beta re-enabled, old and fresh beta access stay closed and owner links reopen"):
                with recovery.api(app, {**restored_env, "CLOUDFORGE_BETA_INVITES": "true"}) as client:
                    require_beta_denied(client, beta_credentials, cookie, (beta_result, beta_draft), enabled=True)
                    recovery.require(recovery.authenticate(client, owner_credentials) == owner)
                    for link, saved in (owner_result, owner_draft):
                        recovery.require(recovery.evidence(recovery.get(client, link)) == saved)
                recovery.require(json.loads(query(pg, pg.target, ATTEMPTS)) == original)


def main():
    previous = signal.signal(signal.SIGTERM, recovery.interrupt)
    try:
        rehearse()
    except (recovery.RehearsalError, recovery_postgres.PostgresError) as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted PostgreSQL beta restore rehearsal", file=sys.stderr)
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous)
    return 0


if __name__ == "__main__":
    sys.exit(main())
