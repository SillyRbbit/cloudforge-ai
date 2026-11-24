"""Two-resource grading and its independent exercise/lesson relationships."""

from copy import deepcopy
import hashlib
import json

import pytest
import yaml

from cloudforge.catalog import CURRICULUM, get_pack
from cloudforge.configmap_deployment import check_manifest
from cloudforge.exercise_registry import DIRECTORY, load_exercises


ID = "cka-configmap-deployment"
URL = f"/v1/exercises/{ID}"
REQUIREMENTS = load_exercises(get_pack(), CURRICULUM)[ID]["requirements"]


def resources():
    config = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "app-settings", "namespace": "study"},
              "data": {"LOG_LEVEL": "info"}}
    container = {"name": "api", "image": "example/api:1", "env": [
        {"name": "APP_LOG_LEVEL", "valueFrom": {"configMapKeyRef": {"name": "app-settings", "key": "LOG_LEVEL"}}}
    ]}
    deployment = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "api", "namespace": "study"},
                  "spec": {"selector": {"matchLabels": {"app": "api"}},
                           "template": {"metadata": {"labels": {"app": "api"}}, "spec": {"containers": [container]}}}}
    return config, deployment


def grade(*docs):
    rows, diagnosis = check_manifest(yaml.safe_dump_all(docs), REQUIREMENTS)
    return {row["id"]: row for row in rows}, diagnosis


def test_both_orders_and_selector_equivalence():
    config, deploy = resources()
    deploy["spec"].update(selector={"matchExpressions": [{"key": "app", "operator": "In", "values": ["api", "web"]}]}, replicas=2)
    config.update(binaryData={"sibling": "YWJj"})
    config["data"]["extra"] = "also allowed"
    target = deploy["spec"]["template"]["spec"]["containers"][0]
    target["env"][0]["valueFrom"]["configMapKeyRef"]["optional"] = True
    target["env"].insert(0, {"name": "OTHER", "value": "ok"})
    deploy["spec"]["template"]["spec"]["containers"].insert(0, {"name": "sidecar", "image": "other"})
    forward, diagnostic = grade(config, deploy)
    assert not diagnostic and all(r["passed"] for r in forward.values())
    assert grade(deploy, config) == (forward, diagnostic)


@pytest.mark.parametrize("with_reference", [True, False])
def test_empty_literal_requires_a_configmap_reference(with_reference):
    config, deploy = resources()
    env = deploy["spec"]["template"]["spec"]["containers"][0]["env"][0]
    env["value"] = ""
    if not with_reference:
        del env["valueFrom"]
    rows, diagnostic = grade(config, deploy)
    assert diagnostic is None
    assert rows["reference"]["passed"] is with_reference
    if not with_reference:
        assert "hard-coded value" in rows["reference"]["message"]


@pytest.mark.parametrize(("variation", "expected_failure", "message"), [
    ("api_version", "resources", "apps/v1"), ("deploy_name", "resources", "name the Deployment"),
    ("mismatched_selector", "resources", "selector"), ("empty_selector", "resources", "nonempty selector"),
    ("cm_ns", "namespace", "ConfigMap"), ("deploy_ns", "reference", "namespaces"),
    ("cm_name", "configmap", "app-settings"), ("same_wrong_name", "reference", "configMapKeyRef.name"),
    ("same_wrong_key", "reference", "configMapKeyRef.key"), ("missing_key", "key", "LOG_LEVEL"),
    ("wrong_value", "key", "info"), ("numeric_value", "key", "text"),
    ("ref_name", "reference", "configMapKeyRef.name"), ("ref_key", "reference", "configMapKeyRef.key"),
    ("literal", "reference", "hard-coded"), ("both_literal_ref", "reference", "hard-coded"),
    ("wrong_env", "environment", "APP_LOG_LEVEL"), ("sidecar_only", "environment", "api container"),
    ("wrong_container", "environment", "container named api"), ("no_image", "environment", "image"),
    ("duplicate_env", "environment", "exactly once"), ("secret", "reference", "only value source"),
    ("invalid_optional", "reference", "boolean"), ("env_from", "environment", "env list"),
])
def test_reports_specific_mismatch(variation, expected_failure, message):
    config, deploy = resources()
    spec = deploy["spec"]
    containers = spec["template"]["spec"]["containers"]
    target = containers[0]
    entry = target["env"][0]
    ref = entry["valueFrom"]["configMapKeyRef"]
    if variation == "api_version":
        deploy["apiVersion"] = "v1"
    elif variation == "deploy_name":
        deploy["metadata"]["name"] = "frontend"
    elif variation == "mismatched_selector":
        spec["template"]["metadata"]["labels"]["app"] = "other"
    elif variation == "empty_selector":
        spec["selector"] = {}
    elif variation == "cm_ns":
        config["metadata"].pop("namespace")
    elif variation == "deploy_ns":
        deploy["metadata"]["namespace"] = "other"
    elif variation in ("cm_name", "same_wrong_name"):
        config["metadata"]["name"] = "alternate"
        if variation == "same_wrong_name":
            ref["name"] = "alternate"
    elif variation in ("same_wrong_key", "missing_key"):
        config["data"] = {"level": "info"}
        if variation == "same_wrong_key":
            ref["key"] = "level"
    elif variation in ("wrong_value", "numeric_value"):
        config["data"]["LOG_LEVEL"] = "debug" if variation == "wrong_value" else 3
    elif variation in ("ref_name", "ref_key"):
        ref["name" if variation == "ref_name" else "key"] = "alternate"
    elif variation in ("literal", "both_literal_ref"):
        entry["value"] = "info"
        if variation == "literal":
            entry.pop("valueFrom")
    elif variation == "wrong_env":
        entry["name"] = "LOG_LEVEL"
    elif variation == "sidecar_only":
        containers.append({**deepcopy(target), "name": "sidecar"})
        target.pop("env")
    elif variation == "wrong_container":
        target["name"] = "worker"
    elif variation == "no_image":
        target.pop("image")
    elif variation == "duplicate_env":
        target["env"].append(deepcopy(entry))
    elif variation == "secret":
        entry["valueFrom"] = {"secretKeyRef": ref}
    elif variation == "invalid_optional":
        ref["optional"] = "yes"
    elif variation == "env_from":
        target.pop("env")
        target["envFrom"] = [{"configMapRef": {"name": "app-settings"}}]
    rows, diagnostic = grade(config, deploy)
    assert diagnostic is None
    finding = rows[expected_failure]
    assert finding["passed"] is False and message in finding["message"]


