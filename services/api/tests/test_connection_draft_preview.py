"""A preview reads one historical witness and one identified, current saved draft."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from cloudforge import connection_comparisons, main
from cloudforge.database import write_session
from cloudforge.models import AuthSession, Base, User
from conftest import ORIGIN
from test_connection_comparisons import check, path, policy_with_miss
from test_exercises import URL, canonical, save, submit


def reviewed_miss(client, finding="worker"):
    miss = check(client, policy_with_miss(finding))
    comparison = client.post(path(miss)).raise_for_status().json()
    return miss, comparison


def revise(client, policy):
    current = client.get(URL).raise_for_status().json()["draft"]["revision"]
    manifest = policy if isinstance(policy, str) else json.dumps(policy)
    return save(client, manifest, current).raise_for_status().json()["revision"]


def preview(client, miss, revision):
    return client.get(path(miss) + "/draft-preview", params={"draft_revision": revision})


def stored_rows(app):
    with app.state.engine.connect() as db:
        return {table.name: db.execute(select(table).order_by(*table.primary_key.columns)).all()
                for table in Base.metadata.sorted_tables}


@pytest.mark.parametrize("variation,draft_decision,score", [
    ("fixed", "deny", 5), ("still-broad", "allow", 4), ("blocks-clients", "deny", 3),
])
def test_prediction_and_full_check_are_independent(app, client, variation, draft_decision, score):
    miss, comparison = reviewed_miss(client)
    policy = policy_with_miss("worker") if variation == "still-broad" else canonical()
    if variation == "blocks-clients":
        policy["spec"]["ingress"] = []
    # Each branch has a distinct saved revision even for functionally equivalent YAML.
    policy["metadata"]["annotations"] = {"draft": variation}
    revision = revise(client, policy)
    before = stored_rows(app)
    checked = preview(client, miss, revision).raise_for_status().json()
    assert checked["status"] == "evaluated" and checked["draft_decision"] == draft_decision
    assert "as intended" in checked["explanation"] if draft_decision == "deny" else "contrary" in checked["explanation"]
    assert checked["draft_revision"] == revision
    assert checked["connection"]["expected"] == "deny" and checked["connection"]["submitted"] == "allow"
    for field in ("result_id", "connection", "snapshot_id", "snapshot_revision"):
        assert checked[field] == comparison[field]
    assert stored_rows(app) == before
    full = submit(client, revision).raise_for_status().json()
    assert full["id"] != miss["id"] and full["score"] == score and full["label"] == "manifest checked"
    if variation == "blocks-clients":
        assert next(row for row in full["feedback"] if row["id"] == "sources")["passed"] is False
    assert client.get(path(miss)).json() == comparison


@pytest.mark.parametrize("change,status", [
    ("malformed", "invalid_manifest"), ("multi-document", "invalid_manifest"), ("wrong-kind", "invalid_manifest"),
    ("wrong-namespace", "destination_not_selected"), ("different-selector", "destination_not_selected"),
    ("egress-only", "ingress_not_selected"), ("all-pods", "evaluated"), ("both-directions", "evaluated"),
    ("match-expression", "evaluated"),
])
def test_validity_and_concrete_destination(client, change, status):
    miss, _ = reviewed_miss(client)
    policy = canonical()
    spec = policy["spec"]
    if change == "malformed":
        policy = "kind: [broken"
    elif change == "multi-document":
        policy = json.dumps(policy) + "\n---\n" + json.dumps(policy)
    elif change == "wrong-kind":
        policy["kind"] = "ConfigMap"
    elif change == "wrong-namespace":
        policy["metadata"]["namespace"] = "reports"
    elif change == "different-selector":
        spec["podSelector"] = {"matchLabels": {"app": "worker"}}
    elif change == "egress-only":
        spec["policyTypes"] = ["Egress"]
        spec.pop("ingress")
    elif change == "all-pods":
        spec["podSelector"] = {}
    elif change == "both-directions":
        spec["policyTypes"] = ["Ingress", "Egress"]
    elif change == "match-expression":
        spec["podSelector"] = {"matchExpressions": [{"key": "missing", "operator": "DoesNotExist"}]}
    answer = preview(client, miss, revise(client, policy)).raise_for_status().json()
    assert answer["status"] == status and bool(answer["explanation"])
    assert answer["draft_decision"] == ("deny" if status == "evaluated" else None)


@pytest.mark.parametrize("finding,decision", [("client", "allow"), ("port", "deny"), ("remote", "deny"), ("protocol", "deny")])
def test_same_endpoint_and_protocol_after_restart(app, client, monkeypatch, tmp_path, finding, decision):
    miss, comparison = reviewed_miss(client, finding)
    revision = revise(client, canonical())
    first = preview(client, miss, revision).raise_for_status().json()
    assert first["connection"] == comparison["connection"] and first["draft_decision"] == decision
    newer_revision = revise(client, policy_with_miss(finding))
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as fresh:
            fresh.cookies.update(client.cookies)
            monkeypatch.setattr(connection_comparisons, "SNAPSHOT", tmp_path / "missing.json")
            before = stored_rows(app)
            assert preview(fresh, miss, revision).status_code == 409
            newer = preview(fresh, miss, newer_revision).raise_for_status().json()
            assert newer["draft_revision"] == newer_revision and newer["connection"] == first["connection"]
            assert newer["draft_decision"] == first["connection"]["submitted"]
            assert fresh.get(path(miss)).json() == comparison
            assert stored_rows(app) == before
    finally:
        restarted.state.engine.dispose()


def test_preview_requires_owned_demonstrated_answer(app, client):
    miss = check(client, policy_with_miss("worker"))
    revision = client.get(URL).json()["draft"]["revision"]
    assert preview(client, miss, revision).status_code == 404
    client.post(path(miss)).raise_for_status()
    with write_session(app.state.engine) as db:
        db.add(User(id="other", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-preview-cookie"), csrf_token="other",
                           user_id="other", expires_at=main.now() + 300))
    with TestClient(app) as foreign:
        assert preview(foreign, miss, revision).status_code == 401
        foreign.cookies.set(main.COOKIE, "other-preview-cookie")
        assert preview(foreign, miss, revision).status_code == 404
    policy = canonical()
    policy["spec"]["ingress"][0]["from"].append({"podSelector": {"matchLabels": {"role": "absent"}}})
    unwitnessed = check(client, policy)
    assert client.post(path(unwitnessed)).raise_for_status().json()["status"] == "insufficient_evidence"
    assert preview(client, unwitnessed, client.get(URL).json()["draft"]["revision"]).status_code == 409
