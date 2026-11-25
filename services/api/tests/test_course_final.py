"""Owner-scoped course progress, independent final forms and connected local capstone."""
from concurrent.futures import ThreadPoolExecutor
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from cloudforge import course_final, main
from cloudforge.database import initialize, write_session
from cloudforge.models import AuthSession, CourseFinal, CoursePosition, User
from conftest import ORIGIN
from test_connection_comparisons import check, path, policy_with_miss
from test_exercises import canonical

URL = "/v1/course"
FINAL = URL + "/finals"


def start(client, previous=None):
    return client.post(FINAL, json={"previous_attempt_id": previous}).raise_for_status().json()


def saved(client, attempt, *, responses=None, manifests=None):
    return client.put(FINAL + "/" + attempt["id"] + "/draft", json={
        "revision": attempt["revision"], "responses": responses or {}, "manifests": manifests or {},
    }).raise_for_status().json()


def submit(client, attempt):
    return client.post(FINAL + "/" + attempt["id"] + "/submit", json={
        "revision": attempt["revision"],
    }).raise_for_status().json()


def valid_manifests(form):
    name, secret, key, variable, role, port = course_final.CASES[form]
    provider = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": secret, "namespace": "study"},
                "stringData": {key: "cloudforge-demo-only"}}
    labels = {"app": name}
    deployment = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": "study"},
                  "spec": {"selector": {"matchLabels": labels},
                           "template": {"metadata": {"labels": labels}, "spec": {"containers": [
                               {"name": name, "image": "study:v1", "env": [
                                   {"name": variable, "valueFrom": {"secretKeyRef": {"name": secret, "key": key}}}]}
                           ]}}}}
    policy = canonical()
    spec = policy["spec"]
    spec["podSelector"] = {"matchExpressions": [{"key": "app", "operator": "In", "values": [name]}]}
    spec.pop("policyTypes")
    rule = spec["ingress"][0]
    rule["from"][0]["podSelector"]["matchLabels"]["role"] = role
    rule["ports"] = [{"port": port, "endPort": port}]
    return {"deployment": json.dumps(deployment) + "\n---\n" + json.dumps(provider), "policy": json.dumps(policy)}


def answers(app, attempt, limit=10):
    with app.state.engine.connect() as db:
        snap = db.scalar(select(CourseFinal.snapshot).where(CourseFinal.id == attempt["id"]))
        return {q["id"]: q["correct_option_id"] for q in snap["questions"][:limit]}


def private_before_submit(attempt):
    assert attempt["score"] is attempt["review"] is attempt["findings"] is attempt["passed"] is None
    for word in ("correct_option_id", "explanation", "source_url", "grader_revision", "binding"):
        assert f'"{word}":' not in json.dumps(attempt)


def test_new_forms_assess_all_domains_keep_keys_private_and_preserve_retries(app, client):
    history = []
    prompt_sets = []
    for index in range(3):
        attempt = start(client, history[-1]["id"] if history else None)
        private_before_submit(attempt)
        assert attempt["fresh"] == (index < 2) and attempt["pass_score"] == 8
        assert len(attempt["questions"]) == 10
        assert len({q["objective_id"].split("-")[0] for q in attempt["questions"]}) == 5
        prompt_sets.append({q["prompt"] for q in attempt["questions"]})
        revision = saved(client, attempt, responses=answers(app, attempt, 7 + index),
                         manifests=valid_manifests(attempt["form_id"]))
        private_before_submit(revision)
        finished = submit(client, revision)
        assert finished["score"] == 7 + index and finished["capstone_passed"]
        assert finished["passed"] == (index > 0)
        assert len(finished["findings"]) == 12 and all(row["passed"] for row in finished["findings"])
        assert all(row["source_url"].startswith(course_final.SOURCE_PREFIX) for row in finished["review"])
        assert finished["revisit_objective_ids"] == sorted({q["objective_id"] for q in finished["review"] if not q["correct"]})
        assert submit(client, revision) == finished
        history.append(finished)
    assert not prompt_sets[0] & prompt_sets[1] and prompt_sets[0] == prompt_sets[2]
    for result in history:
        assert client.get(FINAL + "/" + result["id"]).json() == result
    assert [row["id"] for row in client.get(URL).json()["finals"]] == [row["id"] for row in reversed(history)]


@pytest.mark.parametrize("fault,requirement", [
    ("hardcoded", "reference"), ("wider-source", "sources"), ("different-template", "policy-target"),
    ("selector-mismatch", "resources"), ("malformed", "resources"),
])
def test_capstone_failure_points_to_specific_objective(app, client, fault, requirement):
    attempt = start(client)
    manifests = valid_manifests(attempt["form_id"])
    first, second = map(json.loads, manifests["deployment"].split("\n---\n"))
    if fault == "hardcoded":
        env = first["spec"]["template"]["spec"]["containers"][0]["env"][0]
        del env["valueFrom"]
        env["value"] = "cloudforge-demo-only"
    elif fault == "wider-source":
        policy = json.loads(manifests["policy"])
        policy["spec"]["ingress"][0].pop("from")
        manifests["policy"] = json.dumps(policy)
    elif fault == "different-template":
        first["spec"]["template"]["metadata"]["labels"] = {"app": "different"}
        first["spec"]["selector"] = {"matchLabels": {"app": "different"}}
    elif fault == "selector-mismatch":
        first["spec"]["selector"] = {"matchLabels": {"app": "different"}}
    manifests["deployment"] = "spec: [" if fault == "malformed" else json.dumps(first) + "\n---\n" + json.dumps(second)
    finished = submit(client, saved(client, attempt, responses=answers(app, attempt), manifests=manifests))
    assert finished["score"] == 10 and finished["capstone_passed"] is False and finished["passed"] is False
    assert requirement in {row["id"] for row in finished["findings"] if not row["passed"]}
    assert finished["revisit_objective_ids"] == ["networking-02" if fault == "wider-source" else "workloads-02"]


