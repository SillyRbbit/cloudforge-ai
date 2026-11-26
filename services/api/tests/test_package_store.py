"""A disposable private catalog, independent operator assertions and synthetic reviewed inputs."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
import sqlite3

import pytest

from cloudforge import package_store
from cloudforge.package_store import PackageStore, read_catalog
from test_package_validation import POLICY, bundle, encode, store as add_blob


EDITION = ("training", "skills", "2026.1")


def write_bundle(directory, data=None):
    envelope, blobs = data or bundle()
    directory.mkdir()
    blob_path = directory / "blobs"
    blob_path.mkdir()
    (directory / "descriptor.json").write_bytes(encode(envelope))
    for key, contents in blobs.items():
        (blob_path / key).write_bytes(contents)
    return directory


def approve(registry, stage):
    digest = registry.validate(stage)["digest"]
    for role in ("technical", "editorial"):
        registry.review(stage, role, f"reviewer-{role}", "Checked the synthetic fixture.", digest)
    return registry.publish(stage)


@pytest.fixture
def registry(tmp_path):
    return PackageStore(tmp_path / "private" / "packages.sqlite3", POLICY)


def test_unpublished_records_and_review_evidence_remain_private(tmp_path, registry):
    assert read_catalog(registry.path) == {"active": [], "releases": []}
    assert not registry.path.parent.exists()
    source = write_bundle(tmp_path / "bundle")
    key = registry.stage(source)
    assert registry.stage(source) == key
    digest = registry.validate(key)["digest"]
    assert os.stat(registry.path).st_mode & 0o077 == 0
    assert registry.list_releases() == []
    with pytest.raises(ValueError, match="reviews"):
        registry.publish(key)
    with pytest.raises(ValueError, match="digest"):
        registry.review(key, "technical", "Alice", "Checked fixtures.", "0" * 64)
    review = registry.review(key, "technical", "Alice", "Checked fixtures.", digest)
    assert registry.review(key, "technical", "ALICE", "Checked fixtures.", digest) == review
    with pytest.raises(ValueError, match="distinct"):
        registry.review(key, "editorial", " alice ", "Checked language.", digest)
    registry.review(key, "editorial", "Bob", "Checked language.", digest)
    published = registry.publish(key)
    assert registry.publish(key) == published
    assert registry.list_releases() == [published] and registry.list_active() == []
    registry.activate(*EDITION, 1, 0)
    reopened = PackageStore(registry.path, {})
    assert reopened.get(*EDITION, 1) == published
    question = reopened.read_public_activity(*EDITION, 1, "check")
    assert set(question["content"]) == {"prompt", "options"}
    public = json.dumps([read_catalog(registry.path), question]).lower()
    assert all(private not in public for private in ("private fixture rationale", "correct_option_id", "reviewer", "alice", "bob"))
    with pytest.raises(KeyError):
        reopened.read_public_activity(*EDITION, 1, "missing")


def test_immutable_release_curriculum_and_activity_revisions(tmp_path, registry):
    approve(registry, registry.stage(write_bundle(tmp_path / "v1")))
    for version, change, reason in (
            (1, lambda m: m.update(title="changed"), "release identity"),
            (2, lambda m: m["curriculum"]["domains"]["sample"].update(title="changed"), "curriculum revision"),
            (2, lambda m: m["activities"]["intro"].update(mapping_note="changed"), "activity revision")):
        envelope, blobs = bundle()
        envelope["manifest"]["package_revision"] = version
        change(envelope["manifest"])
        stage = registry.stage(write_bundle(tmp_path / reason, (envelope, blobs)))
        with pytest.raises(ValueError, match=reason):
            approve(registry, stage)
    assert len(registry.list_releases()) == 1

    envelope, blobs = bundle()
    m = envelope["manifest"]
    m["package_revision"] = 2
    m["curriculum"]["revision"] = "updated"
    m["curriculum"]["domains"]["sample"]["title"] = "Updated"
    intro = m["activities"]["intro"]
    lesson = json.loads(blobs.pop(intro["content_sha256"]))
    lesson["title"] = "Revised reading"
    intro.update(revision=2, content_sha256=add_blob(blobs, lesson))
    approve(registry, registry.stage(write_bundle(tmp_path / "v2", (envelope, blobs))))
    assert registry.get(*EDITION, 1)["curriculum_revision"] == "1"
    assert registry.get(*EDITION, 2)["curriculum_revision"] == "updated"
    assert registry.read_public_activity(*EDITION, 1, "intro")["content"]["title"] == "Reading"
    assert registry.read_public_activity(*EDITION, 2, "intro")["content"]["title"] == "Revised reading"
    assert registry.activate(*EDITION, 1, 0)["generation"] == 1
    assert registry.activate(*EDITION, 2, 1)["generation"] == 2
    assert registry.activate(*EDITION, 1, 2)["generation"] == 3
    with pytest.raises(ValueError, match="Stale"):
        registry.activate(*EDITION, 2, 1)
    assert registry.activate(*EDITION, 1, 3)["generation"] == 3


def test_mid_publication_failure_rolls_back_registration_and_can_retry(tmp_path, registry, monkeypatch):
    source = registry.stage(write_bundle(tmp_path / "bundle"))
    bindings = package_store._bindings
    def simulate_interrupt(manifest):
        yield next(iter(bindings(manifest)))
        raise RuntimeError("injected interruption")
    with monkeypatch.context() as patch:
        patch.setattr(package_store, "_bindings", simulate_interrupt)
        with pytest.raises(RuntimeError, match="interruption"):
            approve(registry, source)
    assert not registry.list_releases() and not registry.list_active()
    with closing(sqlite3.connect(registry.path)) as db:
        assert db.execute("SELECT count(*) FROM version_bindings").fetchone()[0] == 0
    assert registry.publish(source) == registry.get(*EDITION, 1)


def test_concurrent_staging_publication_and_activation(tmp_path, registry):
    source = write_bundle(tmp_path / "bundle")
    with ThreadPoolExecutor(4) as pool:
        ids = list(pool.map(registry.stage, [source] * 4))
        assert len(set(ids)) == 1
        stage = ids[0]
        digest = registry.validate(stage)["digest"]
        for role in ("technical", "editorial"):
            registry.review(stage, role, role, "Review recorded", digest)
        results = list(pool.map(registry.publish, [stage] * 4))
        assert all(r == results[0] for r in results)
        def activate_once(_):
            try:
                registry.activate(*EDITION, 1, 0)
                return "activated"
            except ValueError as exc:
                assert "Stale" in str(exc)
                return "stale"
        assert sorted(pool.map(activate_once, range(2))) == ["activated", "stale"]
    assert registry.list_active() == [{**results[0], "generation": 1}]


def test_changed_policy_needs_new_reviews_and_publication_rechecks_bytes(tmp_path, registry):
    key = registry.stage(write_bundle(tmp_path / "bundle"))
    pub = approve(registry, key)
    updated = PackageStore(registry.path, {"training": ["docs.example.test", "second.example.test"]})
    with pytest.raises(ValueError, match="reviews"):
        updated.activate(*EDITION, 1, 0)
    assert approve(updated, key) == pub
    assert updated.activate(*EDITION, 1, 0)["generation"] == 1
    with closing(sqlite3.connect(registry.path)) as db:
        db.execute("UPDATE staged_blobs SET payload=? WHERE stage=?", (b"substituted", key))
        db.commit()
    with pytest.raises(ValueError, match="changed"):
        registry.publish(key)
    with pytest.raises(ValueError, match="changed"):
        registry.read_public_activity(*EDITION, 1, "intro")


@pytest.mark.parametrize("fault", ["root-link", "symlink-file", "symlink-dir", "hardlink", "extra", "executable",
                                   "fifo", "bad-digest", "directory-as-blob"])
def test_bundle_reader_rejects_unsafe_inputs(tmp_path, registry, fault):
    path = write_bundle(tmp_path / "bundle")
    desc = path / "descriptor.json"
    blobs = path / "blobs"
    one = next(blobs.iterdir())
    outside = tmp_path / "outside"
    if fault == "root-link":
        outside.symlink_to(path)
        path = outside
    elif fault in ("symlink-file", "hardlink"):
        one.rename(outside)
        if fault == "hardlink":
            os.link(outside, one)
        else:
            one.symlink_to(outside)
    elif fault == "symlink-dir":
        blobs.rename(outside)
        blobs.symlink_to(outside)
    elif fault == "extra":
        outside = path / "embedded.py"
        outside.write_bytes(b"")
    elif fault == "executable":
        desc.chmod(0o700)
    elif fault == "fifo":
        one.unlink()
        os.mkfifo(one)
    elif fault == "directory-as-blob":
        one.unlink()
        one.mkdir()
    else:
        one.write_bytes(b"wrong content")
    with pytest.raises(ValueError):
        registry.stage(path)
    assert not registry.path.exists()


def test_foreign_private_database_is_never_initialized_as_registry(tmp_path):
    path = tmp_path / "learner.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE schema_version(id INTEGER PRIMARY KEY,version INTEGER)")
        db.execute("INSERT INTO schema_version VALUES(1,19)")
        db.commit()
    path.chmod(0o600)
    before = path.read_bytes()
    store = PackageStore(path, POLICY)
    with pytest.raises(ValueError, match="Unrecognized"):
        store.stage(write_bundle(tmp_path / "bundle"))
    with pytest.raises(ValueError, match="Unrecognized"):
        read_catalog(path)
    assert before == path.read_bytes()
