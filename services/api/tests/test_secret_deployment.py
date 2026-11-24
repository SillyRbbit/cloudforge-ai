"""Versioned, local grading of a Deployment consuming a synthetic Secret."""

import base64
import hashlib
import json

import pytest
import yaml

from cloudforge.catalog import CURRICULUM, get_pack
from cloudforge.exercise_registry import DIRECTORY, load_exercises
from cloudforge.secret_deployment import check_followup, check_manifest, check_transfer


ID = "cka-secret-deployment"
URL = f"/v1/exercises/{ID}"
REQUIREMENTS = load_exercises(get_pack(), CURRICULUM)[ID]["requirements"]
VALUE = "cloudforge-demo-only"
ENCODED = base64.b64encode(VALUE.encode()).decode()


@pytest.fixture
def pair():
    secret = {"apiVersion": "v1", "kind": "Secret",
              "metadata": {"name": "app-credentials", "namespace": "study"}, "stringData": {"api-token": VALUE}}
    reference = {"name": "app-credentials", "key": "api-token"}
    target = {"name": "api", "image": "example/api:1", "env": [
        {"name": "APP_TOKEN", "valueFrom": {"secretKeyRef": reference}}
    ]}
    deployment = {
        "apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "api", "namespace": "study"},
        "spec": {"selector": {"matchLabels": {"app": "api"}},
                 "template": {"metadata": {"labels": {"app": "api"}}, "spec": {"containers": [target]}}},
    }
    return secret, deployment


def grade(pair):
    feedback, diagnostic = check_manifest(yaml.safe_dump_all(pair), REQUIREMENTS)
    assert diagnostic is None
    return {row["id"]: row for row in feedback}


def target_container(pair):
    return pair[1]["spec"]["template"]["spec"]["containers"][0]


def assert_feedback(pair, requirement, phrase):
    row = grade(pair)[requirement]
    assert row["passed"] is False and phrase in row["message"]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("secret_type", [None, "", "Opaque"])
@pytest.mark.parametrize("fields", [
    {"stringData": {"api-token": VALUE}},
    {"data": {"api-token": ENCODED}},
    {"data": {"api-token": ENCODED[:8] + "\r\n" + ENCODED[8:]}},
    {"data": {"api-token": "d3Jvbmc="}, "stringData": {"api-token": VALUE}},
])
def test_equivalent_valid_bindings(pair, reverse, secret_type, fields):
    secret, deployment = pair
    del secret["stringData"]
    secret.update(fields)
    if secret_type is not None:
        secret["type"] = secret_type
    target_container(pair)["env"][0]["valueFrom"]["secretKeyRef"]["optional"] = True
    rows = grade((deployment, secret) if reverse else pair)
    assert len(rows) == 6 and all(row["passed"] for row in rows.values())


@pytest.mark.parametrize(("fields", "phrase"), [
    ({"data": {"api-token": ENCODED}, "stringData": {"api-token": "incorrect"}}, "takes precedence"),
    ({"data": {"api-token": "/w=="}}, "exact supplied"),
    ({"data": {"api-token": base64.b64encode((VALUE + "\n").encode()).decode()}}, "extra whitespace"),
    ({"data": {"api-token": VALUE}}, "valid standard base64"),
    ({"data": {"api-token": ENCODED + "="}}, "valid standard base64"),
    ({"data": {"api-token": "?"}, "stringData": {"api-token": VALUE}}, "valid standard base64"),
    ({"data": {"api-token": 123}}, "valid standard base64"),
    ({"stringData": {"api-token": 123}}, "text values"),
    ({"stringData": {"wrong-key": VALUE}}, "case-sensitive api-token"),
    ({}, "case-sensitive api-token"),
])
def test_effective_key_feedback(pair, fields, phrase):
    secret, _ = pair
    del secret["stringData"]
    secret.update(fields)
    assert_feedback(pair, "key", phrase)