def test_concurrent_start_retry_stale_saves_invalid_answers_and_csrf(client):
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = list(pool.map(lambda _: start(client), range(2)))
    assert requests[0] == requests[1]
    first = requests[0]
    url = FINAL + "/" + first["id"]
    q1, q2 = first["questions"][:2]
    assert client.put(url + "/draft", json={"revision": 0, "responses": {q1["id"]: q2["options"][0]["id"]}}).status_code == 422
    assert client.put(url + "/draft", json={"revision": 0, "manifests": {"injected": "yaml"}}).status_code == 422
    updated = saved(client, first, responses={q1["id"]: q1["options"][0]["id"]})
    assert client.post(url + "/submit", json={"revision": 0}).status_code == 409
    assert client.put(url + "/draft", json={"revision": 0}).status_code == 409
    assert client.post(url + "/submit", json={"revision": 1}, headers={"X-CSRF-Token": "bad"}).status_code == 403
    updated = saved(client, updated, responses={q1["id"]: None})
    result = submit(client, updated)
    assert result["score"] == 0
    assert client.put(url + "/draft", json={"revision": result["revision"]}).status_code == 409
    assert client.post(FINAL, json={"previous_attempt_id": "wrong"}).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        retries = list(pool.map(lambda _: start(client, result["id"]), range(2)))
    assert retries[0] == retries[1] and retries[0]["id"] != result["id"]


def test_frozen_form_draft_restart_owner_privacy_and_migration(app, client, monkeypatch, tmp_path):
    old = check(client, policy_with_miss("worker"))
    comparison = client.post(path(old)).raise_for_status().json()
    with app.state.engine.begin() as db:
        CoursePosition.__table__.drop(db)
        CourseFinal.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=12 WHERE id=1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    before = start(client)
    one = before["questions"][0]
    updated = saved(client, before, responses={one["id"]: one["options"][0]["id"]},
                    manifests=valid_manifests(before["form_id"]))
    reopened = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    monkeypatch.setattr(course_final, "BANK", tmp_path / "removed-in-next-release")
    try:
        with TestClient(reopened) as fresh:
            fresh.cookies.update(client.cookies)
            fresh.headers.update({"Origin": ORIGIN, "X-CSRF-Token": client.headers["X-CSRF-Token"]})
            assert fresh.get(FINAL + "/" + before["id"]).json() == updated
            assert fresh.get(URL).json()["resume"] == {"kind": "final", "attempt_id": before["id"], "lesson_id": None}
            assert fresh.get(path(old)).json() == comparison
            assert submit(fresh, updated)["capstone_passed"]
        with write_session(app.state.engine) as db:
            db.add(User(id="second", owner_slot=2, display_name="Other", email="other@example.test", password_hash="unused"))
            db.flush()
            db.add(AuthSession(token_hash=main.token_hash("other-course"), csrf_token="other", user_id="second",
                               expires_at=main.now() + 300))
        with TestClient(reopened) as foreign:
            assert foreign.get(URL).status_code == 401
            foreign.cookies.set(main.COOKIE, "other-course")
            foreign.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "other"})
            assert foreign.get(URL).json()["finals"] == []
            assert foreign.get(FINAL + "/" + before["id"]).status_code == 404
            assert foreign.put(FINAL + "/" + before["id"] + "/draft", json={"revision": 0}).status_code == 404
            assert foreign.post(FINAL + "/" + before["id"] + "/submit", json={"revision": 0}).status_code == 404
    finally:
        reopened.state.engine.dispose()


def test_reading_quiz_practical_and_final_are_independent(app, client):
    course = client.get(URL).raise_for_status().json()
    assert not course["started"] and not course["completed"] and len(course["domains"]) == 5
    first, second = course["lessons"][:2]
    assert course["resume"]["lesson_id"] == first["id"]
    client.put(URL + "/resume", json={"kind": "lesson", "lesson_id": second["id"]}).raise_for_status()
    assert client.get(URL).json()["resume"]["lesson_id"] == second["id"]
    miss = check(client, policy_with_miss("worker"))
    client.post(path(miss)).raise_for_status()
    check(client, canonical())
    policy = canonical()
    policy["metadata"]["annotations"] = {"test": "repeat"}
    check(client, policy)
    fresh = client.get(URL).json()
    assert fresh["assisted_repairs"] == 1 and fresh["unassisted_practicals"] == 0
    assert fresh["quizzes_passed"] == fresh["lessons_read"] == 0
    final = start(client)
    submit(client, saved(client, final, responses=answers(app, final), manifests=valid_manifests(final["form_id"])))
    continuing = client.get(URL).json()
    assert not continuing["completed"] and continuing["resume"] == {"kind": "lesson", "lesson_id": first["id"], "attempt_id": None}
    for lesson in course["lessons"]:
        client.put("/v1/lessons/" + lesson["id"] + "/completion", json={"completed": True}).raise_for_status()
    completed = client.get(URL).json()
    assert completed["completed"] and completed["resume"]["kind"] == "completion"
    assert completed["lessons_read"] == len(course["lessons"]) and completed["quizzes_passed"] == 0
    assert completed["assisted_repairs"] == 1 and completed["unassisted_practicals"] == 0
