"""Public coach decisions and provenance against real scored attempts and manifest checks."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cloudforge import coach
from cloudforge.catalog import get_pack
from cloudforge.database import initialize
from cloudforge.main import create_app
from cloudforge.models import CoachSession
from conftest import ORIGIN, anonymous_client


def current(client):
    return client.get("/v1/coach").raise_for_status().json()["session"]


def start(client):
    return client.post("/v1/coach/start", json={}).raise_for_status().json()["session"]


def post(client, session, command, **fields):
    return client.post("/v1/coach/session", json={
        "session_id": session["id"], "revision": session["revision"], "command": command, **fields,
    })


def quiz(client, score, lesson=coach.LESSON):
    bank = {row["id"]: row for row in get_pack()["questions"] if row["lesson_id"] == lesson}
    path = "/v1/attempts"
    attempt = client.post(path, json={"lesson_id": lesson}, headers={"Idempotency-Key": str(uuid4())}).raise_for_status().json()
    path += "/" + attempt["id"]
    for q in attempt["questions"][:score]:
        item = bank[q["item_id"]]
        option = next(opt["id"] for opt in q["options"] if opt["text"] == item["options"][item["answer"]])
        attempt = client.put(path + "/responses/" + q["id"], json={"revision": attempt["revision"], "option_id": option}).raise_for_status().json()
    assert client.post(path + "/submit", json={}).raise_for_status().json()["score"] == score


def check(client, exercise, passing=True, note=""):
    worker = exercise == coach.TRANSFER
    name, key, deploy, env = ("worker-credentials", "queue-token", "worker", "QUEUE_TOKEN") if worker else (
        "app-credentials", "api-token", "api", "APP_TOKEN")
    if exercise.startswith("cka-followup-"):
        name, key, deploy, env = "report-access", "export-token", "reporter", "EXPORT_TOKEN"
    manifest = f"""apiVersion: v1