@pytest.mark.parametrize(("document", "field", "value", "requirement", "phrase"), [
    (0, "namespace", "other", "namespace", "Secret"),
    (1, "namespace", "other", "namespace", "Deployment"),
    (1, "namespace", "other", "reference", "crosses namespaces"),
    (0, "name", "other", "secret", "app-credentials"),
    (0, "name", "other", "reference", "secretKeyRef.name"),
])
def test_resource_metadata_mismatches(pair, document, field, value, requirement, phrase):
    pair[document]["metadata"][field] = value
    assert_feedback(pair, requirement, phrase)


def test_opaque_type_required(pair):
    pair[0]["type"] = "kubernetes.io/tls"
    assert_feedback(pair, "secret", "Opaque")


@pytest.mark.parametrize(("field", "value", "phrase"), [
    ("name", "alternate", "secretKeyRef.name"),
    ("key", "alternate", "secretKeyRef.key"),
    ("optional", "yes", "boolean"),
])
def test_reference_field_mismatches(pair, field, value, phrase):
    target_container(pair)["env"][0]["valueFrom"]["secretKeyRef"][field] = value
    assert_feedback(pair, "reference", phrase)


@pytest.mark.parametrize("keep_reference", [False, True])
def test_hardcoded_value_is_diagnosed_without_repeating_it(pair, keep_reference):
    entry = target_container(pair)["env"][0]
    entry["value"] = "unexpected-submission"
    if not keep_reference:
        del entry["valueFrom"]
    rows = grade(pair)
    assert "unexpected-submission" not in str(rows)
    assert not rows["reference"]["passed"] and "hard-coded value" in rows["reference"]["message"]


def test_wrong_source_suggests_secret_reference(pair):
    source = target_container(pair)["env"][0]["valueFrom"]
    source["configMapKeyRef"] = source.pop("secretKeyRef")
    assert_feedback(pair, "reference", "Replace configMapKeyRef with secretKeyRef")


@pytest.mark.parametrize("sidecar", [True, False])
def test_reference_belongs_on_target_container(pair, sidecar):
    target = target_container(pair)
    if sidecar:
        containers = pair[1]["spec"]["template"]["spec"]["containers"]
        containers.append({"name": "sidecar", "image": "example/other:1", "env": target.pop("env")})
        assert_feedback(pair, "environment", "in the api container")
    else:
        target["name"] = "sidecar"
        assert_feedback(pair, "environment", "regular container named api")


@pytest.mark.parametrize(("text", "phrase"), [
    ("kind: Secret\n---\nkind: Secret", "one Secret and one Deployment"),
    ("kind: Deployment", "exactly two"),
    ("api: [", "YAML could not be read"),
    ("a: &example 2\nb: *example\n---\n{}", "without anchors"),
])
def test_malformed_input_is_diagnosed(text, phrase):
    rows, diagnostic = check_manifest(text, REQUIREMENTS)
    assert phrase in diagnostic and len(rows) == 6 and not any(row["passed"] for row in rows)


def test_secret_notice_required_before_publication(tmp_path):
    name = ID + "-v1.json"
    task = json.loads((DIRECTORY / name).read_bytes())
    del task["input_notice"]
    raw = json.dumps(task).encode()
    (tmp_path / name).write_bytes(raw)
    index = {"revisions": [{"file": name, "sha256": hashlib.sha256(raw).hexdigest()}]}
    (tmp_path / "index.json").write_text(json.dumps(index))
    with pytest.raises(ValueError, match="account-storage notice"):
        load_exercises(get_pack(), CURRICULUM, tmp_path)


