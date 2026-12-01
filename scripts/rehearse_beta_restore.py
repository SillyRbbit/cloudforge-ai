"""Rehearse restoring a pre-revocation private beta SQLite backup on loopback."""
from contextlib import contextmanager
from dataclasses import dataclass
import argparse
import hashlib
from pathlib import Path
import re
import secrets
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

import httpx

from . import backup_recovery
from .rehearse_recovery import (
    LEARNER, ROOT, RehearsalError, api, authenticate, backup, command,
    environment, evidence, get, interrupt, require, stage,
)

EXERCISE = "/v1/exercises/cka-network-policy-ingress"


@dataclass(frozen=True)
class SavedWork:
    attempt_link: str
    result: dict
    draft: dict


def terminal(app_root, env, action, email):
    completed = subprocess.run(
        [sys.executable, "-B", "-m", "cloudforge", action],
        cwd=app_root / "services/api", env=env, input=email + "\n",
        text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        check=True, timeout=30,
    )
    return completed.stdout


@contextmanager
def peer(client):
    with httpx.Client(base_url=client.base_url, headers={"Origin": str(client.base_url).rstrip("/")},
                      trust_env=False, timeout=3) as other:
        yield other


def accept_invitation(visitor, credentials, code):
    session = get(visitor, "/v1/auth/session")
    require(session["user"] is None and session["beta_invites_enabled"] is True)
    visitor.headers["X-CSRF-Token"] = session["csrf_token"]
    response = visitor.post("/v1/auth/beta-invitations/redeem",
                            json={**credentials, "display_name": "Synthetic beta learner", "code": code})
    require(response.status_code == 204)


def save_work(client, account_label, option_index):
    attempt = client.post("/v1/attempts", json={}, headers={"Idempotency-Key": secrets.token_hex(16)})
    attempt = attempt.raise_for_status().json()
    url = "/v1/attempts/" + attempt["id"]
    question = attempt["questions"][0]
    option = question["options"][option_index]["id"]
    client.put(f"{url}/responses/{question['id']}",
               json={"option_id": option, "revision": attempt["revision"]}).raise_for_status()
    result = evidence(client.post(url + "/submit", json={}).raise_for_status().json())
    require(result["status"] == "submitted" and isinstance(result["score"], int)
            and result["deadline_at"] and result["questions"][0]["selected_option_id"] == option)

    exercise = get(client, EXERCISE)
    require(exercise["draft"] is None)
    manifest = f"apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: rehearsal-{account_label}\n"
    draft = client.put(EXERCISE + "/draft", json={"manifest": manifest, "revision": 0,
                       "exercise_revision": exercise["exercise"]["revision"]}).raise_for_status().json()
    require(draft["manifest"] == manifest and draft["revision"] > 0)
    return SavedWork(url, result, draft)


def verify_work(client, own, other):
    require(evidence(get(client, own.attempt_link)) == own.result)
    require(get(client, EXERCISE)["draft"] == own.draft)
    require(client.get(other.attempt_link).status_code == 404)


def saved_rows(database, work):
    # Compare private values in memory. Use enrollment joins to prove ownership,
    # including for the learner whose restored API access is intentionally blocked.
    with backup_recovery.sqlite_read(database) as db:
        db.row_factory = sqlite3.Row
        accounts = db.execute("SELECT id, owner_slot, email, display_name FROM users ORDER BY owner_slot").fetchall()
        enrollments = db.execute("SELECT * FROM enrollments ORDER BY owner_id").fetchall()
        attempts = db.execute("""
            SELECT e.owner_id, a.* FROM attempts a JOIN enrollments e ON e.id = a.enrollment_id
            ORDER BY e.owner_id, a.id
        """).fetchall()
        drafts = db.execute("""
            SELECT e.owner_id, d.* FROM exercise_drafts d JOIN enrollments e ON e.id = d.enrollment_id
            ORDER BY e.owner_id, d.exercise_id
        """).fetchall()
    require({(row["owner_id"], row["id"]) for row in attempts}
            == {(owner, saved.result["id"]) for owner, saved in work.items()})
    require({(row["owner_id"], row["manifest"]) for row in drafts}
            == {(owner, saved.draft["manifest"]) for owner, saved in work.items()})
    require(len(accounts) == len(enrollments) == len(attempts) == len(drafts) == 2)
    return accounts, enrollments, attempts, drafts


def verify_grant(database, learner_id, token, *, revoked):
    with backup_recovery.sqlite_read(database) as db:
        grant, = db.execute("SELECT revoked_at, code_hash FROM beta_invitation WHERE redeemed_user_id = ?",
                            (learner_id,)).fetchall()
        if revoked:
            require(grant[0] is not None and grant[1] is None)
            require(not db.execute("SELECT 1 FROM auth_sessions WHERE user_id = ?", (learner_id,)).fetchone())
        else:
            require(grant == (None, None))
            digest = hashlib.sha256(token.encode()).hexdigest()
            session = db.execute("SELECT user_id, expires_at FROM auth_sessions WHERE token_hash = ?",
                                 (digest,)).fetchone()
            require(session is not None and session[0] == learner_id and session[1] > time.time())


