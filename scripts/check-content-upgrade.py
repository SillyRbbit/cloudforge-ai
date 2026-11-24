"""Publish two real packs and reopen a learner's saved work across API restarts."""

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


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "services/api/cloudforge"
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


def verify(directory):
    # Each invocation owns a fresh package registry and a fresh database.
    shutil.copytree(SOURCE, directory / "cloudforge", ignore=shutil.ignore_patterns("content_packs", "__pycache__"))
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
    print("Pack 1 → 2 verified across two new API processes. Saved result, active attempt, history and scheduled review matched.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cloudforge-content-upgrade-") as temp:
        verify(Path(temp))