@pytest.mark.parametrize("text", ["", "spec: [", "kind: ConfigMap", "---\n{}\n---\n{}",
    "kind: ConfigMap\nkind: Deployment\n---\n{}", "kind: Deployment\n---\nkind: Deployment",
    "a: &label {}\nb: *label\n---\n{}", "kind: ConfigMap\n---\nkind: Deployment\n---\nkind: Secret",
    "[" * 40 + "]" * 40, "#" * 16385,
])
def test_bad_stream_is_bounded_and_has_six_findings(text):
    rows, diagnostic = check_manifest(text, REQUIREMENTS)
    assert diagnostic and len(rows) == 6 and not any(r["passed"] for r in rows)


def test_conflicting_configmap_sources():
    config, deploy = resources()
    config["binaryData"] = {"LOG_LEVEL": "aW5mbw=="}
    rows, diagnostic = grade(config, deploy)
    assert "binaryData" in diagnostic and not any(r["passed"] for r in rows.values())


def test_configuration_coverage_and_saved_results(client):
    workspace = client.get(URL).raise_for_status().json()
    link = {"id": ID, "title": workspace["exercise"]["title"]}
    assert workspace["draft"] is None and workspace["results"] == []
    lesson_links = client.get("/v1/lessons/cka-deployments").json()["exercises"]
    assert link in lesson_links
    rows = [row for domain in client.get("/v1/objectives").json()["domains"] for row in domain["objectives"]]
    objective = next(row for row in rows if row["id"] == "workloads-02")
    assert (objective["lesson_count"], objective["question_count"]) == (1, 5)
    assert objective["exercises"] == lesson_links and objective["exercise_count"] == 2
    assert sum(row["exercise_count"] for row in rows) == 3
    text = yaml.safe_dump_all(reversed(resources()))
    draft = client.put(URL + "/draft", json={"manifest": text, "revision": 0, "exercise_revision": 1}).raise_for_status().json()
    result = client.post(URL + "/check", json={"draft_revision": draft["revision"], "exercise_revision": 1}).raise_for_status().json()
    assert result["score"] == result["total"] == 6 and result["label"] == "manifest checked"
    assert client.get("/v1/exercise-results/" + result["id"]).json() == result
    other = client.get("/v1/exercises/cka-network-policy-ingress").json()
    assert other["draft"] is None and other["results"] == []


@pytest.mark.parametrize(("field", "unknown"), [("lesson_id", "missing-lesson"), ("objective_id", "missing-objective"),
                                                ("source_url", "https://example.org/")])
def test_independent_references_still_reject_unknown_content(tmp_path, field, unknown):
    name = ID + "-v1.json"
    task = json.loads((DIRECTORY / name).read_bytes())
    task[field] = unknown
    raw = json.dumps(task).encode()
    (tmp_path / name).write_bytes(raw)
    (tmp_path / "index.json").write_text(json.dumps({"revisions": [{"file": name, "sha256": hashlib.sha256(raw).hexdigest()}]}))
    with pytest.raises(ValueError):
        load_exercises(get_pack(), CURRICULUM, tmp_path)
