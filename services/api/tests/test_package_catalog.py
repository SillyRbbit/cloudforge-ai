"""Public release metadata against a disposable operator registry and an existing learner session."""
import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from cloudforge import content_registry as cka
from cloudforge.package_store import PackageStore
from test_package_validation import POLICY, bundle, encode


URL = "/v1/certifications/releases"


def test_cka_metadata_requires_owner_and_does_not_create_a_registry_or_write(app, client, tmp_path, monkeypatch):
    path = tmp_path / "absent.sqlite3"
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(path))
    with TestClient(app) as guest:
        assert guest.get(URL).status_code == 401
    statements = []
    def remember(conn, cursor, statement, parameters, context, many):
        statements.append(statement)
    event.listen(app.state.engine, "before_cursor_execute", remember)
    try:
        response = client.get(URL)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        value = response.json()
        assert [r["package_revision"] for r in value["releases"]] == [1, 2, 3, 4]
        assert value["active"] == [{**value["releases"][-1], "generation": None}]
        assert not path.exists()
        assert all(sql.strip().upper().startswith("SELECT") for sql in statements)
    finally:
        event.remove(app.state.engine, "before_cursor_execute", remember)


def test_only_published_safe_metadata_appears_and_activation_is_explicit(client, tmp_path, monkeypatch):
    path = tmp_path / "operator.sqlite3"
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(path))
    descriptor, blobs = bundle()
    source = tmp_path / "bundle"
    (source / "blobs").mkdir(parents=True)
    (source / "descriptor.json").write_bytes(encode(descriptor))
    for digest, raw in blobs.items():
        (source / "blobs" / digest).write_bytes(raw)
    store = PackageStore(path, POLICY)
    stage = store.stage(source)
    result = store.validate(stage)
    for role, person in [("technical", "reviewer-a"), ("editorial", "reviewer-b")]:
        store.review(stage, role, person, "Disposable verification record.", result["digest"])
    assert len(client.get(URL).json()["releases"]) == 4
    published = store.publish(stage)
    response = client.get(URL).json()
    assert response["releases"][-1] == published and len(response["active"]) == 1
    activated = store.activate("training", "skills", "2026.1", 1, 0)
    assert client.get(URL).json()["active"][-1] == activated
    assert set(published) == {"vendor_id", "certification_id", "exam_version", "package_revision",
                              "title", "curriculum_revision", "digest"}
    assert all(s not in json.dumps(response) for s in ("correct_option_id", "rationale", "reviewer-a", "private_grading_sha256"))


def test_archived_cka_manifest_content_cannot_drift(monkeypatch, tmp_path):
    tampered = tmp_path / "edited.json"
    original = cka.CURRICULUM_PATH.read_bytes()
    tampered.write_bytes(original + b" ")
    monkeypatch.setitem(cka.CKA_CURRICULA, cka.CKA_EDITION, (tampered, hashlib.sha256(original).hexdigest()))
    with pytest.raises(ValueError, match="curriculum digest"):
        cka.load_published()
