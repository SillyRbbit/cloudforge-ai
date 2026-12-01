from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import Event

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from cloudforge import beta_access, main
from cloudforge.database import SCHEMA_VERSION, initialize, write_session
from cloudforge.models import Attempt, AuthSession, BetaInvitation, Enrollment, SchemaVersion, StudyPlan, User

from conftest import PASSWORD, anonymous_client
from test_beta_access import LEARNER, REDEEM, identity, issue, payload

LOGIN = "/v1/auth/login"


def redeem(app):
    app.state.beta_invites_enabled = True
    code = issue(app)
    with anonymous_client(app) as visitor:
        assert visitor.post(REDEEM, json=payload(code)).status_code == 204
    return code


def sign_in(learner):
    result = learner.post(LOGIN, json={"email": LEARNER, "password": PASSWORD}).raise_for_status().json()
    learner.headers["X-CSRF-Token"] = result["csrf_token"]
    return result["user"]["id"]


def start(client, key):
    return client.post("/v1/attempts", json={}, headers={"Idempotency-Key": key}).raise_for_status().json()


def answer(client, attempt):
    first = attempt["questions"][0]
    return client.put("/v1/attempts/" + attempt["id"] + "/responses/" + first["id"], json={
        "option_id": first["options"][0]["id"], "revision": attempt["revision"],
    })


def revoke(app, email=LEARNER):
    with write_session(app.state.engine) as db:
        return beta_access.revoke(db, email, clock=main.now)


def test_revocation_clears_beta_credentials_and_preserves_records_in_one_transaction(app, client):
    owner_id = identity(client)["user"]["id"]
    owner_attempt = start(client, "owner-before-revocation")
    code = redeem(app)
    with anonymous_client(app) as first, anonymous_client(app) as second, anonymous_client(app) as signed_out:
        learner_id = sign_in(first)
        assert sign_in(second) == learner_id
        draft = answer(first, start(first, "learner-before-revocation")).raise_for_status().json()
        code_hash = main.token_hash(code)
        # Simulate a stale grant record to verify the revocation transaction clears it.
        with write_session(app.state.engine) as db:
            db.get(BetaInvitation, 1).code_hash = code_hash
        with pytest.raises(ValueError, match="does not match"):
            revoke(app, "owner@example.com")
        with pytest.raises(RuntimeError, match="abort the transaction"):
            with write_session(app.state.engine) as db:
                assert beta_access.revoke(db, LEARNER, clock=main.now)
                raise RuntimeError("abort the transaction")
        assert identity(first)["user"]["id"] == learner_id
        assert identity(second)["user"]["id"] == learner_id
        with Session(app.state.engine) as db:
            assert db.get(BetaInvitation, 1).code_hash == code_hash

        assert revoke(app, " BETA@EXAMPLE.TEST ") is True
        with Session(app.state.engine) as db:
            invitation = db.get(BetaInvitation, 1)
            revoked_at = invitation.revoked_at
            assert revoked_at is not None and invitation.code_hash is None
            assert invitation.redeemed_user_id == learner_id
            assert not db.scalars(select(AuthSession).where(AuthSession.user_id == learner_id)).all()
            assert db.scalar(select(AuthSession).where(AuthSession.user_id == owner_id)) is not None
            assert db.get(User, learner_id) is not None and db.get(Enrollment, learner_id) is not None
            saved = db.get(Attempt, draft["id"])
            assert saved.enrollment_id == learner_id and saved.revision == draft["revision"]
            assert main.iso(saved.deadline_at) == draft["deadline_at"]
        for session in (first, second):
            assert session.get("/v1/progress").status_code == 401
            assert answer(session, draft).status_code == 401
        assert signed_out.post(REDEEM, json=payload(code)).status_code == 400
        assert signed_out.post(LOGIN, json={"email": LEARNER, "password": PASSWORD}).status_code == 401
        assert revoke(app) is False
        with Session(app.state.engine) as db:
            assert db.get(BetaInvitation, 1).revoked_at == revoked_at
        with pytest.raises(ValueError, match="seat already belongs"):
            issue(app, "another@example.test")
        assert identity(client)["user"]["id"] == owner_id
        reopened = client.get("/v1/attempts/" + owner_attempt["id"]).raise_for_status().json()
        assert reopened["deadline_at"] == owner_attempt["deadline_at"]


