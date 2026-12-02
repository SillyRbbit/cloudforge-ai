from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import Event

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from cloudforge import beta_access, main
from cloudforge.database import SCHEMA_VERSION, initialize, write_session
from cloudforge.models import AuthSession, Base, BetaRecovery, SchemaVersion
from conftest import PASSWORD, anonymous_client
from test_beta_revocation import LEARNER, LOGIN, answer, identity, redeem, revoke, sign_in, start

RESET = "/v1/auth/beta-recovery/redeem"
NEW_PASSWORD = "another fixture password for recovery"


def issue(app, email=LEARNER, *, clock=None):
    with write_session(app.state.engine) as db:
        return beta_access.issue_recovery(db, email, clock=clock or main.now)


def reset(code, email=LEARNER):
    return {"email": email, "code": code, "password": NEW_PASSWORD}


def learning_state(app):
    auth_tables = {"users", "auth_sessions", "login_limits", "beta_recovery"}
    with Session(app.state.engine) as db:
        return {table.name: db.execute(select(table).order_by(*table.primary_key.columns)).all()
                for table in Base.metadata.sorted_tables if table.name not in auth_tables}


def test_reset_replaces_password_ends_sessions_and_preserves_learning(app, client):
    redeem(app)
    owner_id = identity(client)["user"]["id"]
    client.post("/v1/live-lab/runs", json={"lab_type": "practical"}).raise_for_status()
    with anonymous_client(app) as first, anonymous_client(app) as second, anonymous_client(app) as visitor:
        learner_id = sign_in(first)
        assert sign_in(second) == learner_id
        completed = start(first, "before-beta-reset-result")
        first.post(f"/v1/attempts/{completed['id']}/submit", json={}).raise_for_status()
        draft = answer(first, start(first, "before-beta-reset-draft")).raise_for_status().json()
        before = learning_state(app)
        code = issue(app, " BETA@EXAMPLE.TEST ")
        with Session(app.state.engine) as db:
            assert db.get(BetaRecovery, learner_id).code_hash == main.token_hash(code)
        assert first.post(RESET, json=reset(code)).status_code == 409
        assert visitor.post(RESET, json=reset(code), headers={"X-CSRF-Token": "invalid"}).status_code == 403
        response = visitor.post(RESET, json=reset(code))
        assert response.status_code == 204 and not response.content
        assert identity(visitor)["user"] is None
        assert visitor.post(RESET, json=reset(code)).status_code == 400
        for old in (first, second):
            assert old.get("/v1/progress").status_code == 401
            assert answer(old, draft).status_code == 401
        with Session(app.state.engine) as db:
            assert db.get(BetaRecovery, learner_id) is None
            assert db.scalar(select(AuthSession).where(AuthSession.user_id == learner_id)) is None
        assert visitor.post(LOGIN, json={"email": LEARNER, "password": PASSWORD}).status_code == 401
        new = visitor.post(LOGIN, json={"email": LEARNER, "password": NEW_PASSWORD}).raise_for_status()
        assert new.json()["user"]["id"] == learner_id
        assert identity(client)["user"]["id"] == owner_id
        assert learning_state(app) == before


def test_expiry_replacement_pause_and_revocation(app, client, monkeypatch):
    redeem(app)
    with pytest.raises(ValueError, match="active beta learner"):
        issue(app, "owner@example.com")
    instant = main.now()
    monkeypatch.setattr(main, "now", lambda: instant)
    with anonymous_client(app) as visitor:
        old = issue(app)
        code = issue(app)
        invalid = visitor.post(RESET, json=reset(old))
        assert invalid.status_code == 400
        assert visitor.post(RESET, json=reset(code, "owner@example.com")).json() == invalid.json()
        instant += beta_access.RECOVERY_TTL
        assert visitor.post(RESET, json=reset(code)).json() == invalid.json()
        fresh = issue(app)
        app.state.beta_invites_enabled = False
        assert visitor.post(RESET, json=reset(fresh)).status_code == 404
        app.state.beta_invites_enabled = True
        assert revoke(app)
        assert visitor.post(RESET, json=reset(fresh)).json() == invalid.json()
        assert visitor.post(LOGIN, json={"email": LEARNER, "password": NEW_PASSWORD}).status_code == 401
    with Session(app.state.engine) as db:
        assert db.scalar(select(BetaRecovery)) is None
    with pytest.raises(ValueError, match="active beta learner"):
        issue(app)


def test_recovery_failures_are_throttled_and_keep_the_code(app, client, monkeypatch):
    redeem(app)
    instant = main.now()
    monkeypatch.setattr(main, "now", lambda: instant)
    code = issue(app)
    with anonymous_client(app) as visitor:
        for _ in range(beta_access.MAX_FAILURES):
            assert visitor.post(RESET, json=reset("incorrect")).status_code == 400
        assert visitor.post(RESET, json=reset(code)).status_code == 429
        instant += beta_access.LIMIT_WINDOW
        assert visitor.post(RESET, json=reset(code)).status_code == 204


def test_recovery_has_one_winner_under_concurrent_reuse(app, client):
    redeem(app)
    code = issue(app)

    def use_code():
        with anonymous_client(app) as visitor:
            return visitor.post(RESET, json=reset(code)).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _: use_code(), range(2))) == [204, 400]


def test_reset_denies_learner_write_waiting_for_commit(app, client, monkeypatch):
    redeem(app)
    with anonymous_client(app) as learner:
        learner_id = sign_in(learner)
        draft = start(learner, "concurrent-reset")
        code = issue(app)
        write_started = Event()
        original = beta_access.learner_invitation

        def observed(db, user_id, *, lock=False):
            if lock and user_id == learner_id:
                write_started.set()
            return original(db, user_id, lock=lock)

        monkeypatch.setattr(beta_access, "learner_invitation", observed)
        with ThreadPoolExecutor(1) as pool:
            with write_session(app.state.engine) as db:
                result = beta_access.redeem_recovery(db, main.RedeemBetaRecovery(**reset(code)), "fixture",
                                                      clock=main.now, hash_password=main.HASHER.hash)
                assert result == "redeemed"
                saving = pool.submit(answer, learner, draft)
                # PostgreSQL can read the old session before waiting on the invitation lock.
                # SQLite waits for the write transaction before checking the cookie.
                if db.bind.dialect.name == "postgresql":
                    assert write_started.wait(5)
                with pytest.raises(TimeoutError):
                    saving.result(timeout=0.25)
            assert saving.result(timeout=10).status_code == 401


def test_schema_32_upgrade_preserves_existing_beta_access(app, client):
    redeem(app)
    with anonymous_client(app) as learner:
        learner_id = sign_in(learner)
        attempt = start(learner, "before-beta-recovery-schema")
        with app.state.engine.begin() as db:
            BetaRecovery.__table__.drop(db)
            db.execute(text("UPDATE schema_version SET version=32 WHERE id=1"))
        initialize(app.state.engine)
        initialize(app.state.engine)
        with Session(app.state.engine) as db:
            assert db.get(SchemaVersion, 1).version == SCHEMA_VERSION
            assert db.get(BetaRecovery, learner_id) is None
        assert identity(learner)["user"]["id"] == learner_id
        saved = learner.get("/v1/attempts/" + attempt["id"]).raise_for_status().json()
        assert saved["deadline_at"] == attempt["deadline_at"]
        assert issue(app)
