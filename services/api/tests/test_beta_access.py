from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from cloudforge import beta_access, main
from cloudforge.database import SCHEMA_VERSION, initialize, write_session
from cloudforge.models import BetaInvitation, Enrollment, SchemaVersion, User

from conftest import ORIGIN, PASSWORD, anonymous_client

REDEEM = "/v1/auth/beta-invitations/redeem"
LEARNER = "beta@example.test"


def payload(code, email=LEARNER):
    return {"email": email, "display_name": "Invited learner", "password": PASSWORD, "code": code}


def issue(app, email=LEARNER, timestamp=None):
    with write_session(app.state.engine) as db:
        return beta_access.issue(db, email, main.now() if timestamp is None else timestamp)


def identity(client):
    return client.get("/v1/auth/session").raise_for_status().json()


def test_beta_is_opt_in_and_owner_setup_does_not_issue_invites(app, client):
    with anonymous_client(app) as visitor:
        assert identity(visitor).get("beta_invites_enabled") is None
        assert visitor.post(REDEEM, json=payload(issue(app))).status_code == 404
        app.state.beta_invites_enabled = True
        assert identity(visitor)["beta_invites_enabled"] is True
        assert identity(client).get("beta_invites_enabled") is None
        assert visitor.post("/v1/auth/setup", json=payload("unused") | {"code": None}).status_code == 422
        assert visitor.post("/v1/auth/setup", json={
            "email": LEARNER, "password": PASSWORD, "display_name": "Another owner",
        }).status_code == 409
        assert client.post(REDEEM, json=payload("unused")).json()["code"] == "sign_out_required"
    with Session(app.state.engine) as db:
        assert len(db.scalars(select(User)).all()) == 1


def test_invitation_needs_initialized_owner_and_email_cannot_overlap(app):
    app.state.beta_invites_enabled = True
    with anonymous_client(app) as visitor:
        assert identity(visitor)["setup_required"] is True
        assert identity(visitor).get("beta_invites_enabled") is None
        with pytest.raises(ValueError, match="Create the owner account"):
            issue(app)
        assert visitor.post("/v1/auth/setup", json={
            "email": LEARNER, "display_name": "Owner", "password": PASSWORD,
        }).status_code == 200
    with pytest.raises(ValueError, match="already belongs"):
        issue(app, "  BETA@EXAMPLE.TEST  ")


def test_reissue_cancel_expiry_and_wrong_email_preserve_owner(app, client):
    app.state.beta_invites_enabled = True
    owner = identity(client)["user"]
    first = issue(app)
    replacement = issue(app, " BETA@example.test ")
    assert replacement != first
    with anonymous_client(app) as visitor:
        invalid = visitor.post(REDEEM, json=payload(first))
        assert invalid.status_code == 400
        assert visitor.post(REDEEM, json=payload(replacement, "wrong@example.test")).json() == invalid.json()
        with write_session(app.state.engine) as db:
            assert beta_access.cancel(db) is True
        assert visitor.post(REDEEM, json=payload(replacement)).json() == invalid.json()
        expired = issue(app, timestamp=main.now() - beta_access.INVITE_TTL)
        assert visitor.post(REDEEM, json=payload(expired)).json() == invalid.json()
        fresh = issue(app)
        assert visitor.post(REDEEM, json=payload(fresh), headers={"Origin": "https://example.test"}).status_code == 403
        assert visitor.post(REDEEM, json=payload(fresh), headers={"X-CSRF-Token": "wrong"}).status_code == 403
        assert visitor.post(REDEEM, json=payload(fresh, " BETA@EXAMPLE.TEST ")).status_code == 204
        assert identity(visitor)["user"] is None
    assert identity(client)["user"] == owner
    with Session(app.state.engine) as db:
        row = db.get(BetaInvitation, 1)
        assert row.code_hash is None
        assert row.redeemed_user_id != owner["id"]
        native = db.get(Enrollment, row.redeemed_user_id)
        assert native.owner_id == row.redeemed_user_id
        assert db.get(Enrollment, owner["id"]).package_revision == native.package_revision
    with pytest.raises(ValueError, match="seat already belongs"):
        issue(app, "third@example.test")


def test_redeem_is_atomic_under_concurrent_replay(app, client):
    app.state.beta_invites_enabled = True
    owner_id = identity(client)["user"]["id"]
    code = issue(app)
    with Session(app.state.engine) as db:
        invitation = db.get(BetaInvitation, 1)
        assert invitation.code_hash != code
        assert len(invitation.code_hash) == 64

    def claim():
        with anonymous_client(app) as visitor:
            return visitor.post(REDEEM, json=payload(code)).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _: claim(), range(2))) == [204, 400]
    with Session(app.state.engine) as db:
        learners = db.scalars(select(User).order_by(User.owner_slot)).all()
        assert len(learners) == 2
        assert learners[0].id == owner_id
        assert learners[1].owner_slot == 2
        assert set(db.scalars(select(Enrollment.owner_id))) == {learner.id for learner in learners}


def test_redemption_limits_failures_without_consuming_the_invite(app, client, monkeypatch):
    app.state.beta_invites_enabled = True
    code = issue(app)
    now = main.now()
    monkeypatch.setattr(main, "now", lambda: now)
    with anonymous_client(app) as visitor:
        for _ in range(beta_access.MAX_FAILURES):
            assert visitor.post(REDEEM, json=payload("incorrect")).status_code == 400
        assert visitor.post(REDEEM, json=payload(code)).status_code == 429
        now += beta_access.LIMIT_WINDOW + 1
        assert visitor.post(REDEEM, json=payload(code)).status_code == 204


def test_beta_login_is_flagged_and_operator_routes_stay_closed(app, client):
    owner_id = identity(client)["user"]["id"]
    app.state.beta_invites_enabled = True
    code = issue(app)
    with anonymous_client(app) as learner:
        assert learner.post(REDEEM, json=payload(code)).status_code == 204
        signed_in = learner.post("/v1/auth/login", json={"email": LEARNER, "password": PASSWORD}).raise_for_status().json()
        learner.headers["X-CSRF-Token"] = signed_in["csrf_token"]
        user = signed_in["user"]
        assert user["id"] != owner_id and user["beta_learner"] is True
        assert learner.get("/v1/progress").status_code == 200
        for path in ("/v1/live-lab/runs", "/v1/cka/mock-exams/availability"):
            assert learner.get(path).json()["code"] == "operator_access_required"
        assert learner.post("/v1/live-lab/runs", json={}).status_code == 403
        assert client.get("/v1/live-lab/runs").status_code == 200
        app.state.beta_invites_enabled = False
        assert learner.get("/v1/progress").status_code == 401
        assert client.get("/v1/progress").status_code == 200
    with anonymous_client(app) as visitor:
        assert visitor.post("/v1/auth/login", json={"email": LEARNER, "password": PASSWORD}).status_code == 401


def test_schema_30_upgrade_preserves_owner_and_existing_attempt(app, client):
    owner_id = identity(client)["user"]["id"]
    result = client.post("/v1/attempts", headers={"Idempotency-Key": "before-invite-upgrade"}, json={}).raise_for_status().json()
    with app.state.engine.begin() as db:
        BetaInvitation.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=30 WHERE id=1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    with Session(app.state.engine) as db:
        assert db.get(SchemaVersion, 1).version == SCHEMA_VERSION
        assert db.get(BetaInvitation, 1) is None
    assert identity(client)["user"]["id"] == owner_id
    reopened = client.get("/v1/attempts/" + result["id"]).raise_for_status().json()
    assert (reopened["id"], reopened["deadline_at"]) == (result["id"], result["deadline_at"])
