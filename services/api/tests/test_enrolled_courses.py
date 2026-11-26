"""Portable courses share local activity IDs and the learner account, while histories remain enrollment-specific."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from cloudforge import main
from cloudforge.database import write_session
from cloudforge.models import Attempt, Enrollment, User
from cloudforge.package_store import PackageStore
from conftest import ORIGIN
from test_package_store import approve, write_bundle
from test_package_validation import POLICY, bundle, store as add_blob


def publish(tmp_path, registry, name, revision=1, *, standalone=False):
    envelope, blobs = bundle()
    manifest = envelope["manifest"]
    manifest.update(certification_id=name, package_revision=revision, title=f"{name} course {revision}")
    intro = manifest["activities"]["intro"]
    lesson = json.loads(blobs.pop(intro["content_sha256"]))
    lesson["title"] = f"{name} lesson {revision}"
    intro.update(content_sha256=add_blob(blobs, lesson), revision=revision)
    if standalone:
        manifest["activities"].pop("intro")
        blobs.pop(intro["content_sha256"])
        manifest["activities"]["check"]["prerequisite_ids"] = []
    approve(registry, registry.stage(write_bundle(tmp_path / f"{name}-{revision}", (envelope, blobs))))


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    registry = PackageStore(tmp_path / "packages.sqlite3", POLICY)
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(registry.path))
    for name in ("north", "south"):
        publish(tmp_path, registry, name)
        registry.activate("training", name, "2026.1", 1, 0)
    return registry


def card(client, name):
    response = client.get("/v1/certifications").raise_for_status().json()
    return next(c for c in response["courses"] if c["certification_id"] == name)


def enroll(client, card):
    fields = ("vendor_id", "certification_id", "exam_version", "package_revision", "generation")
    return client.post("/v1/enrollments", json={k: card[k] for k in fields})


def start(client, url, *, lesson="intro", key="same-key"):
    return client.post(url + "/attempts", json={"lesson_id": lesson}, headers={"Idempotency-Key": key})


def test_two_enrollments_resume_exact_attempts_and_frozen_forms_after_restart(app, client, catalog, tmp_path):
    urls = ["/v1/enrollments/" + enroll(client, card(client, name)).raise_for_status().json()["enrollment_id"]
            for name in ("north", "south")]
    a, b = urls
    assert card(client, "north")["lesson_count"] == 1
    a1 = start(client, a).raise_for_status().json()
    b1 = start(client, b).raise_for_status().json()
    assert a1["id"] != b1["id"] and a1["lesson_id"] == b1["lesson_id"] == "intro"
    assert a1["total"] == b1["total"] == 1
    assert all(s not in json.dumps(a1) for s in ("correct_option_id", "Private fixture rationale", "private_grading"))
    assert start(client, a).json()["id"] == a1["id"]
    url = a + "/attempts/" + a1["id"]
    q = a1["questions"][0]
    option = next(o for o in q["options"] if o["text"] == "4")
    new = client.put(url + "/responses/" + q["id"], json={"option_id": option["id"], "revision": 0}).raise_for_status().json()
    assert new["questions"][0]["selected_option_id"] == option["id"]
    assert client.post(url + "/submit", json={"revision": 0}).status_code == 409
    assert client.put(b + "/attempts/" + a1["id"] + "/responses/" + q["id"], json={"revision": 1, "option_id": None}).status_code == 404
    assert client.get("/v1/attempts/" + a1["id"]).status_code == 404
    with write_session(app.state.engine) as db:
        row = db.get(Attempt, a1["id"])
        assert row.package_revision == 1 and row.snapshot[0]["pack_id"] == "training/north/2026.1"
    client.put(a + "/lessons/intro/completion", json={"completed": True}).raise_for_status()
    publish(tmp_path, catalog, "north", 2)
    catalog.activate("training", "north", "2026.1", 2, 1)
    assert card(client, "north")["package_revision"] == 2
    assert card(client, "north")["enrolled_revision"] == 1
    assert card(client, "north")["title"] == "north course 1"
    restarted = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN})
    try:
        with TestClient(restarted) as viewer:
            viewer.cookies.update(client.cookies)
            viewer.headers.update(client.headers)
            for path, attempt, expected in ((a, a1, True), (b, b1, False)):
                saved = viewer.get(path + "/progress").raise_for_status().json()
                assert saved["lessons"][0]["completed"] == expected
                assert saved["attempts"][0]["deadline_at"] == attempt["deadline_at"]
                assert saved["resume"] == {"kind": "practice", "target_id": attempt["id"], "lesson_id": "intro"}
            assert viewer.get(a + "/lessons/intro").json()["title"] == "north lesson 1"
            closed = viewer.post(url + "/submit", json={"revision": 1}).raise_for_status().json()
            assert closed["score"] == closed["total"] == 1
            assert closed["review"][0]["explanation"] == "Private fixture rationale."
            assert viewer.get(b + "/attempts/" + b1["id"]).json()["questions"][0]["selected_option_id"] is None
            assert viewer.get(url).json()["review"] == closed["review"]
    finally:
        restarted.state.engine.dispose()


def test_stale_default_duplicate_enrollment_csrf_and_owner_filter(app, client, catalog, tmp_path):
    seen = card(client, "north")
    publish(tmp_path, catalog, "north", 2)
    catalog.activate("training", "north", "2026.1", 2, 1)
    assert enroll(client, seen).status_code == 409
    catalog.activate("training", "north", "2026.1", 1, 2)
    assert enroll(client, seen).status_code == 409
    current = card(client, "north")
    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(lambda _: enroll(client, current).raise_for_status().json()["enrollment_id"], range(2)))
    assert ids[0] == ids[1]
    with write_session(app.state.engine) as db:
        owner = db.scalar(select(User))
        peer = User(id="peer", owner_slot=2, display_name="Fixture", email="peer@example.test", password_hash=owner.password_hash)
        db.add(peer)
        db.flush()
        db.add(Enrollment(id="foreign", owner_id=peer.id, vendor_id="training", certification_id="north",
                          exam_version="2026.1", package_revision=1))
    assert client.get("/v1/enrollments/foreign/progress").status_code == 404
    assert client.put("/v1/enrollments/foreign/position", json={"lesson_id": "intro"}).status_code == 404
    with TestClient(app) as anonymous:
        assert anonymous.get("/v1/certifications").status_code == 401
        assert anonymous.get("/v1/enrollments/" + ids[0] + "/progress").status_code == 401
    assert client.post("/v1/enrollments", headers={"X-CSRF-Token": "other"}, json={
        k: current[k] for k in ("vendor_id", "certification_id", "exam_version", "package_revision", "generation")}).status_code == 403


def test_deadline_projection_and_original_closed_grade_read_without_registry(app, client, catalog, monkeypatch):
    url = "/v1/enrollments/" + enroll(client, card(client, "north")).json()["enrollment_id"]
    attempt = start(client, url).raise_for_status().json()
    endpoint = url + "/attempts/" + attempt["id"]
    with write_session(app.state.engine) as db:
        db.get(Attempt, attempt["id"]).deadline_at = 1
    assert client.get(url + "/progress").json()["attempts"][0]["status"] == "expired"
    with write_session(app.state.engine) as db:
        assert db.get(Attempt, attempt["id"]).status == "in_progress"
    assert client.get(endpoint).json()["status"] == "expired"
    q = attempt["questions"][0]
    assert client.put(endpoint + "/responses/" + q["id"], json={"option_id": q["options"][0]["id"], "revision": 0}).status_code == 409
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(catalog.path.with_name("unavailable.sqlite3")))
    result = client.get(endpoint).raise_for_status().json()
    assert result["status"] == "expired" and result["score"] == 0 and result["review"]
    assert client.get(url + "/progress").status_code == 503


def test_question_only_package_and_unrepresentable_revision(client, catalog, tmp_path):
    for name, revision, standalone in (("question", 1, True), ("huge", 2147483648, False)):
        publish(tmp_path, catalog, name, revision, standalone=standalone)
        catalog.activate("training", name, "2026.1", revision, 0)
    huge = card(client, "huge")
    assert huge["unavailable_reason"] and enroll(client, huge).status_code == 409
    question = card(client, "question")
    assert question["lesson_count"] == 0 and question["question_count"] == 1
    url = "/v1/enrollments/" + enroll(client, question).json()["enrollment_id"]
    assert client.get(url + "/progress").json()["lessons"][0]["practice_only"]
    assert client.put(url + "/lessons/_practice/completion", json={"completed": True}).status_code == 422
    assert start(client, url, lesson="_practice").raise_for_status().json()["total"] == 1


def test_reviewed_study_path_orders_entry_and_freezes_closed_remediation(tmp_path, monkeypatch, client):
    registry = PackageStore(tmp_path / "study-path.sqlite3", POLICY)
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(registry.path))
    envelope, blobs = bundle()
    manifest = envelope["manifest"]
    activities = manifest["activities"]
    content = json.loads(blobs[activities["intro"]["content_sha256"]])
    for key, title, prerequisites in (("alpha", "Read a trace", []), ("exam", "Evaluate the receipt", ["alpha"])):
        activities[key] = dict(activities["intro"], prerequisite_ids=prerequisites,
                               content_sha256=add_blob(blobs, dict(content, title=title)))
    manifest["study_path"] = ["alpha", "exam"]
    activities["check"]["prerequisite_ids"] = ["exam", "alpha"]
    approve(registry, registry.stage(write_bundle(tmp_path / "course", (envelope, blobs))))
    registry.activate("training", "skills", "2026.1", 1, 0)
    api = "/v1/enrollments/" + enroll(client, card(client, "skills")).raise_for_status().json()["enrollment_id"]
    progress = client.get(api + "/progress").raise_for_status().json()
    assert progress["study_path"] == ["alpha", "exam"]
    assert [lesson["id"] for lesson in progress["lessons"]] == ["alpha", "exam", "intro"]
    assert progress["resume"]["lesson_id"] == "alpha"
    prior = [{"id": "alpha", "title": "Read a trace"}]
    lesson = client.get(api + "/lessons/exam").raise_for_status().json()
    assert lesson["prerequisites"] == prior
    assert lesson["sources"] == [{"id": "syllabus", "url": "https://docs.example.test/outline/v1",
                                 "revision": "2026-11-01"}]
    active = start(client, api, lesson="exam").raise_for_status().json()
    assert active["review"] is None and "review_lessons" not in json.dumps(active)
    closed = client.post(api + "/attempts/" + active["id"] + "/submit", json={"revision": 0}).raise_for_status().json()
    assert closed["review"][0]["correct"] is False and closed["review"][0]["review_lessons"] == prior
    assert client.get(api + "/attempts/" + active["id"]).json()["review"] == closed["review"]
    assert client.get(api + "/progress").json()["lessons_completed"] == 0
