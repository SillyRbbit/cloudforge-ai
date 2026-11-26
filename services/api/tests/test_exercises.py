"""Semantic checks, persistence, release validation, authorization and optimistic concurrency."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
import shutil

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

import cloudforge.main as main
from cloudforge.catalog import CURRICULUM, get_pack
from cloudforge.database import initialize, write_session
from cloudforge.exercise_registry import DIRECTORY, load_exercises
from cloudforge.models import AuthSession, CoachSession, ExerciseDraft, ExerciseResult, User
from cloudforge.network_policy import check_manifest
from conftest import ORIGIN, anonymous_client


ID = "cka-network-policy-ingress"
URL = f"/v1/exercises/{ID}"
REQUIREMENTS = load_exercises(get_pack(), CURRICULUM)[ID]["requirements"]
ROLE = {"matchLabels": {"role": "client"}}


def canonical():
    return {
        "apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
        "metadata": {"name": "allow-client", "namespace": "study"},
        "spec": {"podSelector": {"matchLabels": {"app": "api"}}, "policyTypes": ["Ingress"],
                 "ingress": [{"from": [{"podSelector": deepcopy(ROLE)}], "ports": [{"port": 8080, "protocol": "TCP"}]}]},
    }


def graded(manifest):
    feedback, diagnostic = check_manifest(manifest, REQUIREMENTS)
    return {row["id"]: row["passed"] for row in feedback}, diagnostic


def test_equal_manifests_use_selectors_defaults_and_peer_union():
    original = canonical()
    equivalent = canonical()
    spec = equivalent["spec"]
    del spec["policyTypes"]
    spec["podSelector"] = {"matchExpressions": [
        {"key": "app", "operator": "In", "values": ["api", "jobs"]},
        {"key": "app", "operator": "NotIn", "values": ["jobs"]},
        {"key": "app", "operator": "Exists"},
    ]}
    spec["ingress"] = []
    for operator in ["In", "NotIn"]:
        spec["ingress"].append({
            "from": [{
                "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "study"}},
                "podSelector": {**ROLE, "matchExpressions": [{"key": "team", "operator": operator, "values": ["blue"]}]},
            }], "ports": [{"port": 8080, "endPort": 8080}],
        })
    for policy in (original, equivalent):
        checks, diagnostic = graded(json.dumps(policy))
        assert diagnostic is None and all(checks.values())
    spec["ingress"].pop()
    checks, diagnostic = graded(json.dumps(equivalent))
    assert diagnostic is None and not checks["sources"]


@pytest.mark.parametrize(("variation", "failed"), [
    ("wrong_type", "resource"), ("missing_namespace", "resource"), ("empty_target", "target"),
    ("extra_target_label", "target"), ("isolated_egress", "direction"), ("defaulted_egress", "direction"),
    ("no_rules", "sources"), ("missing_from", "sources"), ("empty_from", "sources"),
    ("namespace_or_pod", "sources"), ("all_namespaces", "sources"), ("extra_peer", "sources"),
    ("empty_rule", "ports"), ("extra_port", "ports"), ("udp", "ports"), ("range", "ports"),
    ("empty_ports", "ports"), ("missing_ports", "ports"),
])
def test_semantic_feedback_for_wrong_or_overbroad_policy(variation, failed):
    policy = canonical()
    spec = policy["spec"]
    rule = spec["ingress"][0]
    changes = {
        "wrong_type": lambda: policy.update(kind="ConfigMap"),
        "missing_namespace": lambda: policy["metadata"].pop("namespace"),
        "empty_target": lambda: spec.update(podSelector={}),
        "extra_target_label": lambda: spec["podSelector"]["matchLabels"].update(team="blue"),
        "isolated_egress": lambda: spec.update(policyTypes=["Ingress", "Egress"]),
        "defaulted_egress": lambda: (spec.pop("policyTypes"), spec.update(egress=[{}])),
        "no_rules": lambda: spec.update(ingress=[]),
        "missing_from": lambda: rule.pop("from"),
        "empty_from": lambda: rule.update({"from": []}),
        "namespace_or_pod": lambda: rule["from"].append({"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "study"}}}),
        "all_namespaces": lambda: rule["from"][0].update(namespaceSelector={}),
        "extra_peer": lambda: rule["from"].append({"podSelector": {"matchLabels": {"role": "other"}}}),
        "empty_rule": lambda: spec["ingress"].append({}),
        "extra_port": lambda: rule["ports"].append({"port": 9090}),
        "udp": lambda: rule["ports"][0].update(protocol="UDP"),
        "range": lambda: rule["ports"][0].update(endPort=8090),
        "empty_ports": lambda: rule.update(ports=[]),
        "missing_ports": lambda: rule.pop("ports"),
    }
    changes[variation]()
    checks, diagnostic = graded(json.dumps(policy))
    assert diagnostic is None and checks[failed] is False


@pytest.mark.parametrize("manifest", ["", "spec: [", "kind: a\nkind: b", "kind: !unknown value",
    "a: &alias [b]\nc: *alias", "---\n{}\n---\n{}", "[" * 40 + "]" * 40, "a: " + "1" * 16384,
    "spec: {ingress: [{from: [42]}]}", "spec: {policyTypes: [{unexpected: type}]}"])
def test_unreadable_or_unsupported_document_gets_diagnostic_no_credit(manifest):
    checks, diagnostic = graded(manifest)
    assert diagnostic and not any(checks.values()) and len(checks) == 5


def test_union_complexity_bound_is_reported():
    policy = canonical()
    peer = policy["spec"]["ingress"][0]["from"][0]
    peer["podSelector"]["matchExpressions"] = [{"key": f"key-{i}", "operator": "Exists"} for i in range(16)]
    checks, diagnostic = graded(json.dumps(policy))
    assert "too complex" in diagnostic and not any(checks.values())


def save(client, manifest, revision=0, exercise_revision=1):
    return client.put(URL + "/draft", json={"manifest": manifest, "revision": revision, "exercise_revision": exercise_revision})


def submit(client, revision, exercise_revision=1):
    return client.post(URL + "/check", json={"draft_revision": revision, "exercise_revision": exercise_revision})


def test_discovery_private_draft_results_and_retries(app, client):
    workspace = client.get(URL).json()
    exercise = workspace["exercise"]
    link = {"id": ID, "title": exercise["title"]}
    assert workspace["draft"] is None and workspace["results"] == []
    assert client.get("/v1/lessons/cka-network-policy").json()["exercises"] == [link]
    assert [row["id"] for row in client.get("/v1/lesson").json()["exercises"]] == ["cka-service-selector-repair"]
    rows = [row for domain in client.get("/v1/objectives").json()["domains"] for row in domain["objectives"]]
    assert sum(row["exercise_count"] for row in rows) == 4
    network = next(row for row in rows if row["id"] == "networking-02")
    assert (network["exercises"], network["lesson_count"], network["question_count"]) == ([link], 1, 5)

    assert save(client, "x" * 16385).status_code == 422
    assert save(client, "a\x00b").status_code == 422
    assert submit(client, 1).status_code == 409
    manifest = json.dumps(canonical())
    draft = save(client, manifest).json()
    assert draft["revision"] == 1 and draft["manifest"] == manifest
    assert save(client, manifest, 1).json() == draft
    assert save(client, "stale edit").status_code == 409
    assert save(client, "stale task", 1, 2).status_code == 409
    assert client.get(URL).json()["draft"] == draft
    assert submit(client, 1, 2).status_code == 409
    result = submit(client, 1).json()
    assert result["label"] == "manifest checked" and result["score"] == result["total"] == 5
    assert result["manifest"] == manifest and result["instructions"] == exercise["instructions"]
    assert result["exercise_revision"] == result["grader_revision"] == 1
    assert all(row["passed"] for row in result["feedback"])
    history = client.get(URL).json()["results"]
    assert len(history) == 1 and history[0]["id"] == result["id"]
    assert "manifest" not in history[0] and "feedback" not in history[0]

    assert save(client, "bad: [", 1).json()["revision"] == 2
    invalid = submit(client, 2).json()
    assert invalid["score"] == 0 and invalid["diagnostic"] and len(invalid["feedback"]) == 5
    assert submit(client, 1).json() == result
    assert client.get("/v1/exercise-results/" + result["id"]).json() == result
    assert len(client.get(URL).json()["results"]) == 2
    assert client.get("/v1/progress").json()["attempt_count"] == 0
    assert client.get("/v1/lessons/cka-network-policy").json()["completed"] is False

    with TestClient(app) as guest:
        assert guest.get(URL).status_code == 401
        assert guest.get("/v1/exercise-results/" + result["id"]).status_code == 401
    with write_session(app.state.engine) as db:
        db.add(User(id="other", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other-cookie"), csrf_token="other-csrf",
                           user_id="other", expires_at=main.now() + 300))
    with TestClient(app) as other:
        other.cookies.set(main.COOKIE, "other-cookie")
        other.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "other-csrf"})
        assert other.get(URL).json()["draft"] is None and other.get(URL).json()["results"] == []
        assert other.get("/v1/exercise-results/" + result["id"]).status_code == 404
        assert submit(other, 2).status_code == 409
    client.headers["X-CSRF-Token"] = "invalid"
    assert save(client, "unauthorized", 2).status_code == 403 and submit(client, 2).status_code == 403


def test_races_create_one_draft_and_one_result(app, client):
    def parallel(action):
        def worker(index):
            with TestClient(app) as other:
                other.cookies.update(client.cookies)
                other.headers.update(client.headers)
                return action(other, index)
        with ThreadPoolExecutor(max_workers=2) as executor:
            return list(executor.map(worker, range(2)))
    saved = parallel(lambda other, index: save(other, f"# writer {index}"))
    assert sorted(response.status_code for response in saved) == [200, 409]
    results = parallel(lambda other, index: submit(other, 1))
    assert results[0].status_code == results[1].status_code == 200
    assert results[0].json() == results[1].json()
    assert len(client.get(URL).json()["results"]) == 1


def test_revision_registry_and_old_draft_conflict_after_update(app, client, tmp_path, monkeypatch):
    directory = tmp_path / "exercises"
    shutil.copytree(DIRECTORY, directory)
    file = directory / (ID + "-v2.json")
    candidate = json.loads((directory / (ID + "-v1.json")).read_text())
    candidate.update(revision=2, instructions="Updated instructions for a separate release.")
    file.write_text(json.dumps(candidate))
    index = json.loads((directory / "index.json").read_text())
    index["revisions"].append({"file":file.name, "sha256":hashlib.sha256(file.read_bytes()).hexdigest()})
    (directory / "index.json").write_text(json.dumps(index))
    assert load_exercises(get_pack(1), CURRICULUM, directory) == {}
    manifest = json.dumps(canonical())
    draft = save(client, manifest).json()
    result = submit(client, 1).json()
    monkeypatch.setattr(main, "load_exercises", lambda pack, curriculum: load_exercises(pack, curriculum, directory))
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            workspace = viewer.get(URL).json()
            assert workspace["exercise"]["revision"] == 2 and workspace["draft"] == draft
            assert viewer.get("/v1/exercise-results/" + result["id"]).json() == result
            assert submit(viewer, 1).json() == result
            assert submit(viewer, 1, 2).status_code == 409
            assert save(viewer, manifest, 1, 1).status_code == 409
            assert save(viewer, manifest, 1, 2).json()["revision"] == 2
            current = submit(viewer, 2, 2).json()
            assert current["exercise_revision"] == 2 and current["instructions"] == candidate["instructions"]
            assert current["feedback"] == result["feedback"]
    finally:
        restarted.state.engine.dispose()
    file.write_text("{}")
    with pytest.raises(ValueError, match="digest"):
        load_exercises(get_pack(), CURRICULUM, directory)


def test_v2_upgrade_retains_session_and_is_repeatable(app, client):
    with app.state.engine.begin() as connection:
        from cloudforge.models import (CoachBlock, FollowupReview, NotePractice, NotePracticeResult, NoteSuggestionDismissal,
                                       PolicyConnectionComparison, PolicyPracticeCheck, PolicyPracticeLink, SelectorNote)
        PolicyPracticeCheck.__table__.drop(connection)
        PolicyPracticeLink.__table__.drop(connection)
        PolicyConnectionComparison.__table__.drop(connection)
        NotePracticeResult.__table__.drop(connection)
        NotePractice.__table__.drop(connection)
        NoteSuggestionDismissal.__table__.drop(connection)
        SelectorNote.__table__.drop(connection)
        CoachBlock.__table__.drop(connection)
        FollowupReview.__table__.drop(connection)
        CoachSession.__table__.drop(connection)
        ExerciseResult.__table__.drop(connection)
        ExerciseDraft.__table__.drop(connection)
        connection.execute(text("UPDATE schema_version SET version = 2 WHERE id = 1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    assert client.get("/v1/auth/session").json()["user"]["email"] == "owner@example.com"
    assert client.get(URL).json()["results"] == []
    assert save(client, "# continue studying").status_code == 200
