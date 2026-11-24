"""Real PostgreSQL compatibility check. Use an empty disposable *_test database only."""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services/api"))
from cloudforge.database import initialize
from cloudforge.main import create_app
from cloudforge.models import Attempt, User

URL = os.getenv("CLOUDFORGE_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="Set an empty disposable CLOUDFORGE_TEST_POSTGRES_URL")
ORIGIN = "http://127.0.0.1:3001"


def test_postgresql_persistence_scoring_concurrency_and_expiry():
    assert make_url(URL).database.endswith("_test"), "Only disposable *_test databases are allowed"
    app = create_app(URL, {ORIGIN})
    initialize(app.state.engine)
    with Session(app.state.engine) as db:
        assert db.scalar(select(User.id).limit(1)) is None, "Test DB must be empty; no data will be deleted"
    with TestClient(app) as client:
        initial = client.get("/v1/auth/session").json()
        headers = {"Origin": ORIGIN, "X-CSRF-Token": initial["csrf_token"]}
        account = client.post("/v1/auth/setup", headers=headers, json={
            "email": "pg-owner@cloudforge.test", "password": "Postgres-test-fixture-2026!", "display_name": "Postgres test",
        })
        assert account.status_code == 200, account.text
        headers["X-CSRF-Token"] = account.json()["csrf_token"]
        cookie = client.cookies.get("cf_session")
        assert client.put("/v1/lesson/completion", headers=headers, json={"completed": True}).status_code == 200
        attempt = client.post("/v1/attempts", headers={**headers, "Idempotency-Key": "postgres-1"}, json={}).json()
        assert attempt["score"] is None and attempt["review"] is None
        with Session(app.state.engine) as db:
            snapshot = db.get(Attempt, attempt["id"]).snapshot
        for item in snapshot:
            response = client.put(f'/v1/attempts/{attempt["id"]}/responses/{item["id"]}', headers=headers,
                json={"option_id": item["correct_option_id"], "revision": attempt["revision"]})
            assert response.status_code == 200, response.text
            attempt = response.json()
        def submit(_):
            with TestClient(app) as concurrent_client:
                return concurrent_client.post(f'/v1/attempts/{attempt["id"]}/submit',
                    headers={**headers, "Cookie": f"cf_session={cookie}"}, json={})
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, [1, 2]))
        assert [r.status_code for r in results] == [200, 200]
        assert [r.json()["score"] for r in results] == [5, 5]
        assert results[0].json()["revision"] == results[1].json()["revision"]
        restarted = create_app(URL, {ORIGIN})
        with TestClient(restarted) as fresh:
            saved = fresh.get("/v1/progress", headers={"Cookie": f"cf_session={cookie}"}).json()
            assert saved["lesson_completed"] and saved["best_score"] == 5 and saved["attempt_count"] == 1
        restarted.state.engine.dispose()
        expired = client.post("/v1/attempts", headers={**headers, "Idempotency-Key": "postgres-2"}, json={}).json()
        with Session(app.state.engine) as db:
            db.get(Attempt, expired["id"]).deadline_at = 1
            db.commit()
        late = client.put(f'/v1/attempts/{expired["id"]}/responses/{expired["questions"][0]["id"]}',
            headers=headers, json={"option_id": expired["questions"][0]["options"][0]["id"], "revision": expired["revision"]})
        assert late.status_code == 409
        with Session(app.state.engine) as db:
            record = db.get(Attempt, expired["id"])
            assert record.status == "expired" and record.score == 0 and record.responses == {}
    app.state.engine.dispose()