def test_discovery_draft_and_frozen_submission(client, pair):
    workspace = client.get(URL).raise_for_status().json()
    exercise = workspace["exercise"]
    notice = exercise["input_notice"]
    assert VALUE in notice and "drafts and submitted YAML are saved to your account" in notice
    for older in ("cka-configmap-deployment", "cka-network-policy-ingress"):
        previous = client.get(f"/v1/exercises/{older}").raise_for_status().json()
        assert "input_notice" not in previous["exercise"]
    links = client.get("/v1/lessons/cka-deployments").raise_for_status().json()["exercises"]
    assert {item["id"] for item in links} == {"cka-configmap-deployment", ID}
    domains = client.get("/v1/objectives").raise_for_status().json()["domains"]
    objective = next(row for domain in domains for row in domain["objectives"] if row["id"] == "workloads-02")
    assert (objective["lesson_count"], objective["question_count"], objective["exercise_count"]) == (1, 5, 2)
    assert objective["exercises"] == links
    manifest = yaml.safe_dump_all(pair)
    draft = client.put(URL + "/draft", json={"manifest": manifest, "revision": 0, "exercise_revision": 1})
    draft = draft.raise_for_status().json()
    assert client.get(URL).raise_for_status().json()["draft"] == draft
    result = client.post(URL + "/check", json={"draft_revision": draft["revision"], "exercise_revision": 1})
    result = result.raise_for_status().json()
    assert result["manifest"] == manifest and result["instructions"] == notice + "\n\n" + exercise["instructions"]
    assert result["score"] == result["total"] == 6 and result["label"] == "manifest checked"
    assert result["exercise_revision"] == result["grader_revision"] == 1
    assert client.get("/v1/exercise-results/" + result["id"]).raise_for_status().json() == result


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("encoded", [False, True])
def test_worker_transfer_is_distinct_and_checks_its_own_binding(client, pair, reverse, encoded):
    url = URL + "-transfer"
    exercise = client.get(url).raise_for_status().json()["exercise"]
    assert VALUE in exercise["input_notice"]
    manifest = yaml.safe_dump_all(pair)
    original = client.put(url + "/draft", json={"manifest": manifest, "revision": 0, "exercise_revision": 1}).raise_for_status().json()
    first = client.post(url + "/check", json={"draft_revision": original["revision"], "exercise_revision": 1}).raise_for_status().json()
    assert first["score"] < first["total"]
    for row in first["feedback"]:
        assert row["passed"] == (row["id"] == "namespace")

    secret, deployment = pair
    secret["metadata"]["name"] = "worker-credentials"
    del secret["stringData"]
    secret["data" if encoded else "stringData"] = {"queue-token": ENCODED if encoded else VALUE}
    deployment["metadata"]["name"] = "worker"
    container = target_container(pair)
    container["name"] = "worker"
    container["env"] = [{"name": "QUEUE_TOKEN", "valueFrom": {"secretKeyRef": {"name": "worker-credentials", "key": "queue-token"}}}]
    manifest = yaml.safe_dump_all(reversed(pair) if reverse else pair)
    current = client.put(url + "/draft", json={"manifest": manifest, "revision": original["revision"], "exercise_revision": 1}).raise_for_status().json()
    checked = client.post(url + "/check", json={"draft_revision": current["revision"], "exercise_revision": 1}).raise_for_status().json()
    assert checked["score"] == checked["total"] == 6
    assert checked["label"] == "manifest checked" and checked["manifest"] == manifest
    assert client.get(URL).raise_for_status().json()["draft"] is None


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("encoded", [False, True])
def test_delayed_reporting_binding_is_distinct_from_both_earlier_tasks(pair, reverse, encoded):
    secret, deployment = pair
    secret["metadata"]["name"] = "report-access"
    del secret["stringData"]
    secret["data" if encoded else "stringData"] = {"export-token": ENCODED if encoded else VALUE}
    deployment["metadata"]["name"] = "reporter"
    container = target_container(pair)
    container["name"] = "reporter"
    ref = {"name": "report-access", "key": "export-token"}
    container["env"] = [{"name": "EXPORT_TOKEN", "valueFrom": {"secretKeyRef": ref}}]

    def findings(check):
        manifest = yaml.safe_dump_all(reversed(pair) if reverse else pair)
        rows, diagnostic = check(manifest, REQUIREMENTS)
        assert diagnostic is None
        return {row["id"]: row for row in rows}

    assert all(row["passed"] for row in findings(check_followup).values())
    for older in (check_manifest, check_transfer):
        assert not findings(older)["reference"]["passed"]
    ref["key"] = "queue-token"
    mismatch = findings(check_followup)
    assert [key for key, row in mismatch.items() if not row["passed"]] == ["reference"]
    assert "export-token" in mismatch["reference"]["message"]
