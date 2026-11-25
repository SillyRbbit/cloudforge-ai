"""Static witnesses from pinned NetworkPolicy results and the original teaching snapshot."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from cloudforge import coach, connection_comparisons, main
from cloudforge.database import initialize, write_session
from cloudforge.models import AuthSession, ExerciseResult, PolicyConnectionComparison, User
from conftest import ORIGIN
from test_exercises import URL, canonical, save, submit


def check(client, policy):
    draft = client.get(URL).json()["draft"]
    saved = save(client, json.dumps(policy), draft["revision"] if draft else 0).raise_for_status().json()
    return submit(client, saved["revision"]).raise_for_status().json()


def path(result):
    return "/v1/exercise-results/" + result["id"] + "/connection-comparison"


def policy_with_miss(finding):
    policy = canonical()
    rule = policy["spec"]["ingress"][0]
    if finding == "worker":
        rule["from"] = [{"podSelector": {}}]
    elif finding == "client":
        rule["from"][0]["podSelector"]["matchLabels"]["team"] = "audit"
    elif finding == "remote":
        rule["from"][0]["namespaceSelector"] = {}
    elif finding == "port":
        rule["ports"].append({"port": 9090})
    elif finding == "range":
        rule["ports"][0]["endPort"] = 8082
    elif finding == "protocol":
        rule["ports"].append({"protocol": "UDP", "port": 8080})
    else:
        raise ValueError(finding)
    return policy


@pytest.mark.parametrize("finding,source,namespace,protocol,port,expected,submitted", [
    ("worker", "batch-worker", "study", "TCP", 8080, "deny", "allow"),
    ("client", "report-client", "study", "TCP", 8080, "allow", "deny"),
    ("remote", "remote-client", "reports", "TCP", 8080, "deny", "allow"),
    ("port", "report-client", "study", "TCP", 9090, "deny", "allow"),
    ("range", "report-client", "study", "TCP", 8081, "deny", "allow"),
    ("protocol", "report-client", "study", "UDP", 8080, "deny", "allow"),
])
def test_exact_candidate_from_submitted_policy(client, finding, source, namespace, protocol, port, expected, submitted):
    result = check(client, policy_with_miss(finding))
    assert client.get(path(result)).status_code == 404
    answer = client.post(path(result)).raise_for_status().json()
    assert answer["status"] == "demonstrated"
    assert (answer["result_id"], answer["draft_revision"], answer["snapshot_id"], answer["snapshot_revision"]) == (
        result["id"], client.get(URL).json()["draft"]["revision"], "study-api-ingress", 1)
    witness = answer["connection"]
    assert (witness["source"]["name"], witness["source"]["namespace"]) == (source, namespace)
    assert witness["source"]["namespace_labels"]["kubernetes.io/metadata.name"] == namespace
    assert witness["source"]["labels"]["role"] == ("worker" if finding == "worker" else "client")
    assert (witness["destination"]["name"], witness["destination"]["namespace"]) == ("api-primary", "study")
    assert witness["destination"]["labels"]["app"] == "api"
    assert (witness["protocol"], witness["port"], witness["expected"], witness["submitted"]) == (protocol, port, expected, submitted)
    assert source in answer["explanation"]
    assert "8817d358864b70a9710c5ad34f78df6a239be33d" in answer["citation"]["url"]
    assert client.get(path(result)).json() == answer
    assert client.get("/v1/exercise-results/" + result["id"]).json() == result


@pytest.mark.parametrize("variation", ["unseen-label", "split-rules", "wrong-namespace"])
def test_snapshot_cannot_demonstrate_finding(app, client, variation):
    policy = canonical()
    rule = policy["spec"]["ingress"][0]
    if variation == "unseen-label":
        rule["from"].append({"podSelector": {"matchLabels": {"role": "not-in-snapshot"}}})
    elif variation == "split-rules":
        policy["spec"]["ingress"].append({"from": [{"podSelector": {"matchLabels": {"role": "worker"}}}],
                                         "ports": [{"port": 9090}]})
    else:
        policy = policy_with_miss("worker")
        policy["metadata"]["namespace"] = "elsewhere"
    miss = check(client, policy)
    answer = client.post(path(miss)).raise_for_status().json()
    assert answer["status"] == "insufficient_evidence" and answer["connection"] is None
    with Session(app.state.engine) as db:
        assert db.get(PolicyConnectionComparison, miss["id"]).repair_miss_id is None
    passed = check(client, canonical())
    assert outcome(app, passed) == "unassisted_repair"


@pytest.mark.parametrize("form", ["equivalent", "wrong-destination", "wrong-direction"])
def test_ineligible_results_do_not_generate_assistance(app, client, form):
    policy = canonical() if form == "equivalent" else policy_with_miss("worker")
    if form == "equivalent":
        policy["spec"]["ingress"] = [
            {"from": [{"podSelector": {"matchLabels": {"role": "client"}, "matchExpressions": [
                {"key": "team", "operator": operator}]}}], "ports": [{"port": 8080, "endPort": 8080}]}
            for operator in ("Exists", "DoesNotExist")]
    elif form == "wrong-destination":
        policy["spec"]["podSelector"] = {}
    else:
        policy["spec"]["policyTypes"].append("Egress")
    result = check(client, policy)
    assert (result["score"] == result["total"]) == (form == "equivalent")
    assert client.post(path(result)).status_code == 409
    assert client.get(path(result)).status_code == 404
    with Session(app.state.engine) as db:
        assert db.get(PolicyConnectionComparison, result["id"]) is None


def outcome(app, result):
    with Session(app.state.engine) as db:
        saved = db.get(ExerciseResult, result["id"])
        return coach.network_pass(db, saved.owner_id, saved)["outcome"]


def test_duplicate_clicks_and_repair_boundaries(app, client):
    old = check(client, policy_with_miss("worker"))
    first_repair = check(client, canonical())
    assert outcome(app, first_repair) == "unassisted_repair"
    newer = check(client, policy_with_miss("port"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda _: client.post(path(old)).raise_for_status().json(), range(2)))
    assert answers[0] == answers[1]
    with Session(app.state.engine) as db:
        assert db.scalar(select(func.count()).select_from(PolicyConnectionComparison)) == 1
        assert db.get(PolicyConnectionComparison, old["id"]).repair_miss_id == newer["id"]
    assert outcome(app, first_repair) == "unassisted_repair"
    helped = check(client, canonical())
    assert outcome(app, helped) == "assisted_repair"
    assert client.post(path(newer)).status_code == 200
    assert outcome(app, first_repair) == "unassisted_repair"
    with Session(app.state.engine) as db:
        assert db.get(PolicyConnectionComparison, newer["id"]).repair_miss_id is None


def test_version_11_result_and_newer_draft_survive_upgrade_and_restart(app, client, monkeypatch, tmp_path):
    miss = check(client, policy_with_miss("client"))
    working = save(client, "# unfinished edits", client.get(URL).json()["draft"]["revision"]).raise_for_status().json()
    with app.state.engine.begin() as db:
        PolicyConnectionComparison.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=11 WHERE id=1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    answer = client.post(path(miss)).raise_for_status().json()
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    with TestClient(restarted) as fresh:
        fresh.cookies.update(client.cookies)
        fresh.headers.update({"Origin": ORIGIN, "X-CSRF-Token": client.headers["X-CSRF-Token"]})
        monkeypatch.setattr(connection_comparisons, "SNAPSHOT", tmp_path / "unavailable.json")
        assert fresh.get(path(miss)).raise_for_status().json() == fresh.post(path(miss)).raise_for_status().json() == answer
        assert fresh.get("/v1/exercise-results/" + miss["id"]).raise_for_status().json() == miss
        assert fresh.get(URL).json()["draft"] == working
    restarted.state.engine.dispose()


def test_private_comparison_and_csrf(app, client):
    miss = check(client, policy_with_miss("port"))
    assert client.post(path(miss), headers={"X-CSRF-Token": "invalid"}).status_code == 403
    assert client.get(path(miss)).status_code == 404
    assert client.post(path(miss)).status_code == 200
    with write_session(app.state.engine) as db:
        db.add(User(id="other", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-policy-cookie"), csrf_token="other-csrf",
                           user_id="other", expires_at=main.now()+300))
    with TestClient(app) as foreign:
        assert foreign.get(path(miss)).status_code == 401
        foreign.cookies.set(main.COOKIE, "other-policy-cookie")
        foreign.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "other-csrf"})
        assert foreign.get(path(miss)).status_code == foreign.post(path(miss)).status_code == 404
