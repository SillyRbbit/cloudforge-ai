"""Portable plans store dates independently and preserve the legacy CKA plan."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from cloudforge.database import write_session
from cloudforge.models import Enrollment, StudyPlan, User
from cloudforge.package_store import PackageStore
from test_package_store import EDITION, POLICY, approve, bundle, write_bundle


def test_dates_are_scoped_and_compare_and_swap(app, client, tmp_path, monkeypatch):
    registry = PackageStore(tmp_path / "registry.sqlite3", POLICY)
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(registry.path))
    paths = []
    with write_session(app.state.engine) as db:
        owner = db.scalar(select(User.id))
        for ident in ("north", "south"):
            descriptor, blobs = bundle()
            manifest = descriptor["manifest"]
            manifest["certification_id"] = ident
            stage = registry.stage(write_bundle(tmp_path / ident, (descriptor, blobs)))
            approve(registry, stage)
            eid = str(uuid4())
            db.add(Enrollment(id=eid, owner_id=owner, vendor_id=EDITION[0], certification_id=ident,
                              exam_version=EDITION[2], package_revision=1))
            paths.append(f"/v1/enrollments/{eid}/study-plan")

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