kind: Secret
metadata: {{name: {name}, namespace: study}}
stringData: {{{key}: cloudforge-demo-only}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {{name: {deploy}, namespace: study}}
spec:
  selector: {{matchLabels: {{app: {deploy}}}}}
  template:
    metadata: {{labels: {{app: {deploy}}}}}
    spec:
      containers:
        - name: {deploy}
          image: example.invalid/service:1
          env:
            - name: {env}
              valueFrom:
                secretKeyRef: {{name: {name}, key: {key if passing else 'wrong-key'}}}
{note}"""
    path = "/v1/exercises/" + exercise
    prior = client.get(path).raise_for_status().json()["draft"]
    revision = prior["revision"] if prior else 0
    draft = client.put(path + "/draft", json={"revision": revision, "exercise_revision": 1, "manifest": manifest}).raise_for_status().json()
    return client.post(path + "/check", json={"draft_revision": draft["revision"], "exercise_revision": 1}).raise_for_status().json()


def test_empty_diagnostic_restart_redirect_and_end(client, app):
    assert current(client) is None
    row = start(client)
    assert (row["action"], row["target_id"], row["hints_shown"]) == ("diagnostic", coach.LESSON, 0)
    assert start(client) == row
    assert post(client, row, "hint").status_code == 409
    manual = post(client, row, "redirect", target="lesson").raise_for_status().json()["session"]
    assert manual["reason"] != row["reason"] and manual["action"] == "lesson"
    assert post(client, row, "end").status_code == 409
    restarted = create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        initialize(restarted.state.engine)
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            assert current(viewer) == start(viewer) == manual
            ended = post(viewer, manual, "end").raise_for_status().json()["session"]
            assert ended["status"] == "ended" and current(client) == ended
            assert start(client)["id"] != ended["id"]
    finally:
        restarted.state.engine.dispose()


def test_local_quiz_and_completion_change_the_next_decision(client):
    start(client)
    quiz(client, 2)
    row = current(client)
    assert row["action"] == "lesson" and "2/5" in row["reason"]
    client.put("/v1/lessons/" + coach.LESSON + "/completion", json={"completed": True}).raise_for_status()
    assert current(client)["action"] == "diagnostic"
    quiz(client, 4)
    assert current(client)["action"] == "original"
    assert current(client)["target_id"] == coach.SECRET


@pytest.mark.parametrize("hinted", [False, True])
def test_repair_then_unassisted_first_transfer_and_later_checks(client, hinted):
    quiz(client, 5)
    failed = check(client, coach.SECRET, passing=False)
    assert failed["score"] == 5
    row = start(client)
    assert row["action"] == "repair" and row["target_id"] == coach.SECRET
    assert "5/5" in row["reason"] and "5/6" in row["reason"] and "key" in row["reason"]
    if hinted:
        row = post(client, row, "hint").raise_for_status().json()["session"]
        assert "key" in row["hint"] and row["hints_shown"] == 1
        assert post(client, row, "hint").raise_for_status().json()["session"] == row
    fixed = check(client, coach.SECRET)
    assert fixed["score"] == 6
    row = current(client)
    assert row["action"] == "transfer" and row["target_id"] == coach.TRANSFER
    assert row["repair_outcome"] == ("assisted" if hinted else "unassisted")
    assert row["hints_shown"] == int(hinted) and row["hint"] is None
    assert check(client, coach.TRANSFER)["score"] == 6
    success = current(client)
    assert (success["action"], success["transfer_outcome"]) == ("complete", "first_unassisted")
    evidence = client.get("/v1/course").raise_for_status().json()
    assert (evidence["assisted_repairs"], evidence["unassisted_practicals"]) == (int(hinted), 2 - int(hinted))
    post(client, success, "end").raise_for_status()
    same = start(client)
    assert same["transfer_outcome"] == "first_unassisted"
    check(client, coach.TRANSFER, passing=False)
    check(client, coach.TRANSFER, note="# rechecked\n")
    assert current(client)["transfer_outcome"] == "first_unassisted"
    assert client.get("/v1/exercise-results/" + failed["id"]).raise_for_status().json() == failed


def test_old_transfer_failure_then_new_session_success_is_a_retry(client):
    assert check(client, coach.TRANSFER, passing=False)["score"] == 5
    quiz(client, 5)
    check(client, coach.SECRET)
    row = start(client)
    assert row["action"] == "transfer" and "5/6" in row["reason"]
    assert check(client, coach.TRANSFER)["score"] == 6
    assert current(client)["transfer_outcome"] == "after_retry"


def test_preexisting_transfer_pass_is_never_new_unassisted_evidence(client):
    quiz(client, 5)
    check(client, coach.SECRET)
    check(client, coach.TRANSFER)
    row = start(client)
    assert row["action"] == "complete" and row["transfer_outcome"] is None
    # Only the original checked Secret earned credit. The earlier variation was outside a fresh transfer.
    assert client.get("/v1/course").json()["unassisted_practicals"] == 1


def test_assistance_survives_ending_session_before_repair(client):
    quiz(client, 5)
    check(client, coach.SECRET, passing=False)
    row = post(client, start(client), "hint").raise_for_status().json()["session"]
    post(client, row, "end").raise_for_status()
    check(client, coach.SECRET)
    row = start(client)
    assert row["action"] == "transfer" and row["repair_outcome"] == "assisted"


def test_newly_repaired_secret_precedes_older_failed_config(client):
    quiz(client, 4)
    url = "/v1/exercises/" + coach.CONFIG
    draft = client.put(url + "/draft", json={"revision": 0, "exercise_revision": 1, "manifest": "kind: ConfigMap"}).raise_for_status().json()
    client.post(url + "/check", json={"exercise_revision": 1, "draft_revision": draft["revision"]}).raise_for_status()
    check(client, coach.SECRET, passing=False)
    assert start(client)["target_id"] == coach.SECRET
    check(client, coach.SECRET)
    assert current(client)["action"] == "transfer"


def test_concurrent_start_and_redirect_keep_a_single_session(client, app):
    with ThreadPoolExecutor(max_workers=2) as pool:
        starts = list(pool.map(lambda _: start(client), range(2)))
    assert starts[0] == starts[1]
    with Session(app.state.engine) as db:
        assert db.scalar(select(func.count()).select_from(CoachSession)) == 1
    row = starts[0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        writes = list(pool.map(lambda target: post(client, row, "redirect", target=target), ["lesson", "original"]))
    assert sorted(response.status_code for response in writes) == [200, 409]


def test_coach_requires_owner_and_csrf_and_valid_redirect(client, app):
    with anonymous_client(app) as anon:
        assert anon.get("/v1/coach").status_code == 401
        assert anon.post("/v1/coach/start", json={}).status_code == 401
    row = start(client)
    assert post(client, row, "redirect", target="transfer").status_code == 422
    assert post(client, row, "end", target="lesson").status_code == 422
    assert post(client, row, "redirect").status_code == 422
    assert post(client, dict(row, id=str(uuid4())), "end").status_code == 404
    assert client.post("/v1/coach/start", json={}, headers={"X-CSRF-Token":"invalid"}).status_code == 403
    assert current(client) == row
