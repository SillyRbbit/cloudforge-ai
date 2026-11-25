"""Publish real packs and reopen a learner's saved work across API restarts."""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

import httpx
import yaml


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "services/api/cloudforge"
EXERCISE_ID = "cka-network-policy-ingress"
CONFIGMAP_ID = "cka-configmap-deployment"
SERVICE_CASE_ID = "cka-service-selector-repair"
IDENTITY = {"email": "upgrade@cloudforge.test", "password": "local-fixture-password"}


@contextmanager
def running_api(env):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "cloudforge.main:app", "--fd", str(listener.fileno()), "--log-level", "error"],
            env=env,
            pass_fds=(listener.fileno(),),
        )
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers={"Origin": "http://127.0.0.1:3000"}) as client:
                for _ in range(100):
                    if process.poll() is not None:
                        raise RuntimeError("API exited before startup")
                    try:
                        if client.get("/health", timeout=0.5).is_success:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.05)
                else:
                    raise RuntimeError("API did not start")
                yield client
        finally:
            process.terminate()
            process.wait(timeout=10)


def authenticate(client, first_visit=False):
    client.headers["X-CSRF-Token"] = client.get("/v1/auth/session").raise_for_status().json()["csrf_token"]
    if first_visit:
        response = client.post("/v1/auth/setup", json={**IDENTITY, "display_name": "Upgrade fixture"})
    else:
        response = client.post("/v1/auth/login", json=IDENTITY)
    client.headers["X-CSRF-Token"] = response.raise_for_status().json()["csrf_token"]


def start_attempt(client, lesson, key):
    return client.post("/v1/attempts", json={"lesson_id": lesson}, headers={"Idempotency-Key": key}).raise_for_status().json()


def saved_fields(attempt):
    return {key: value for key, value in attempt.items() if key != "server_now"}


def network_policy_coverage(client, revision):
    result = client.get("/v1/objectives").raise_for_status().json()
    assert result["pack_revision"] == revision
    return next(obj for domain in result["domains"] for obj in domain["objectives"] if obj["id"] == "networking-02")


def install_shipped_exercise(directory, exercise_id):
    name = f"{exercise_id}-v1.json"
    shipped_dir = SOURCE / "exercises"
    shipped = json.loads((shipped_dir / "index.json").read_text())
    entry = next(item for item in shipped["revisions"] if item["file"] == name)
    shutil.copy2(shipped_dir / name, directory / name)
    index_path = directory / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {"revisions": []}
    index["revisions"].append(entry)
    index_path.write_text(json.dumps(index))


def verify_added_secret(exercises, env):
    prior_work = {}
    prior_results = {}
    secret_path = "/v1/exercises/cka-secret-deployment"
    with running_api(env) as client:
        authenticate(client)
        assert client.get(secret_path).status_code == 404
        for exercise_id in (EXERCISE_ID, CONFIGMAP_ID):
            workspace = client.get(f"/v1/exercises/{exercise_id}").raise_for_status().json()
            assert workspace["draft"] and workspace["results"]
            prior_work[exercise_id] = workspace
            for row in workspace["results"]:
                result_path = "/v1/exercise-results/" + row["id"]
                prior_results[result_path] = client.get(result_path).raise_for_status().json()

    install_shipped_exercise(exercises, "cka-secret-deployment")
    with running_api(env) as client:
        authenticate(client)
        current = client.get(secret_path).raise_for_status().json()
        assert current["exercise"]["objective_id"] == "workloads-02"
        assert current["draft"] is None and current["results"] == []
        draft = client.put(secret_path + "/draft", json={
            "exercise_revision": 1, "revision": 0,
            "manifest": "# Only the supplied synthetic value belongs in this exercise.\n",
        }).raise_for_status().json()
        checked = client.post(secret_path + "/check", json={
            "exercise_revision": 1, "draft_revision": draft["revision"],
        }).raise_for_status().json()
        assert checked["label"] == "manifest checked" and checked["score"] == 0

    with running_api(env) as client:
        authenticate(client)
        assert client.get(secret_path).raise_for_status().json()["draft"] == draft
        assert client.get("/v1/exercise-results/" + checked["id"]).raise_for_status().json() == checked
        for exercise_id, workspace in prior_work.items():
            assert client.get(f"/v1/exercises/{exercise_id}").raise_for_status().json() == workspace
        for result_path, expected in prior_results.items():
            assert client.get(result_path).raise_for_status().json() == expected
    print("Secret exercise installed. ConfigMap and NetworkPolicy drafts and checked results matched after restart.")


