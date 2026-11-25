"""Case selection semantics, account provenance, and frozen incident evidence."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import text

from cloudforge import main, service_case
from cloudforge.catalog import CURRICULUM, get_pack
from cloudforge.database import initialize, SCHEMA_VERSION
from cloudforge.exercise_registry import load_exercises
from cloudforge.models import ServiceCaseProgress
from conftest import ORIGIN, anonymous_client

TASK = load_exercises(get_pack(), CURRICULUM)[service_case.ID]
URL = "/v1/exercises/" + service_case.ID


def document(selector):
    doc = deepcopy(TASK["fixture"]["service"])
    doc["spec"]["selector"] = selector
    return doc


def grade(doc):
    manifest = doc if isinstance(doc, str) else yaml.safe_dump(doc)
    return service_case.check_manifest(manifest, TASK["requirements"], fixture=TASK["fixture"], diagnosis="selector")


@pytest.mark.parametrize(("selector", "finding"), [
    ({"tier": "api"}, ""), ({"app": "inventory", "tier": "api"}, ""),
    ({"app": "inventory", "tier": "backend"}, "none"), ({"tier": "api", "track": "blue"}, "subset"),
    ({"app": "inventory"}, "unintended"), ({"tier": "worker"}, "unintended"), ({"track": "blue"}, "unintended"),
    ({}, "invalid"), (None, "invalid"), ({"matchExpressions": []}, "invalid"), ({"tier": True}, "invalid"),
])
def test_selector_uses_observed_membership(selector, finding):
    rows, diagnostic = grade(document(selector))
    assert diagnostic is None and rows[-1]["finding"] == finding
    assert rows[-1]["passed"] == (not finding)
    assert all(row["passed"] for row in rows[:-1])


@pytest.mark.parametrize(("change", "failed"), [
    (lambda doc: doc.update(kind="Pod"), "service"),
    (lambda doc: doc["metadata"].update(namespace="other"), "service"),
    (lambda doc: doc["spec"].update(type="ExternalName", externalName="example.invalid"), "service"),
    (lambda doc: doc["spec"].update(clusterIP="None"), "service"),
    (lambda doc: doc["spec"]["ports"][0].update(targetPort="8080"), "port"),
    (lambda doc: doc["spec"]["ports"][0].update(port=443), "port"),
    (lambda doc: doc["spec"]["ports"][0].update(protocol="UDP"), "port"),
    (lambda doc: doc["spec"]["ports"].append({"port": 9999}), "port"),
])
def test_preserve_service_and_forwarding(change, failed):
    doc = document({"tier": "api"})
    change(doc)
    assert failed in [r["id"] for r in grade(doc)[0] if not r["passed"]]


def test_defaults_and_ambiguous_yaml():
    doc = document({"tier": "api"})
    del doc["spec"]["ports"][0]["protocol"], doc["spec"]["type"]
    assert all(r["passed"] for r in grade(doc)[0])
    for invalid in ("a: [", "spec: &a {}\nother: *a", "apiVersion: v1\napiVersion: v1",
                    yaml.safe_dump(doc) + "---\n" + yaml.safe_dump(doc)):
        rows, diagnostic = grade(invalid)
        assert diagnostic and all(not r["passed"] for r in rows if r["id"] != "diagnosis")


def saved_check(client, doc, diagnosis, revision=0):
    draft = client.put(URL + "/draft", json={"revision": revision, "exercise_revision": 1,
        "manifest": yaml.safe_dump(doc), "diagnosis": diagnosis}).raise_for_status().json()
    result = client.post(URL + "/check", json={"draft_revision": draft["revision"],
                                               "exercise_revision": 1}).raise_for_status().json()
    return draft, result


def test_inspections_and_hints_are_separate_and_frozen(client, app):
    saved = client.post("/v1/coach/start", json={"scope": "dashboard"}).raise_for_status().json()
    workspace = client.get(URL).raise_for_status().json()
    assert workspace["case"]["inspected"] == [] and workspace["case"]["hints"] == []
    link = {"id": service_case.ID, "title": workspace["exercise"]["title"]}
    assert client.get("/v1/lessons/cka-service-selectors").json()["exercises"] == [link]
    objectives = [row for domain in client.get("/v1/objectives").json()["domains"] for row in domain["objectives"]]
    assert [row["id"] for row in objectives if link in row["exercises"]] == ["troubleshooting-05"]
    assert "fixture" not in workspace["exercise"] and "intended_pods" not in str(workspace)
    for key in ("pods", "service", "pods"):
        inspected = client.post(URL + "/inspect", json={"exercise_revision": 1, "evidence_id": key}).raise_for_status().json()
    assert inspected["inspected"] == ["pods", "service"] and inspected["hints"] == []
    doc = document({"tier": "api"})
    draft, first = saved_check(client, doc, "selector")
    assert first["score"] == first["total"] == 4 and first["case"]["outcome"] == "first_unassisted"
    assert first["case"]["inspected"] == inspected["inspected"] and first["case"]["hints"] == []
    assert "finding" not in first["feedback"][0]
    assert client.post(URL + "/hint", json={"exercise_revision": 1, "result_id": first["id"]}).status_code == 409
    doc["spec"]["selector"] = {"tier": "api", "track": "blue"}
    draft, missed = saved_check(client, doc, "selector", draft["revision"])
    payload = {"exercise_revision": 1, "result_id": missed["id"]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post(URL + "/hint", json=payload).raise_for_status().json(), range(2)))
    assert responses[0] == responses[1]
    assert len(responses[0]["hints"]) == 1 and "differs" in responses[0]["hints"][0]["text"]
    assert client.get("/v1/exercise-results/" + missed["id"]).json() == missed
    doc["spec"]["selector"] = {"tier": "api"}
    draft, repaired = saved_check(client, doc, "selector", draft["revision"])
    assert repaired["case"]["outcome"] == "hinted_repair" and repaired["case"]["hints"] == responses[0]["hints"]
    assert client.post(URL + "/hint", json=payload).status_code == 409
    assert client.post(URL + "/check", json={"exercise_revision": 1, "draft_revision": draft["revision"]}).json() == repaired
    resumed = client.get("/v1/coach?scope=dashboard").raise_for_status().json()["session"]
    assert {k: v for k, v in resumed.items() if k != "revision"} == {
        k: v for k, v in saved["session"].items() if k != "revision"}
    assert client.get("/v1/exercise-results/" + first["id"]).json() == first


def test_diagnosis_only_edit_and_unassisted_repair(client):
    doc = document({"tier": "api"})
    draft, miss = saved_check(client, doc, "readiness")
    assert miss["score"] == 3 and miss["case"]["diagnosis"] == "readiness"
    next_draft, passed = saved_check(client, doc, "selector", draft["revision"])
    assert next_draft["revision"] == draft["revision"] + 1
    assert passed["case"]["outcome"] == "unassisted_repair" and passed["case"]["diagnosis"] == "selector"
    doc["spec"]["selector"]["app"] = "inventory"
    _, repeat = saved_check(client, doc, "selector", next_draft["revision"])
    assert repeat["case"]["outcome"] == "practice_pass"


def test_case_writes_require_auth_origin_and_current_revision(app, client):
    payload = {"exercise_revision": 1, "evidence_id": "service"}
    with anonymous_client(app) as anon:
        assert anon.get(URL).status_code == 401 and anon.post(URL + "/inspect", json=payload).status_code == 401
    assert client.post(URL + "/inspect", json=payload, headers={"X-CSRF-Token": "bad"}).status_code == 403
    assert client.post(URL + "/inspect", json={**payload, "exercise_revision": 2}).status_code == 409
    assert client.post(URL + "/inspect", json={**payload, "evidence_id": "answer"}).status_code == 422
    assert client.get(URL).json()["case"]["inspected"] == []


def test_fixture_update_and_restart_preserve_original_snapshot_and_draft(app, client, monkeypatch):
    draft, original = saved_check(client, document({"tier": "api"}), "selector")
    tasks = load_exercises(get_pack(), CURRICULUM)
    tasks[service_case.ID]["revision"] = 2
    fixture = tasks[service_case.ID]["fixture"]
    fixture.update(revision=2, ticket="A revised ticket with new evidence.")
    fixture["pods"][0]["metadata"]["labels"]["track"] = "gold"
    monkeypatch.setattr(main, "load_exercises", lambda *_: tasks)
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            ws = viewer.get(URL).raise_for_status().json()
            assert ws["case"]["fixture_revision"] == 2 and ws["draft"] == draft
            assert viewer.get("/v1/exercise-results/" + original["id"]).json() == original
            assert viewer.post(URL + "/check", json={"exercise_revision": 1, "draft_revision": draft["revision"]}).json() == original
            assert original["case"]["ticket"] != ws["case"]["ticket"]
            assert original["case"]["evidence"] != ws["case"]["evidence"]
    finally:
        restarted.state.engine.dispose()


def test_schema_five_upgrade_is_repeatable(app, client):
    old = client.get("/v1/lessons/cka-service-selectors").raise_for_status().json()
    with app.state.engine.begin() as conn:
        ServiceCaseProgress.__table__.drop(conn)
        conn.execute(text("UPDATE schema_version SET version = 5 WHERE id = 1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    with app.state.engine.begin() as conn:
        assert conn.execute(text("SELECT version FROM schema_version WHERE id = 1")).scalar_one() == SCHEMA_VERSION
    assert client.get("/v1/lessons/cka-service-selectors").json() == old
    assert client.get(URL).json()["case"]["inspected"] == []
