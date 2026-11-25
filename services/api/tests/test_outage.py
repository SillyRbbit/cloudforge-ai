"""Independent grading, revision-pinned assignments and exact checkpoint history."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from cloudforge import main, outage
from cloudforge.database import initialize
from conftest import ORIGIN, anonymous_client

BASE = "/v1/checkpoints/outage"
CASES = outage.load_cases()


def start(client, after=None):
    return client.post(BASE + "/start", json={"after_run_id": after}).raise_for_status().json()


def path(run):
    return BASE + "/" + run["id"]


def see(client, run, key):
    return client.post(path(run) + "/inspect", json={"snapshot_id": key}).raise_for_status().json()


def submit(client, run):
    return client.post(path(run) + "/check", json={"draft_revision": run["draft"]["revision"]}).raise_for_status().json()


def save(client, run, **updates):
    return client.put(path(run) + "/draft", json={**run["draft"], **updates}).raise_for_status().json()


def solution(client, run, *, inspect_first=True):
    service = run["case_id"] == "outage-01"
    resource = "service" if service else "policy"
    if inspect_first:
        run = see(client, run, "endpointslice" if service else "policy")
    doc = yaml.safe_load(run["starters"][resource])
    if service:
        doc["spec"]["selector"] = {"unit": "http"}
    else:
        doc["spec"]["ingress"][0]["from"] = [{"podSelector": {"matchExpressions": [
            {"key": "role", "operator": "In", "values": ["reporter"]}]}}]
    return save(client, run, resource=resource, diagnosis=resource, observation="endpoints" if service else "ingress",
                manifest=yaml.safe_dump(doc))


def test_assignment_races_neutral_public_views_and_repeat_credit(client):
    assert client.get(BASE).json() == {"runs": [], "can_assign": True}
    with ThreadPoolExecutor(max_workers=2) as workers:
        initial = list(workers.map(lambda _: start(client), range(2)))
    assert initial[0] == initial[1]
    first = initial[0]
    assert "answer" not in first and "review" not in first and set(first["starters"]) == {"service", "policy"}
    assert first["case_id"] == "outage-01" and client.get(path(first)).json() == first
    assert client.post(BASE + "/start", json={"after_run_id": first["id"]}).status_code == 409
    complete = submit(client, solution(client, first))
    assert (complete["score"], complete["outcome"]) == (3, "first_unassisted")
    assert complete["label"] == "manifest checked" and not complete["hints"]
    with ThreadPoolExecutor(max_workers=2) as workers:
        assigned = list(workers.map(lambda _: start(client, first["id"]), range(2)))
    second = assigned[0]
    assert assigned[1] == second and second["case_id"] == "outage-02"
    for key in ("title", "ticket", "instructions", "diagnoses", "observations"):
        assert first[key] == second[key]
    assert second["hints"] == second["inspected"] == second["results"] == []
    assert submit(client, solution(client, second))["outcome"] == "first_unassisted"
    repeat = start(client, second["id"])
    assert repeat["case_id"] == first["case_id"] and repeat["id"] != first["id"]
    assert submit(client, solution(client, repeat))["outcome"] == "practice_pass"
    assert client.get(path(first) + "/results/" + complete["id"]).json() == complete


def test_inspection_changes_only_new_check_and_stale_save_conflicts(client):
    current = solution(client, start(client), inspect_first=False)
    partial = submit(client, current)
    assert [f["passed"] for f in partial["feedback"]] == [True, False, True]
    assert partial["recommendation"].startswith("Inspect") and partial["score"] == 2
    updated = see(client, current, "endpointslice")
    assert updated["draft"]["manifest"] == current["draft"]["manifest"]
    assert updated["draft"]["revision"] > current["draft"]["revision"]
    assert client.put(path(current) + "/draft", json=current["draft"]).status_code == 409
    assert submit(client, updated)["outcome"] == "unassisted_repair"
    assert submit(client, current) == partial and partial["inspected"] == []


def test_result_bound_hints_actions_and_same_snapshot_retries(client):
    run = see(client, start(client), "policy")
    run = save(client, run, diagnosis="policy", observation="ingress", resource="policy", manifest=run["starters"]["policy"])
    miss = submit(client, run)
    assert miss["score"] == 0 and miss["recommendation"].startswith("Compare")
    assert client.post(path(run) + "/hint", json={"result_id": str(uuid4())}).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as workers:
        calls = list(workers.map(lambda _: client.post(path(run) + "/hint", json={"result_id": miss["id"]}).json(), range(2)))
    assert calls[0] == calls[1] and len(calls[0]["hints"]) == 1
    run = see(client, calls[0], "endpointslice")
    run = save(client, run, diagnosis="service", observation="endpoints", resource="service", manifest=run["starters"]["service"])
    partial = submit(client, run)
    assert partial["score"] == 2 and partial["recommendation"].startswith("Replace the Service selector")
    assert client.post(path(run) + "/hint", json={"result_id": miss["id"]}).status_code == 409
    run = solution(client, run)
    with ThreadPoolExecutor(max_workers=2) as workers:
        reps = list(workers.map(lambda _: submit(client, run), range(2)))
    assert reps[0] == reps[1] and reps[0]["outcome"] == "hinted_repair"
    assert not miss["hints"] and reps[0]["hints"][0]["result_id"] == miss["id"]
    archive = client.get(path(run) + "/results/" + miss["id"]).raise_for_status().json()
    assert archive == miss
    assert client.put(path(run) + "/draft", json=run["draft"]).status_code == 409


@pytest.mark.parametrize(("selector", "valid"), [
    ({"app": "api"}, True), ({"unit": "http", "app": "api"}, True), ({"zone": "west"}, False),
    ({"app": "worker"}, False), ({}, False), ({"zone": "east"}, False)])
def test_semantic_service_membership(selector, valid):
    c = CASES["outage-01"]
    doc = deepcopy(c["service"])
    doc["spec"]["selector"] = selector
    assert outage.repair(c, {"manifest": yaml.safe_dump(doc), "resource": "service"})[0] is valid


@pytest.mark.parametrize(("mutation", "valid"), [
    (lambda d: d["spec"]["ingress"][0]["from"][0].update(namespaceSelector={"matchLabels": {"kubernetes.io/metadata.name": "study"}}), True),
    (lambda d: d["spec"]["ingress"][0]["from"][0].update(podSelector={"matchExpressions": [{"key":"role", "operator":"In", "values":["reporter"]}]}), True),
    (lambda d: d["spec"]["ingress"][0].update({"from": [{"podSelector": {}}]}), False),
    (lambda d: d["spec"]["ingress"][0]["from"][0].update(namespaceSelector={}), False),
    (lambda d: d["spec"]["ingress"][0].update(ports=[]), False),
    (lambda d: d["spec"]["ingress"][0]["ports"][0].update(port=80), False),
    (lambda d: d["spec"]["ingress"][0]["ports"][0].update(protocol="UDP"), False),
    (lambda d: d["spec"].update(podSelector={}), False),
    (lambda d: d["spec"].update(egress=[{}]), False),
    (lambda d: d["metadata"].update(name="different"), False),
])
def test_policy_preserves_scope_and_accepts_equivalents(mutation, valid):
    c = CASES["outage-02"]
    doc = deepcopy(c["policy"])
    doc["spec"]["ingress"][0]["from"][0]["podSelector"]["matchLabels"]["role"] = "reporter"
    mutation(doc)
    assert outage.repair(c, {"manifest": yaml.safe_dump(doc), "resource": "policy"})[0] is valid


@pytest.mark.parametrize("resource", ["policy", "service"])
def test_malformed_yaml_cannot_grant_repair_credit(resource):
    c = CASES["outage-01" if resource == "service" else "outage-02"]
    for payload in ("kind: [", "---\nkind: X\n---\nkind: Y", "spec: &x {}\nok: *x", "kind: A\nkind: B"):
        assert not outage.repair(c, {"manifest": payload, "resource": resource})[0]


def test_restarted_assignment_and_archived_results_survive_updated_content(client, app, monkeypatch):
    run = start(client)
    original = submit(client, run)
    hint = client.post(path(run) + "/hint", json={"result_id": original["id"]}).raise_for_status().json()
    paused = solution(client, hint)
    updated = deepcopy(CASES)
    for c in updated.values():
        c["revision"] = 2
        c["ticket"] = "Revised ticket."
    load = outage.load_cases
    monkeypatch.setattr(outage, "load_cases", lambda directory=None: load(directory) if directory else updated)
    reopened = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(reopened) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert start(viewer) == paused
            assert viewer.get(path(run) + "/results/" + original["id"]).json() == original
            repaired = submit(viewer, paused)
            assert repaired["case_revision"] == 1 and repaired["outcome"] == "hinted_repair"
            assert start(viewer, run["id"])["case_revision"] == 2
    finally:
        reopened.state.engine.dispose()


def test_owner_origin_csrf_and_input_validation(client, app):
    r = start(client)
    url = path(r)
    with anonymous_client(app) as other:
        assert other.get(url).status_code == 401 and other.get(BASE).status_code == 401
        assert other.post(BASE + "/start", json={}).status_code == 401
    assert client.post(BASE + "/start", json={}, headers={"Origin":"https://foreign.invalid"}).status_code == 403
    assert client.post(url + "/inspect", json={"snapshot_id":"pods"}, headers={"X-CSRF-Token":"x"}).status_code == 403
    assert client.post(url + "/inspect", json={"snapshot_id":"answer"}).status_code == 422
    assert client.put(url + "/draft", json={**r["draft"], "manifest":"a"*16385}).status_code == 422
    assert client.put(url + "/draft", json={**r["draft"], "diagnosis":"invented"}).status_code == 422
    assert client.get(BASE + "/" + str(uuid4())).status_code == 404
    assert client.post(BASE+"/start",json={"after_run_id":str(uuid4())}).status_code == 404
    result = submit(client, solution(client, r))
    r2 = start(client, r["id"])
    assert client.get(path(r2) + "/results/" + result["id"]).status_code == 404


def test_v6_migration_preserves_existing_data(client, app):
    with app.state.engine.begin() as db:
        db.execute(text("DROP TABLE outage_reviews"))
        db.execute(text("DROP TABLE outage_results"))
        db.execute(text("DROP TABLE outage_runs"))
        db.execute(text("UPDATE schema_version SET version = 6 WHERE id=1"))
        before = db.execute(text("SELECT * FROM users")).all()
    initialize(app.state.engine)
    initialize(app.state.engine)
    assert {"outage_runs", "outage_results"} <= set(inspect(app.state.engine).get_table_names())
    with app.state.engine.connect() as db:
        assert db.execute(text("SELECT * FROM users")).all() == before
    assert client.get(BASE).json()["runs"] == []


@pytest.mark.parametrize("broken", ["extra_policy_fault", "wrong_endpoint", "wrong_address", "miskeyed", "not_reviewed"])
def test_validate_rejects_broken_or_unreviewed_snapshots(broken):
    c = deepcopy(CASES["outage-01"])
    if broken == "extra_policy_fault":
        c["policy"]["spec"]["ingress"] = []
    elif broken == "wrong_endpoint":
        c["endpointslice"]["endpoints"][0]["targetRef"]["name"] = "api-east"
    elif broken == "wrong_address":
        c["endpointslice"]["endpoints"][0]["addresses"] = ["10.0.0.99"]
    elif broken == "miskeyed":
        c["answer"]["snapshot"] = "pods"
    else:
        c["review"]["status"] = "pending"
    with pytest.raises(ValueError):
        outage.validate_case(c)