def test_revoke_waits_for_an_already_authorized_write(app, client, monkeypatch):
    redeem(app)
    with anonymous_client(app) as learner:
        sign_in(learner)
        attempt = start(learner, "write-before-revocation")
        before_commit, allow_commit, revocation_started = Event(), Event(), Event()
        original_save = main.update_answer

        def held_save(*args, **kwargs):
            before_commit.set()
            assert allow_commit.wait(10), "write never released"
            return original_save(*args, **kwargs)

        def revoke_after_write():
            revocation_started.set()
            return revoke(app)

        monkeypatch.setattr(main, "update_answer", held_save)
        with ThreadPoolExecutor(2) as pool:
            saving = pool.submit(answer, learner, attempt)
            try:
                assert before_commit.wait(5), "learner write never started"
                revoking = pool.submit(revoke_after_write)
                assert revocation_started.wait(5), "revocation never started"
                with pytest.raises(TimeoutError):
                    revoking.result(timeout=0.25)
            finally:
                allow_commit.set()
            saved = saving.result(timeout=10).raise_for_status().json()
            assert revoking.result(timeout=10) is True
        assert answer(learner, saved).status_code == 401
        with Session(app.state.engine) as db:
            assert db.get(Attempt, saved["id"]).revision == saved["revision"]


def test_revocation_wins_against_waiting_password_login_and_write(app, client):
    redeem(app)
    with anonymous_client(app) as learner, anonymous_client(app) as signed_out:
        learner_id = sign_in(learner)
        attempt = start(learner, "revocation-before-write")
        plan = {"start_date": "2026-11-30", "weekly_minutes": 120, "revision": None}
        write_started, login_started = Event(), Event()

        def save_plan():
            write_started.set()
            return learner.put("/v1/study-plan", json=plan)

        def login():
            login_started.set()
            return signed_out.post(LOGIN, json={"email": LEARNER, "password": PASSWORD})

        with ThreadPoolExecutor(2) as pool:
            with write_session(app.state.engine) as db:
                assert beta_access.revoke(db, LEARNER, clock=main.now)
                saving = pool.submit(save_plan)
                signing_in = pool.submit(login)
                assert write_started.wait(5) and login_started.wait(5)
                for request in (saving, signing_in):
                    with pytest.raises(TimeoutError):
                        request.result(timeout=0.25)
            assert saving.result(timeout=10).status_code == 401
            assert signing_in.result(timeout=10).status_code == 401
        with Session(app.state.engine) as db:
            assert db.get(StudyPlan, learner_id) is None
            assert db.get(Attempt, attempt["id"]).revision == attempt["revision"]
            assert not db.scalars(select(AuthSession).where(AuthSession.user_id == learner_id)).all()


def test_schema_31_upgrade_keeps_existing_beta_account_and_sessions(app, client):
    redeem(app)
    with anonymous_client(app) as learner:
        learner_id = sign_in(learner)
        attempt = start(learner, "before-beta-revocation-schema")
        with app.state.engine.begin() as db:
            db.execute(text("ALTER TABLE beta_invitation DROP COLUMN revoked_at"))
            db.execute(text("UPDATE schema_version SET version=31 WHERE id=1"))
        initialize(app.state.engine)
        initialize(app.state.engine)
        with Session(app.state.engine) as db:
            assert db.get(SchemaVersion, 1).version == SCHEMA_VERSION
            invitation = db.get(BetaInvitation, 1)
            assert invitation.redeemed_user_id == learner_id and invitation.revoked_at is None
        assert identity(learner)["user"]["id"] == learner_id
        saved = learner.get("/v1/attempts/" + attempt["id"]).raise_for_status().json()
        assert (saved["id"], saved["deadline_at"]) == (attempt["id"], attempt["deadline_at"])
