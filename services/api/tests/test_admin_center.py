from cloudforge import admin_center, beta_access, main
from cloudforge.database import write_session
from conftest import anonymous_client
from test_beta_access import issue
from test_beta_revocation import LEARNER, redeem, sign_in
from cloudforge.enrolled_courses import MAX_LEARNER_REVISION
from test_enrolled_courses import catalog, publish

PATH = "/v1/admin/overview"


def test_owner_gate_precedes_registry_read(app, client, monkeypatch):
    redeem(app)
    def unexpected_read():
        raise AssertionError("Registry read before authorization")
    monkeypatch.setattr(admin_center, "release_rows", unexpected_read)
    with anonymous_client(app) as visitor:
        assert visitor.get(PATH).status_code == 401
        sign_in(visitor)
        assert visitor.get(PATH).status_code == 403
        assert not visitor.get("/v1/auth/session").json()["user"].get("installation_owner")


def test_access_states_and_secret_filtering(app, client, monkeypatch, tmp_path):
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(tmp_path / "registry"))
    def access():
        response = client.get(PATH).raise_for_status()
        assert "no-store" in response.headers["cache-control"]
        return response.json()["access"]
    assert client.get("/v1/auth/session").json()["user"]["installation_owner"]
    assert access()["invitation"] == "none"
    assert not access()["beta_enabled"]
    instant = main.now()
    monkeypatch.setattr(main, "now", lambda: instant)
    code = issue(app, timestamp=instant - beta_access.INVITE_TTL + 3600)
    assert access()["expires_soon"]
    assert access()["invitation"] == "pending"
    assert code not in client.get(PATH).text and "code_hash" not in client.get(PATH).text
    instant += 3600
    assert access()["invitation"] == "expired"
    with write_session(app.state.engine) as db:
        beta_access.cancel(db)
    assert access()["invitation"] == "canceled"
    redeem(app)
    assert access()["invitation"] == "redeemed"
    assert access()["learner_status"] == "active"
    app.state.beta_invites_enabled = False
    assert access()["learner_status"] == "paused"
    with write_session(app.state.engine) as db:
        beta_access.revoke(db, LEARNER, clock=main.now)
    assert access()["learner_status"] == "revoked"


def test_registry_defaults_and_unavailable_source(client, catalog, tmp_path, monkeypatch):
    publish(tmp_path, catalog, "north", revision=2)
    rows = client.get(PATH).raise_for_status().json()["releases"]
    assert [(row["package_revision"], row["enrollment"]) for row in rows if row["certification_id"] == "north"] == [
        (1, "available"), (2, "inactive")]
    too_large = MAX_LEARNER_REVISION + 1
    publish(tmp_path, catalog, "oversized", revision=too_large)
    catalog.activate("training", "oversized", "2026.1", too_large, 0)
    oversized = next(row for row in client.get(PATH).raise_for_status().json()["releases"]
                     if row["certification_id"] == "oversized")
    assert oversized["enrollment"] == "ineligible" and oversized["reason"]
    unreadable = tmp_path / "corrupt.sqlite3"
    unreadable.write_bytes(b"synthetic corrupt registry")
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(unreadable))
    result = client.get(PATH).raise_for_status().json()
    assert result["releases"] is None and result["access"]["owner_email"]
    monkeypatch.setattr(admin_center.packages, "catalog", lambda _: {"releases": [], "active": []})
    assert client.get(PATH).raise_for_status().json()["releases"] == []