def verify_beta_denied(client, credentials, stale_token, beta_work):
    with peer(client) as stale:
        stale.cookies.set("cf_session", stale_token)
        for path in (beta_work.attempt_link, EXERCISE):
            require(stale.get(path).status_code == 401)
    with peer(client) as visitor:
        session = get(visitor, "/v1/auth/session")
        visitor.headers["X-CSRF-Token"] = session["csrf_token"]
        require(visitor.post("/v1/auth/login", json=credentials).status_code == 401)
        require(get(visitor, "/v1/auth/session")["user"] is None)


def rehearse():
    with tempfile.TemporaryDirectory(prefix="cloudforge-beta-restore-") as temporary:
        workspace = Path(temporary).resolve()
        source = workspace / "source"
        source.mkdir(mode=0o700)
        source_env = {**environment(workspace, source), "CLOUDFORGE_BETA_INVITES": "true"}
        owner_credentials = {"email": "owner@example.test", "password": secrets.token_urlsafe(32)}
        beta_credentials = {"email": "beta@example.test", "password": secrets.token_urlsafe(32)}

        with stage("Source owner and invited beta learner save separate results and drafts"):
            command(["-m", "cloudforge", "init-db"], ROOT / "services/api", source_env)
            with api(ROOT, source_env) as owner_client, peer(owner_client) as beta_client:
                owner = authenticate(owner_client, owner_credentials, setup=True)
                output = terminal(ROOT, source_env, "issue-beta-invite", beta_credentials["email"])
                match = re.search(r"Invitation code \(expires in 24 hours\): ([A-Za-z0-9_-]{43})$", output)
                require(match is not None)
                accept_invitation(beta_client, beta_credentials, match[1])
                learner = authenticate(beta_client, beta_credentials)
                require(learner.get("beta_learner") is True and learner["id"] != owner["id"])
                owner_work = save_work(owner_client, "owner", 0)
                beta_work = save_work(beta_client, "beta", 1)
                verify_work(owner_client, owner_work, beta_work)
                verify_work(beta_client, beta_work, owner_work)
                stale_token = beta_client.cookies["cf_session"]
            work = {owner["id"]: owner_work, learner["id"]: beta_work}
            original = saved_rows(source / LEARNER, work)
            verify_grant(source / LEARNER, learner["id"], stale_token, revoked=False)

        bundle = workspace / "bundle"
        with stage("Quiescent pre-revocation backup verified"):
            backup(source_env, "create", bundle, "--sqlite", source / LEARNER,
                   "--without-registry", "--app-root", ROOT, "--writers-stopped")
            backup(source_env, "verify", bundle)
            verify_grant(bundle / "learner.sqlite3", learner["id"], stale_token, revoked=False)
        with stage("Operator revokes beta access on the source after backup"):
            terminal(ROOT, source_env, "revoke-beta-learner", beta_credentials["email"])
            verify_grant(source / LEARNER, learner["id"], stale_token, revoked=True)
            require(saved_rows(source / LEARNER, work) == original)

        destination = workspace / "restored"
        app = destination / "application"
        restored = app / ".data"
        database = restored / LEARNER
        paused_env = {**environment(workspace, restored), "CLOUDFORGE_BETA_INVITES": "false"}
        with stage("Separate restore preserves both accounts and their original work"):
            backup(source_env, "restore", bundle, destination)
            require(saved_rows(database, work) == original)
            verify_grant(database, learner["id"], stale_token, revoked=False)
        with stage("Beta disabled denies a restored session and fresh beta sign-in"):
            with api(app, paused_env) as client:
                verify_beta_denied(client, beta_credentials, stale_token, beta_work)
            verify_grant(database, learner["id"], stale_token, revoked=False)
        with stage("Operator reapplies revocation before enabling beta access"):
            terminal(app, paused_env, "revoke-beta-learner", beta_credentials["email"])
            verify_grant(database, learner["id"], stale_token, revoked=True)
            require(saved_rows(database, work) == original)

        with stage("Beta enabled still denies the revoked learner and the owner reopens original work"):
            enabled_env = {**paused_env, "CLOUDFORGE_BETA_INVITES": "true"}
            with api(app, enabled_env) as client:
                require(get(client, "/v1/auth/session")["beta_invites_enabled"] is True)
                verify_beta_denied(client, beta_credentials, stale_token, beta_work)
                require(authenticate(client, owner_credentials) == owner)
                verify_work(client, owner_work, beta_work)
            require(saved_rows(database, work) == original)
            backup(source_env, "verify", bundle)


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        rehearse()
    except RehearsalError as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted private beta restore rehearsal", file=sys.stderr)
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous)
    print("SQLite private beta restore passed using synthetic data.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
