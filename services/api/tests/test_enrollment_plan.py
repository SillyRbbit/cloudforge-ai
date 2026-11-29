"""Portable plans store dates independently and preserve the legacy CKA plan."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from cloudforge import enrolled_courses
from cloudforge.database import write_session
from cloudforge.models import Enrollment, StudyPlan, User
from cloudforge.package_store import PackageStore
from test_package_store import EDITION, POLICY, approve, bundle, write_bundle


@pytest.fixture
def plan_paths(app, client, tmp_path, monkeypatch):
    registry = PackageStore(tmp_path / "registry.sqlite3", POLICY)
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(registry.path))
    paths = []
    with write_session(app.state.engine) as db:
        owner = db.scalar(select(User.id))
        for ident in ("north", "south"):
            descriptor, blobs = bundle()
            manifest = descriptor["manifest"]
            manifest["certification_id"] = ident
            manifest["activities"]["followup"] = {**manifest["activities"]["intro"], "prerequisite_ids": ["intro"]}
            stage = registry.stage(write_bundle(tmp_path / ident, (descriptor, blobs)))
            approve(registry, stage)
            eid = str(uuid4())
            db.add(Enrollment(id=eid, owner_id=owner, vendor_id=EDITION[0], certification_id=ident,
                              exam_version=EDITION[2], package_revision=1))
            paths.append(f"/v1/enrollments/{eid}/study-plan")
    return paths


def test_dates_are_scoped_and_compare_and_swap(app, client, plan_paths):
    with write_session(app.state.engine) as db:
        owner = db.scalar(select(User.id))
    paths = plan_paths
    a, b = paths
    book = {"lesson_id": "intro", "scheduled_date": "2027-01-08", "revision": 0}
    assert client.get(a).json() == {"revision": 0, "entries": []}
    stored = client.put(a, json=book).raise_for_status().json()
    assert stored["revision"] == 1 and stored["entries"][0]["scheduled_date"] == book["scheduled_date"]
    assert client.put(a, json=book).json() == stored
    assert client.get(b).json() == {"revision": 0, "entries": []}
    assert client.put(b, json=dict(book, lesson_id="unknown")).status_code == 404
    assert client.put(b, json=dict(book, scheduled_date="2027-02-31")).status_code == 422
    different = client.put(b, json=dict(book, scheduled_date="2027-02-03")).raise_for_status().json()
    assert different["entries"][0]["id"] != stored["entries"][0]["id"]

    def move(day):
        with TestClient(app, cookies=client.cookies, headers=client.headers) as other:
            return other.put(a, json=dict(book, scheduled_date=day, revision=1)).status_code
    with ThreadPoolExecutor(2) as workers:
        assert sorted(workers.map(move, ("2027-01-10", "2027-01-11"))) == [200, 409]
    assert client.get(a).json()["revision"] == 2 and client.get(b).json() == different
    assert client.put(f"/v1/enrollments/{owner}/study-plan", json=book).status_code == 409
    with write_session(app.state.engine) as db:
        assert db.get(StudyPlan, owner) is None


def test_remove_date_preserves_other_dates_progress_and_attempt(app, client, plan_paths):
    a, b = plan_paths
    base = a.removesuffix("/study-plan")
    intro = {"lesson_id": "intro", "scheduled_date": "2027-01-08", "revision": 0}
    first = client.put(a, json=intro).raise_for_status().json()
    both = client.put(a, json={"lesson_id": "followup", "scheduled_date": "2027-01-09", "revision": 1}).raise_for_status().json()
    other = client.put(b, json=intro).raise_for_status().json()
    client.put(base + "/lessons/intro/completion", json={"completed": True}).raise_for_status()
    attempt = client.post(base + "/attempts", json={"lesson_id": "intro"},
                          headers={"Idempotency-Key": "preserved-practice"}).raise_for_status().json()
    question = attempt["questions"][0]
    saved_attempt = client.put(base + f"/attempts/{attempt['id']}/responses/{question['id']}",
                               json={"option_id": question["options"][0]["id"], "revision": 0}).raise_for_status().json()
    progress = client.get(base + "/progress").raise_for_status().json()

    stale = client.delete(a + "/lessons/intro", params={"revision": 1})
    assert stale.status_code == 409 and stale.json()["code"] == "plan_revision"
    assert client.get(a).json() == both
    removed = client.delete(a + "/lessons/intro", params={"revision": 2}).raise_for_status().json()
    assert removed == {"revision": 3, "entries": [both["entries"][1]]}
    assert client.get(a).json() == removed
    # A retry after removal is already satisfied, even with the old revision.
    assert client.delete(a + "/lessons/intro", params={"revision": 2}).json() == removed
    assert client.get(b).json() == other
    assert client.get(base + "/progress").json() == progress
    read_attempt = client.get(base + f"/attempts/{attempt['id']}").raise_for_status().json()
    assert {k: v for k, v in read_attempt.items() if k != "server_now"} == {
        k: v for k, v in saved_attempt.items() if k != "server_now"}

    empty = client.delete(a + "/lessons/followup", params={"revision": 3}).raise_for_status().json()
    assert empty == {"revision": 4, "entries": []}
    with write_session(app.state.engine) as db:
        plan = db.get(StudyPlan, base.rsplit("/", 1)[1])
        assert plan.revision == 4 and plan.start_date == intro["scheduled_date"] and plan.weekly_minutes == 0
    assert client.put(a, json=intro).status_code == 409
    restored = client.put(a, json={**intro, "revision": 4}).raise_for_status().json()
    assert restored == {"revision": 5, "entries": first["entries"]}


def test_remove_absent_date_does_not_create_plan_or_advance_revision(app, client, plan_paths):
    path = plan_paths[0]
    for revision in (0, 7):
        assert client.delete(path + "/lessons/intro", params={"revision": revision}).json() == {"revision": 0, "entries": []}
    with write_session(app.state.engine) as db:
        assert db.get(StudyPlan, path.split("/")[3]) is None
    saved = client.put(path, json={"lesson_id": "intro", "scheduled_date": "2027-01-08", "revision": 0}).raise_for_status().json()
    assert client.delete(path + "/lessons/followup", params={"revision": 0}).json() == saved
    assert client.get(path).json() == saved


def test_remove_date_validates_scope_revision_auth_and_csrf(app, client, plan_paths):
    path = plan_paths[0]
    saved = client.put(path, json={"lesson_id": "intro", "scheduled_date": "2027-01-08", "revision": 0}).raise_for_status().json()
    endpoint = path + "/lessons/intro"
    for params in ({}, {"revision": -1}, {"revision": "bad"}, {"revision": "true"}, {"revision": "1.5"}):
        assert client.delete(endpoint, params=params).status_code == 422
    for lesson in ("missing", enrolled_courses.COURSE_PRACTICE):
        missing = client.delete(path + "/lessons/" + lesson, params={"revision": 1})
        assert missing.status_code == 404 and missing.json()["code"] == "lesson_not_found"
    for headers in ({"X-CSRF-Token": ""}, {"X-CSRF-Token": "wrong"}, {"Origin": "https://foreign.example"}):
        assert client.delete(endpoint, params={"revision": 1}, headers=headers).status_code == 403
    with TestClient(app, headers={"Origin": client.headers["Origin"]}) as anonymous:
        assert anonymous.delete(endpoint, params={"revision": 1}).status_code == 401
    assert client.delete("/v1/enrollments/missing/study-plan/lessons/intro", params={"revision": 1}).status_code == 404
    with write_session(app.state.engine) as db:
        owner = db.scalar(select(User))
        owner_id = owner.id
        peer = User(id=str(uuid4()), owner_slot=2, display_name="Other owner", email="peer@example.test", password_hash=owner.password_hash)
        db.add(peer)
        db.flush()
        foreign_id = str(uuid4())
        db.add(Enrollment(id=foreign_id, owner_id=peer.id, vendor_id=EDITION[0], certification_id="north",
                          exam_version=EDITION[2], package_revision=1))
        db.flush()
        db.add(StudyPlan(enrollment_id=foreign_id, revision=1, weekly_minutes=0, start_date="2027-01-08", entries=saved["entries"]))
    foreign = client.delete(f"/v1/enrollments/{foreign_id}/study-plan/lessons/intro", params={"revision": 1})
    assert foreign.status_code == 404 and foreign.json()["code"] == "enrollment_not_found"
    native = client.delete(f"/v1/enrollments/{owner_id}/study-plan/lessons/cka-contexts", params={"revision": 1})
    assert native.status_code == 409 and native.json()["code"] == "native_study_plan"
    assert client.get(path).json() == saved
    with write_session(app.state.engine) as db:
        assert db.get(StudyPlan, foreign_id).entries == saved["entries"]
        assert db.get(StudyPlan, foreign_id).revision == 1
        assert db.get(StudyPlan, owner_id) is None


@pytest.mark.parametrize("operation", ["edit_other_lesson", "remove_other_lesson", "duplicate_remove"])
def test_concurrent_removal_and_existing_plan_changes(app, client, plan_paths, operation):
    path = plan_paths[0]
    client.put(path, json={"lesson_id": "intro", "scheduled_date": "2027-01-08", "revision": 0}).raise_for_status()
    client.put(path, json={"lesson_id": "followup", "scheduled_date": "2027-01-09", "revision": 1}).raise_for_status()
    barrier = Barrier(2)

    def change(index):
        with TestClient(app, cookies=client.cookies, headers=client.headers) as other:
            barrier.wait(timeout=10)
            if index == 0 or operation == "duplicate_remove":
                return other.delete(path + "/lessons/intro", params={"revision": 2})
            if operation == "remove_other_lesson":
                return other.delete(path + "/lessons/followup", params={"revision": 2})
            return other.put(path, json={"lesson_id": "followup", "scheduled_date": "2027-01-10", "revision": 2})

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(change, (0, 1)))
    assert sorted(r.status_code for r in results) == ([200, 200] if operation == "duplicate_remove" else [200, 409])
    saved = client.get(path).raise_for_status().json()
    assert saved["revision"] == 3
    for result in results:
        if result.status_code == 200:
            assert result.json() == saved
        else:
            assert result.json()["code"] == "plan_revision"
    dates = {entry["lesson_id"]: entry["scheduled_date"] for entry in saved["entries"]}
    if results[0].status_code == 200:
        assert dates == {"followup": "2027-01-09"}
    elif operation == "remove_other_lesson":
        assert dates == {"intro": "2027-01-08"}
    else:
        assert dates == {"intro": "2027-01-08", "followup": "2027-01-10"}


@pytest.mark.parametrize("remove_first", [False, True])
def test_first_plan_creation_serializes_across_different_lessons(app, client, plan_paths, remove_first):
    path = plan_paths[0]
    barrier = Barrier(2)

    def change(index):
        with TestClient(app, cookies=client.cookies, headers=client.headers) as other:
            barrier.wait(timeout=10)
            if index == 0 and remove_first:
                return other.delete(path + "/lessons/intro", params={"revision": 0})
            return other.put(path, json={"lesson_id": ("intro", "followup")[index],
                                         "scheduled_date": "2027-01-08", "revision": 0})

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(change, (0, 1)))
    assert sorted(r.status_code for r in results) == ([200, 200] if remove_first else [200, 409])
    saved = client.get(path).raise_for_status().json()
    assert saved["revision"] == 1 and len(saved["entries"]) == 1
    winner = 1 if remove_first or results[1].status_code == 200 else 0
    assert saved["entries"][0]["lesson_id"] == ("intro", "followup")[winner]
    assert results[winner].json() == saved
    if not remove_first:
        assert results[1 - winner].json()["code"] == "plan_revision"
        retry = client.put(path, json={"lesson_id": ("intro", "followup")[1 - winner],
                                       "scheduled_date": "2027-01-09", "revision": 1}).raise_for_status().json()
        assert retry["revision"] == 2 and {e["lesson_id"] for e in retry["entries"]} == {"intro", "followup"}
    with write_session(app.state.engine) as db:
        assert db.scalar(select(func.count()).select_from(StudyPlan).where(StudyPlan.enrollment_id == path.split("/")[3])) == 1
