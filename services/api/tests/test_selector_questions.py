"""Selector questions use the two artifacts saved with an owner's missed check."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
import yaml
from fastapi.testclient import TestClient

from cloudforge import main, result_explanations, service_case
from cloudforge.catalog import CURRICULUM, get_pack
from cloudforge.database import write_session
from cloudforge.exercise_registry import load_exercises
from cloudforge.models import AuthSession, ExerciseResult, User
from conftest import ORIGIN, anonymous_client
from test_service_case import URL, document, saved_check


def path(result, question="matched"):
    return f"/v1/exercise-results/{result['id']}/selector-questions/{question}"


def ask(client, result, question="matched"):
    return client.post(path(result, question)).raise_for_status().json()


def labels(pod):
    return {entry["key"]: (entry["expected"], entry["actual"], entry["matches"]) for entry in pod["labels"]}


@pytest.mark.parametrize(("selector", "matched", "missed", "worker_included"), [
    ({"tier": "backend"}, set(), {"api-blue", "api-green"}, False),
    ({"tier": "api", "track": "green"}, {"api-green"}, {"api-blue"}, False),
    ({"app": "inventory"}, {"api-blue", "api-green", "worker-blue"}, set(), True),
    ({"track": "blue"}, {"api-blue", "worker-blue"}, {"api-green"}, True),
])
def test_questions_select_relevant_pods_and_show_exact_comparisons(client, selector, matched, missed, worker_included):
    _, result = saved_check(client, document(selector), "selector")
    matching = ask(client, result)
    assert matching["result_id"] == result["id"] and matching["service_namespace"] == "study"
    assert {p["name"] for p in matching["pods"] if p["matched"]} == matched
    actual = {"api-blue": {"app": "inventory", "tier": "api", "track": "blue"},
              "api-green": {"app": "inventory", "tier": "api", "track": "green"},
              "worker-blue": {"app": "inventory", "tier": "worker", "track": "blue"}}
    for row in matching["pods"]:
        assert row["namespace"] == "study" and row["namespace_matches"]
        assert labels(row) == {k: (v, actual[row["name"]][k], actual[row["name"]][k] == v) for k, v in selector.items()}
    omission = ask(client, result, "missed")
    assert {p["name"] for p in omission["pods"]} == (missed or {"api-blue", "api-green"})
    worker = ask(client, result, "worker")
    assert [(p["name"], p["matched"]) for p in worker["pods"]] == [("worker-blue", worker_included)]
    if selector == {"tier": "api", "track": "green"}:
        assert omission["explanation"] == 'api-blue has track="blue", while the selector requires track="green".'
    if selector == {"app": "inventory"}:
        assert worker["explanation"] == 'In namespace study, worker-blue matched the submitted selector app="inventory".'
    citation = result_explanations.load_passages()["selector"].model_dump()
    for question, answer in (("matched", matching), ("missed", omission), ("worker", worker)):
        assert answer["status"] == "explained" and answer["question"] == question
        assert answer["citation"] == citation
    assert len(client.get(URL).json()["case"]["hints"]) == 1


def test_matching_labels_in_another_namespace_and_absent_label_keys(client):
    service = document({"app": "inventory", "extra": ""})
    service["metadata"]["namespace"] = "elsewhere"
    _, result = saved_check(client, service, "selector")
    answer = ask(client, result)
    assert answer["service_namespace"] == "elsewhere"
    for pod in answer["pods"]:
        assert not pod["matched"] and not pod["namespace_matches"]
        assert labels(pod) == {"app": ("inventory", "inventory", True), "extra": ("", None, False)}


def test_historical_question_survives_restart_and_uses_frozen_evidence(client, app, monkeypatch):
    draft, old = saved_check(client, document({"tier": "api", "track": "blue"}), "selector")
    answer = ask(client, old)
    later_draft, later = saved_check(client, document({"tier": "worker"}), "readiness", draft["revision"])
    live = load_exercises(get_pack(), CURRICULUM)
    for pod in live[service_case.ID]["fixture"]["pods"]:
        pod["metadata"]["labels"]["track"] = "new-label"
    monkeypatch.setattr(main, "load_exercises", lambda *_: live)
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert ask(viewer, old) == answer
            assert ask(viewer, later, "worker")["pods"][0]["matched"]
            assert viewer.get(URL).json()["draft"] == later_draft
            assert viewer.get("/v1/exercise-results/" + old["id"]).json() == old
    finally:
        restarted.state.engine.dispose()


def update_result(app, miss, change):
    with write_session(app.state.engine) as db:
        row = db.get(ExerciseResult, miss["id"])
        snapshot = deepcopy(row.snapshot)
        change(snapshot)
        row.snapshot = snapshot


def test_present_empty_and_absent_labels_use_the_recorded_pod_values(client, app):
    _, miss = saved_check(client, document({"zone": "", "tier": "worker"}), "selector")

    def add_empty_label(snapshot):
        pods = next(row for row in snapshot["case"]["evidence"] if row["id"] == "pods")
        pod_list = yaml.safe_load(pods["content"])
        pod_list["items"][0]["metadata"]["labels"]["zone"] = ""
        pods["content"] = yaml.safe_dump(pod_list)

    update_result(app, miss, add_empty_label)
    answer = ask(client, miss)
    assert answer["status"] == "explained"
    comparison = {row["name"]: labels(row)["zone"] for row in answer["pods"]}
    assert comparison == {"api-blue": ("", "", True), "api-green": ("", None, False),
                          "worker-blue": ("", None, False)}


def assert_abstention(client, miss, detail):
    answer = ask(client, miss)
    assert answer["status"] == "insufficient_evidence" and detail in answer["explanation"]
    assert answer["citation"] is None and answer["pods"] == []
    assert client.get(URL).json()["case"]["hints"] == []


@pytest.mark.parametrize(("change", "detail"), [
    (lambda snapshot: snapshot.update(manifest="["), "YAML"),
    (lambda snapshot: snapshot.pop("manifest"), "YAML"),
    (lambda snapshot: snapshot["case"].update(evidence=[]), "one Ready Pods snapshot"),
    (lambda snapshot: snapshot["case"].update(fixture_revision=2), "revision 1"),
])
def test_incomplete_stored_artifacts(client, app, change, detail):
    _, miss = saved_check(client, document({"tier": "worker"}), "selector")
    update_result(app, miss, change)
    assert_abstention(client, miss, detail)


@pytest.mark.parametrize(("change", "detail"), [
    (lambda doc: doc.update(kind="ConfigMap"), "v1 Service"),
    (lambda doc: doc["metadata"].pop("namespace"), "metadata.namespace"),
    (lambda doc: doc["spec"].update(selector={"tier": True}), "spec.selector"),
])
def test_insufficient_submitted_service(client, change, detail):
    service = document({"tier": "worker"})
    change(service)
    _, miss = saved_check(client, service, "selector")
    assert_abstention(client, miss, detail)


@pytest.mark.parametrize(("change", "detail"), [
    (lambda pods: pods.pop(), "worker-blue"),
    (lambda pods: pods.append(deepcopy(pods[0])), "distinct workloads"),
    (lambda pods: pods[0]["metadata"].pop("labels"), "label mapping"),
    (lambda pods: pods[0]["metadata"].pop("namespace"), "namespace"),
])
def test_incomplete_pod_metadata(client, app, change, detail):
    _, miss = saved_check(client, document({"tier": "worker"}), "selector")

    def change_pods(snapshot):
        evidence = next(row for row in snapshot["case"]["evidence"] if row["id"] == "pods")
        pod_list = yaml.safe_load(evidence["content"])
        change(pod_list["items"])
        evidence["content"] = yaml.safe_dump(pod_list)

    update_result(app, miss, change_pods)
    assert_abstention(client, miss, detail)


@pytest.mark.parametrize(("change", "detail"), [
    (lambda evidence, pods: pods.update(content="items: ["), "unreadable"),
    (lambda evidence, pods: evidence.append(dict(pods)), "one Ready Pods snapshot"),
])
def test_unreadable_or_ambiguous_snapshot(client, app, change, detail):
    _, miss = saved_check(client, document({"tier": "worker"}), "selector")

    def change_evidence(snapshot):
        evidence = snapshot["case"]["evidence"]
        change(evidence, next(row for row in evidence if row["id"] == "pods"))

    update_result(app, miss, change_evidence)
    assert_abstention(client, miss, detail)


def test_comparison_must_agree_with_saved_finding_and_cite_reviewed_source(client, app, monkeypatch):
    _, miss = saved_check(client, document({"tier": "worker"}), "selector")
    monkeypatch.setattr(result_explanations, "SOURCE_FILE", result_explanations.SOURCE_FILE.with_suffix(".missing"))
    assert_abstention(client, miss, "passage")
    update_result(app, miss, lambda saved: saved.update(manifest=yaml.safe_dump(document({"tier": "api"}))))
    assert_abstention(client, miss, "disagree")


def test_questions_require_account_owner_csrf_and_an_actual_missed_selector(client, app):
    draft, miss = saved_check(client, document({"tier": "worker"}), "selector")
    with anonymous_client(app) as anonymous:
        assert anonymous.post(path(miss)).status_code == 401
    assert client.post(path(miss), headers={"X-CSRF-Token": "incorrect"}).status_code == 403
    assert client.post(path(miss, "get-solution")).status_code == 422
    with write_session(app.state.engine) as db:
        db.add(User(id="other", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("other"), csrf_token="other-csrf",
                           user_id="other", expires_at=main.now() + 300))
    with TestClient(app) as other:
        other.cookies.set(main.COOKIE, "other")
        other.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "other-csrf"})
        assert other.post(path(miss)).status_code == 404
        assert other.post(path(miss)).json() == other.post(path({"id": "absent"})).json()
    _, diagnosis_miss = saved_check(client, document({"tier": "api"}), "readiness", draft["revision"])
    assert client.post(path(diagnosis_miss)).status_code == 404
    assert client.get(URL).json()["case"]["hints"] == []


def test_selector_help_shares_assistance_with_explanation_and_current_repair(client):
    draft, old = saved_check(client, document({"tier": "worker"}), "selector")
    draft, passed = saved_check(client, document({"tier": "api"}), "selector", draft["revision"])
    draft, recent = saved_check(client, document({"track": "green"}), "selector", draft["revision"])
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(reply["status"] == "explained" for reply in pool.map(lambda q: ask(client, old, q), ["worker", "matched"]))
    assert client.post(f"/v1/exercise-results/{old['id']}/explanation/selector").status_code == 200
    _, repaired = saved_check(client, document({"tier": "api"}), "selector", draft["revision"])
    assert passed["case"]["outcome"] == "unassisted_repair" and repaired["case"]["outcome"] == "hinted_repair"
    assert len(repaired["case"]["hints"]) == 1 and repaired["case"]["hints"][0]["result_id"] == old["id"]
    for original in (old, recent, passed):
        assert client.get("/v1/exercise-results/" + original["id"]).json() == original