def verify_exercise_update(directory, env):
    path = f"/v1/exercises/{EXERCISE_ID}"
    manifest = """apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: study-api, namespace: study}
spec:
  podSelector: {matchLabels: {app: api}}
  ingress:
    - from: [{podSelector: {matchLabels: {role: client}}}]
      ports: [{port: 8080}]
"""
    with running_api(env) as client:
        authenticate(client)
        assert client.get(f"/v1/exercises/{CONFIGMAP_ID}").status_code == 404
        original = client.get(path).raise_for_status().json()["exercise"]
        assert original["revision"] == 1
        draft = client.put(path + "/draft", json={
            "exercise_revision": 1, "manifest": manifest, "revision": 0,
        }).raise_for_status().json()
        first = client.post(path + "/check", json={
            "exercise_revision": 1, "draft_revision": draft["revision"],
        }).raise_for_status().json()
        assert first["score"] == first["total"] == 5 and first["label"] == "manifest checked"
        # A subsequent ungraded edit must also survive the release.
        saved = client.put(path + "/draft", json={
            "exercise_revision": 1, "manifest": manifest + "# saved edit\n", "revision": draft["revision"],
        }).raise_for_status().json()

    # Install the second task without replacing the existing NetworkPolicy revision.
    exercises = directory / "cloudforge" / "exercises"
    install_shipped_exercise(exercises, CONFIGMAP_ID)
    with running_api(env) as client:
        authenticate(client)
        previous = client.get(path).raise_for_status().json()
        assert previous["draft"] == saved and previous["exercise"] == original
        assert [row["id"] for row in previous["results"]] == [first["id"]]
        assert client.get("/v1/exercise-results/" + first["id"]).raise_for_status().json() == first
        configmap_path = f"/v1/exercises/{CONFIGMAP_ID}"
        new_task = client.get(configmap_path).raise_for_status().json()
        assert new_task["draft"] is None and new_task["results"] == []
        assert new_task["exercise"]["objective_id"] == "workloads-02"
        configmap_draft = client.put(configmap_path + "/draft", json={
            "exercise_revision": 1, "manifest": "kind: ConfigMap\n---\nkind: Deployment\n", "revision": 0,
        }).raise_for_status().json()
        configmap_result = client.post(configmap_path + "/check", json={
            "exercise_revision": 1, "draft_revision": configmap_draft["revision"],
        }).raise_for_status().json()
        assert configmap_result["exercise_id"] == CONFIGMAP_ID and configmap_result["score"] < configmap_result["total"]

    verify_added_secret(exercises, env)

    # Ship a wording-only revision in this temporary installation.
    update = json.loads((exercises / f"{EXERCISE_ID}-v1.json").read_text())
    update["revision"] = 2
    update["title"] += " (revision 2 fixture)"
    candidate = exercises / f"{EXERCISE_ID}-v2.json"
    candidate.write_text(json.dumps(update))
    index_path = exercises / "index.json"
    index = json.loads(index_path.read_text())
    index["revisions"].append({"file": candidate.name, "sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()})
    index_path.write_text(json.dumps(index))
    second = None
    for _ in range(2):
        with running_api(env) as client:
            authenticate(client)
            page = client.get(path).raise_for_status().json()
            assert client.get(configmap_path).raise_for_status().json()["draft"] == configmap_draft
            assert client.get("/v1/exercise-results/" + configmap_result["id"]).raise_for_status().json() == configmap_result
            assert page["exercise"]["revision"] == 2 and page["exercise"]["title"] == update["title"]
            assert client.get("/v1/exercise-results/" + first["id"]).raise_for_status().json() == first
            history = {row["id"] for row in page["results"]}
            assert first["id"] in history
            if second is None:
                assert page["draft"] == saved
                stale = client.post(path + "/check", json={
                    "exercise_revision": 1, "draft_revision": saved["revision"],
                })
                assert stale.status_code == 409
                adopted = client.put(path + "/draft", json={
                    "exercise_revision": 2, "manifest": saved["manifest"], "revision": saved["revision"],
                }).raise_for_status().json()
                second = client.post(path + "/check", json={
                    "exercise_revision": 2, "draft_revision": adopted["revision"],
                }).raise_for_status().json()
                assert second["id"] != first["id"] and second["exercise_revision"] == 2
            else:
                assert history == {first["id"], second["id"]}
                assert client.get("/v1/exercise-results/" + second["id"]).raise_for_status().json() == second
    print("Installed the ConfigMap exercise and reopened both tasks’ saved drafts and original results across API restarts.")


def save_pack_two_practice(client):
    """Save both a reviewed attempt and a partially answered attempt before publication."""
    def answer_one(lesson_id, key):
        attempt = start_attempt(client, lesson_id, key)
        assert attempt["pack_revision"] == 2
        question = attempt["questions"][0]
        path = f"/v1/attempts/{attempt['id']}"
        client.put(path + "/responses/" + question["id"], json={
            "revision": attempt["revision"], "option_id": question["options"][0]["id"],
        }).raise_for_status()
        return path

    closed = answer_one("cka-deployments", "revision-two-reviewed")
    result = client.post(closed + "/submit", json={}).raise_for_status().json()
    plan = client.get("/v1/study-plan").raise_for_status().json()["plan"]
    updated = client.post("/v1/study-plan/reviews", json={
        "attempt_id": result["id"], "revision": plan["revision"],
        "scheduled_date": (date.today() + timedelta(days=21)).isoformat(),
    }).raise_for_status().json()["plan"]
    assert any(entry["source_attempt_id"] == result["id"] for entry in updated["entries"])
    return answer_one("cka-rbac", "revision-two-unfinished")


def saved_account_work(client, active_path):
    def read(path):
        return client.get(path).raise_for_status().json()

    history = read("/v1/practice-history")
    plan = read("/v1/study-plan")["plan"]
    # Warnings are recalculated from the current catalog, while plan entries are saved.
    plan.pop("warnings")
    review_ids = {entry["source_attempt_id"] for entry in plan["entries"] if entry["source_attempt_id"]}
    history_ids = {attempt["id"] for attempt in history["attempts"]}
    assert review_ids and review_ids <= history_ids
    work = {"plan": plan, "history": history, active_path: saved_fields(read(active_path))}
    for attempt_id in history_ids:
        path = "/v1/attempts/" + attempt_id
        work[path] = saved_fields(read(path))
    for exercise_id in (EXERCISE_ID, CONFIGMAP_ID, "cka-secret-deployment"):
        path = "/v1/exercises/" + exercise_id
        workspace = read(path)
        assert workspace["draft"] and workspace["results"]
        work[path] = workspace
        for row in workspace["results"]:
            result_path = "/v1/exercise-results/" + row["id"]
            work[result_path] = read(result_path)
            assert work[result_path]["label"] == "manifest checked"
    return work


def configuration_counts(client, revision):
    objective_map = client.get("/v1/objectives").raise_for_status().json()
    assert objective_map["pack_revision"] == revision
    objective = next(row for domain in objective_map["domains"] for row in domain["objectives"]
                     if row["id"] == "workloads-02")
    return objective["lesson_count"], objective["question_count"], objective["exercise_count"]


def verify_service_case_install(exercise_dir, env, sessions):
    """Install the case, preserve existing sessions and reopen its scoped repair."""
    install_shipped_exercise(exercise_dir, SERVICE_CASE_ID)
    path = "/v1/exercises/" + SERVICE_CASE_ID
    with running_api(env) as client:
        authenticate(client)
        workspace = client.get(path).raise_for_status().json()
        assert workspace["exercise"]["objective_id"] == "troubleshooting-05"
        case = workspace["case"]
        assert case["fixture_revision"] == 1 and not case["inspected"] and not case["hints"]
        revision = workspace["exercise"]["revision"]
        client.post(path + "/inspect", json={"exercise_revision": revision, "evidence_id": "pods"}).raise_for_status()
        draft = client.put(path + "/draft", json={"exercise_revision": revision, "revision": 0,
                           "manifest": case["starter_manifest"], "diagnosis": "selector"}).raise_for_status().json()
        miss = client.post(path + "/check", json={"exercise_revision": revision,
                           "draft_revision": draft["revision"]}).raise_for_status().json()
        assert miss["case"]["outcome"] == "miss" and miss["label"] == "manifest checked"
        client.post(path + "/hint", json={"exercise_revision": revision, "result_id": miss["id"]}).raise_for_status()
        saved = client.get(path).raise_for_status().json()
        assert saved["case"]["hints"][0]["result_id"] == miss["id"]
        scope = {"scope": "troubleshooting-05"}
        coached = client.post("/v1/coach/start", json=scope).raise_for_status().json()["session"]
        assert (coached["scope"], coached["action"], coached["target_id"]) == (scope["scope"], "repair", SERVICE_CASE_ID)
        assert any(row["result_id"] == miss["id"] for row in coached["evidence"])
    with running_api(env) as client:
        authenticate(client)
        assert client.get(path).raise_for_status().json() == saved
        assert client.get("/v1/exercise-results/" + miss["id"]).raise_for_status().json() == miss
        resumed = client.get("/v1/coach", params={"session_id": coached["id"]}).raise_for_status().json()["session"]
        assert resumed == coached
        for scope, prior in sessions.items():
            current = client.post("/v1/coach/start", json={"scope": scope}).raise_for_status().json()["session"]
            for field in ("id", "scope", "objective_id", "action", "target_id", "reason", "evidence"):
                assert current[field] == prior[field], field
    print("Installed the Service case on pack 3. Its scoped coach, exact draft, result and hint reopened after restart, alongside the two prior saved activities.")
    verify_service_review_install(exercise_dir, env, saved, miss)


def verify_service_review_install(exercise_dir, env, original, miss):
    """Upgrade an in-progress investigation, then reopen the review-specific draft and results."""
    template = "cka-service-worker-routing-followup"
    original_path = "/v1/exercises/" + SERVICE_CASE_ID
    reviews = "/v1/coach/followups"
    results = "/v1/exercise-results/"
    with running_api(env) as client:
        authenticate(client)
        prior_reviews = client.get(reviews).raise_for_status().json()["reviews"]
        prior_plan = client.get("/v1/study-plan").raise_for_status().json()

    install_shipped_exercise(exercise_dir, template)
    with running_api(env) as client:
        authenticate(client)
        assert client.get(original_path).raise_for_status().json() == original
        assert client.get(reviews).raise_for_status().json()["reviews"] == prior_reviews
        assert client.get("/v1/exercises/" + template).status_code == 404
        task_revision = original["exercise"]["revision"]
        repaired_service = yaml.safe_load(original["draft"]["manifest"])
        repaired_service["spec"]["selector"] = {"tier": "api"}
        draft = client.put(original_path + "/draft", json={"exercise_revision": task_revision,
                           "revision": original["draft"]["revision"], "diagnosis": "selector",
                           "manifest": json.dumps(repaired_service)}).raise_for_status().json()
        repaired = client.post(original_path + "/check", json={"exercise_revision": task_revision,
                               "draft_revision": draft["revision"]}).raise_for_status().json()
        assert repaired["case"]["outcome"] == "hinted_repair"
        review_path = reviews + "/" + repaired["id"]
        offer = client.get(review_path).raise_for_status().json()
        assert offer["objective_id"] == "troubleshooting-05" and offer["status"] == "offered"
        accepted = client.post(review_path, json={"command": "accept", "revision": offer["revision"],
                               "scheduled_date": str(date.today())}).raise_for_status().json()
        path = "/v1/exercises/" + accepted["exercise_id"]
        workspace = client.get(path).raise_for_status().json()
        assert workspace["draft"] is None and workspace["results"] == []
        revision = workspace["exercise"]["revision"]
        client.post(path + "/inspect", json={"exercise_revision": revision, "evidence_id": "pods"}).raise_for_status()
        broad = client.put(path + "/draft", json={"exercise_revision": revision, "revision": 0,
                           "manifest": workspace["case"]["starter_manifest"], "diagnosis": "selector"}).raise_for_status().json()
        delayed_miss = client.post(path + "/check", json={"exercise_revision": revision,
                                   "draft_revision": broad["revision"]}).raise_for_status().json()
        assert delayed_miss["case"]["outcome"] == "miss" and delayed_miss["score"] == 3
        client.post(path + "/hint", json={"exercise_revision": revision, "result_id": delayed_miss["id"]}).raise_for_status()
        fixed = yaml.safe_load(broad["manifest"])
        fixed["spec"]["selector"] = {"component": "http"}
        saved = client.put(path + "/draft", json={"exercise_revision": revision, "revision": broad["revision"],
                           "manifest": json.dumps(fixed), "diagnosis": "selector"}).raise_for_status().json()
        paused = client.get(path).raise_for_status().json()
        pending = client.get(review_path).raise_for_status().json()

    with running_api(env) as client:
        authenticate(client)
        assert client.get(path).raise_for_status().json() == paused
        assert client.get(review_path).raise_for_status().json() == pending
        assert client.get(results + delayed_miss["id"]).raise_for_status().json() == delayed_miss
        passed = client.post(path + "/check", json={"exercise_revision": revision,
                             "draft_revision": saved["revision"]}).raise_for_status().json()
        complete = client.get(review_path).raise_for_status().json()
        assert passed["case"]["outcome"] == complete["outcome"] == "hinted_repair"
        assert complete["first_result_id"] == delayed_miss["id"] and complete["last_result_id"] == passed["id"]
        assert client.get("/v1/study-plan").raise_for_status().json() == prior_plan
        for expected in [miss, repaired, delayed_miss, passed]:
            assert client.get(results + expected["id"]).raise_for_status().json() == expected
        for review in prior_reviews:
            assert client.get(reviews + "/" + review["id"]).raise_for_status().json() == review
    print("Installed the worker-routing review. Reopened its exact pending draft, hint and missed result after restart, then checked the hinted repair with the original results and dates preserved.")


def verify_outage_revision(directory, env):
    """Publish a disposable case revision while its original run is paused."""
    base = "/v1/checkpoints/outage"
    with running_api(env) as client:
        authenticate(client)
        prior = {p: client.get(p).raise_for_status().json() for p in
                 ("/v1/study-plan", "/v1/coach/followups", "/v1/coach?scope=dashboard")}
        run = client.post(base + "/start", json={}).raise_for_status().json()
        path = base + "/" + run["id"]
        seen = client.post(path + "/inspect", json={"snapshot_id": "pods"}).raise_for_status().json()
        draft = {**seen["draft"], "resource": "service", "diagnosis": "readiness", "observation": "port",
                 "manifest": seen["starters"]["service"]}
        saved = client.put(path + "/draft", json=draft).raise_for_status().json()
        miss = client.post(path + "/check", json={"draft_revision": saved["draft"]["revision"]}).raise_for_status().json()
        assert miss["outcome"] == "miss" and miss["recommendation"]
        helped = client.post(path + "/hint", json={"result_id": miss["id"]}).raise_for_status().json()
        edited = {**helped["draft"], "manifest": "# local unfinished edit\n" + draft["manifest"]}
        paused = client.put(path + "/draft", json=edited).raise_for_status().json()

        # An existing session keeps its chosen activity. Only its alternative changes.
        coach_path = "/v1/coach?scope=dashboard"
        held = prior[coach_path]["session"]
        current = client.get(coach_path).raise_for_status().json()["session"]
        for key in ("id", "scope", "objective_id", "action", "target_id", "reason", "evidence"):
            assert current[key] == held[key], key
        alternative = current["activity_candidate"]
        assert alternative["target_id"] == run["id"] and alternative["action"] == "checkpoint"
        proof = alternative["evidence"][0]
        assert (proof["result_id"], proof["finding"], proof["snapshot_id"]) == (miss["id"], "diagnosis", "endpointslice")
        prior[coach_path] = {"session": current}
        scoped_path = "/v1/coach?scope=troubleshooting-05"
        scoped = client.get(scoped_path).raise_for_status().json()["session"]
        switched = client.post("/v1/coach/session", json={
            "session_id": scoped["id"], "revision": scoped["revision"], "command": "switch_activity",
        }).raise_for_status().json()
        assert switched["session"]["action"] == "checkpoint" and switched["session"]["evidence"][0] == proof
        prior[scoped_path] = switched

    # Publish only in the private registry copied into this upgrade test.
    registry = directory / "cloudforge" / "outage_cases"
    case = json.loads((registry / f"{run['case_id']}-v{run['case_revision']}.json").read_text())
    case["revision"] += 1
    case["endpointslice"]["metadata"]["name"] += "-rev2"
    name = f"{case['id']}-v{case['revision']}.json"
    raw = json.dumps(case, indent=2).encode()
    (registry / name).write_bytes(raw)
    index_file = registry / "index.json"
    index = json.loads(index_file.read_text())
    index["revisions"].append({"file": name, "sha256": hashlib.sha256(raw).hexdigest()})
    index_file.write_text(json.dumps(index))

    with running_api(env) as client:
        authenticate(client)
        assert client.post(base + "/start", json={}).raise_for_status().json() == paused
        assert client.get(path + "/results/" + miss["id"]).raise_for_status().json() == miss
        for route, expected in prior.items():
            assert client.get(route).raise_for_status().json() == expected
    print("Outage revision update verified across API restart. Original run, edited draft, hint, frozen result, held dashboard activity, scoped checkpoint handoff, reviews and plan matched.")


def verify(directory):
    # Recreate the checkout layout so content validation reads the same reviewed client fixture.
    for folder in ("base", "reporting"):
        shutil.copytree(ROOT / "labs/cka-local" / folder, directory / "labs/cka-local" / folder)
    directory = directory / "services/api"
    directory.mkdir(parents=True)
    # Each invocation owns a fresh package registry and a fresh database.
    shutil.copytree(SOURCE, directory / "cloudforge", ignore=shutil.ignore_patterns("content_packs", "exercises", "__pycache__"))
    # Start with the real revision-1 file and its published digest, even after
    # later exercises or revisions have shipped in the source installation.
    exercise_dir = directory / "cloudforge" / "exercises"
    exercise_dir.mkdir()
    shutil.copytree(SOURCE / "exercises" / "connection-snapshots", exercise_dir / "connection-snapshots")
    install_shipped_exercise(exercise_dir, EXERCISE_ID)
    env = {**os.environ, "PYTHONPATH": str(directory), "CLOUDFORGE_DATABASE_URL": f"sqlite:///{directory}/progress.sqlite3"}

    def cli(*args):
        subprocess.run([sys.executable, "-m", "cloudforge", *args], cwd=directory, env=env, check=True)

    def publish(revision):
        cli("publish-content", str(SOURCE / "content_packs" / f"cka-starter-v{revision}.json"))

    publish(1)
    cli("init-db")
    today = date.today()
    with running_api(env) as client:
        authenticate(client, first_visit=True)
        assert network_policy_coverage(client, 1)["coverage"] == "gap"
        plan = client.put("/v1/study-plan", json={"weekly_minutes": 60, "start_date": today.isoformat(), "revision": None}).raise_for_status().json()["plan"]
        assert len(plan["entries"]) == 6
        frozen = start_attempt(client, "cka-storage", "original")
        assert frozen["pack_revision"] == 1 and all(q["item_id"] and q["item_revision"] for q in frozen["questions"])
        url = "/v1/attempts/" + frozen["id"]
        first = frozen["questions"][0]
        client.put(url + "/responses/" + first["id"], json={"revision": frozen["revision"], "option_id": first["options"][0]["id"]}).raise_for_status()
        result = client.post(url + "/submit", json={}).raise_for_status().json()
        active = start_attempt(client, "cka-contexts", "in-progress")
        review_plan = client.post("/v1/study-plan/reviews", json={
            "attempt_id": result["id"], "revision": plan["revision"], "scheduled_date": (today + timedelta(days=14)).isoformat(),
        }).raise_for_status().json()["plan"]
        history = client.get("/v1/practice-history").raise_for_status().json()
        client.post("/v1/auth/logout", json={}).raise_for_status()

    publish(2)
    cli("validate-content")
    for _ in range(2):
        with running_api(env) as client:
            authenticate(client)
            policy = network_policy_coverage(client, 2)
            assert (policy["lesson_count"], policy["question_count"]) == (1, 5)
            current = client.get("/v1/study-plan").raise_for_status().json()["plan"]
            assert {k: v for k, v in current.items() if k != "warnings"} == {k: v for k, v in review_plan.items() if k != "warnings"}
            assert set(review_plan["warnings"]) <= set(current["warnings"])
            assert any("New lessons" in warning for warning in current["warnings"])
            review = next(entry for entry in current["entries"] if entry["source_attempt_id"])
            assert review["source_attempt_id"] == result["id"]
            archived = client.get("/v1/attempts/" + review["source_attempt_id"]).raise_for_status().json()
            assert saved_fields(archived) == saved_fields(result)
            resumed = client.get("/v1/attempts/" + active["id"]).raise_for_status().json()
            assert saved_fields(resumed) == saved_fields(active)
            assert client.get("/v1/practice-history").raise_for_status().json() == history
            new = start_attempt(client, "cka-network-policy", "new-pack")
            assert new["pack_revision"] == 2
            client.post("/v1/auth/logout", json={}).raise_for_status()
    verify_exercise_update(directory, env)
    print("Pack 1 → 2 verified across two new API processes. Saved result, active attempt, history and scheduled review matched.")

    with running_api(env) as client:
        authenticate(client)
        assert configuration_counts(client, 2) == (0, 0, 2)
        active_path = save_pack_two_practice(client)
        before = saved_account_work(client, active_path)
    install_shipped_exercise(exercise_dir, "cka-secret-deployment-transfer")
    install_shipped_exercise(exercise_dir, "cka-secret-deployment-followup")
    publish(3)
    cli("validate-content")
    sessions = {}
    for restart in range(2):
        if restart == 1:
            # Add the delayed policy task to a pack-3 installation with existing coach state.
            install_shipped_exercise(exercise_dir, "cka-network-policy-followup")
            cli("validate-content")
        with running_api(env) as client:
            authenticate(client)
            assert configuration_counts(client, 3) == (1, 5, 2)
            assert network_policy_coverage(client, 3)["exercise_count"] == 1
            assert client.get("/v1/exercises/cka-network-policy-followup").status_code == 404
            for scope in ("dashboard", "networking-02"):
                session = client.post("/v1/coach/start", json={"scope": scope}).raise_for_status().json()["session"]
                if scope in sessions:
                    assert session == sessions[scope]
                else:
                    assert session["scope"] == scope and session["reason"]
                    sessions[scope] = session
            dashboard = sessions["dashboard"]
            assert dashboard["objective_id"] == "workloads-02" and dashboard["action"] == "repair"
            assert dashboard["target_id"] in (CONFIGMAP_ID, "cka-secret-deployment")
            policy = sessions["networking-02"]
            assert policy["objective_id"] == "networking-02" and policy["id"] != dashboard["id"]
            assert saved_account_work(client, active_path) == before
    print("Pack 2 → 3 verified across two API restarts. Both coach scopes, prior attempts, review entries, all three drafts and checked results matched.")
    verify_service_case_install(exercise_dir, env, sessions)
    verify_outage_revision(directory, env)

    with running_api(env) as client:
        authenticate(client)
        prior_work = saved_account_work(client, active_path)
    publish(4)
    cli("validate-content")
    for _ in range(2):
        with running_api(env) as client:
            authenticate(client)
            objectives = client.get("/v1/objectives").raise_for_status().json()
            assert objectives["pack_revision"] == 4
            rows = [row for domain in objectives["domains"] for row in domain["objectives"]]
            assert len(rows) == 27 and all(row["lesson_count"] and row["question_count"] for row in rows)
            assert saved_account_work(client, active_path) == prior_work
    print("Pack 3 → 4 reopened 27 directly covered objectives, prior attempts, original exercise results, drafts and unchanged study-plan entries across two API starts.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cloudforge-content-upgrade-") as temp:
        verify(Path(temp))
