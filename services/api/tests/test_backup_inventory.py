"""Operator inventory over invocation-owned backups and deliberately incomplete fixtures."""
import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest

from scripts import backup_inventory as inventory
from scripts import backup_recovery as recovery


def write_manifest(bundle, manifest):
    path = bundle / "manifest.json"
    path.write_text(json.dumps(manifest))
    path.chmod(0o600)


@pytest.fixture(scope="module")
def pristine_bundle(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("inventory-source")
    learner = tmp_path / "synthetic.sqlite3"
    env = {"PATH": os.defpath, "HOME": str(tmp_path), "TMPDIR": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1",
           "CLOUDFORGE_DATABASE_URL": f"sqlite:///{learner}",
           "CLOUDFORGE_PACKAGE_REGISTRY": str(tmp_path / "unused.sqlite3")}
    subprocess.run([sys.executable, "-m", "cloudforge", "init-db"], env=env,
                   cwd=recovery.ROOT / "services/api", capture_output=True, check=True)
    registry = tmp_path / "synthetic-registry.sqlite3"
    subprocess.run([sys.executable, "scripts/install-ai103-pilot.py", "--registry", str(registry)],
                   cwd=recovery.ROOT, env=env, capture_output=True, check=True)
    subprocess.run([sys.executable, "-m", "scripts.backup_recovery", "create", str(tmp_path / "intact"),
                    "--sqlite", str(learner), "--registry", str(registry), "--writers-stopped"],
                   cwd=recovery.ROOT, env=env, capture_output=True, check=True)
    return tmp_path / "intact"


@pytest.fixture
def bundles(tmp_path, pristine_bundle):
    parent = tmp_path / "backups"
    parent.mkdir(mode=0o700)
    shutil.copytree(pristine_bundle, parent / "intact")
    return parent


def report(capsys, parent, *args, status=0):
    assert inventory.main([str(parent), *args, "--json"]) == status
    return json.loads(capsys.readouterr().out)


def contents(parent):
    return {path.relative_to(parent): (path.stat().st_mode, path.stat().st_mtime_ns,
                                       hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None)
            for path in parent.rglob("*")}


def test_real_cli_preserves_intact_and_tampered_bundles(bundles):
    tampered = shutil.copytree(bundles / "intact", bundles / "tampered")
    with (tampered / "learner.sqlite3").open("ab") as stream:
        stream.write(b"synthetic damage")
    before = contents(bundles)

    def cli(*args, status=0):
        completed = subprocess.run([sys.executable, "-m", "scripts.backup_inventory", str(bundles), *args,
                                    "--json"], cwd=recovery.ROOT, capture_output=True, text=True)
        assert completed.returncode == status and not completed.stderr
        return json.loads(completed.stdout)["bundles"]

    listing = cli()
    assert [(row["name"], row["integrity"]) for row in listing] == [
        ("intact", "not_checked"), ("tampered", "not_checked")]
    assert listing[0]["engine"] == "sqlite" and listing[0]["registry"] is True
    assert len(listing[0]["application_commit"]) == 40 and listing[0]["created_at"]
    assert cli("--verify", "intact")[0]["integrity"] == "verified"
    failed, = cli("--verify", "tampered", status=1)
    assert failed["integrity"] == "failed" and "checksum or size" in failed["detail"]
    assert cli() == listing and contents(bundles) == before


def test_mixed_listing_only_reads_manifests(tmp_path, monkeypatch, capsys):
    raw = dict(format=recovery.FORMAT, database={"engine": "sqlite"}, registry=False, application_commit="a" * 40,
               writers_stopped_by_operator=True, files={"application.tar": {}, "learner.sqlite3": {}})
    for name, when in [("older", "2026-11-28T06:00:00+01:00"), ("newer", "2026-11-28T05:10:00Z"),
                       ("bad\x1b[2J\nname", "secret-invalid-timestamp"), ("future-format", None)]:
        bundle = tmp_path / name
        bundle.mkdir(mode=0o700)
        for f in ["application.tar", "learner.sqlite3"]:
            (bundle / f).touch(mode=0o600)
        write_manifest(bundle, {**raw, "created_at": when, "format": raw["format"] if when else "future"})
    partial = tmp_path / "partial"
    partial.mkdir(mode=0o700)
    (partial / "application.tar").touch(mode=0o600)
    broken = tmp_path / "broken-json"
    broken.mkdir(mode=0o700)
    (broken / "manifest.json").write_bytes(b"{")
    (broken / "manifest.json").chmod(0o600)
    (tmp_path / "ordinary-file").touch()
    unrelated = tmp_path / "other-project"
    unrelated.mkdir(mode=0o700)
    write_manifest(unrelated, {"format": "unrelated", "name": "another project"})
    public_app = tmp_path / "ordinary-app"
    public_app.mkdir()
    public_app.chmod(0o755)
    (public_app / "manifest.json").write_text('{"name":"ordinary app"}')
    open_member = inventory.member

    def metadata_only(folder, name, **options):
        assert name == "manifest.json"
        return open_member(folder, name, **options)

    monkeypatch.setattr(inventory, "member", metadata_only)
    rows = report(capsys, tmp_path)["bundles"]
    assert [r["name"] for r in rows[:2]] == ["newer", "older"]
    assert {r["name"]: r["metadata"] for r in rows[2:]} == {
        "bad\x1b[2J\nname": "invalid", "future-format": "unsupported", "partial": "incomplete",
        "broken-json": "invalid"}
    assert inventory.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "integrity not checked" in out and "\x1b" not in out and "secret-invalid" not in out
    assert r"bad\x1b[2J\nname" in out


def test_missing_pg_client(bundles, monkeypatch, capsys):
    # Only the missing-tool path is exercised with this synthetic dump stand-in.
    bundle = bundles / "intact"
    manifest = json.loads((bundle / "manifest.json").read_text())
    manifest["database"]["engine"] = "postgresql"
    manifest["files"]["learner.dump"] = manifest["files"].pop("learner.sqlite3")
    (bundle / "learner.sqlite3").rename(bundle / "learner.dump")
    write_manifest(bundle, manifest)
    monkeypatch.setenv("PATH", str(bundles / "no-clients"))
    row, = report(capsys, bundles, "--verify", "intact", status=1)["bundles"]
    assert row["integrity"] == "unavailable" and "pg_restore" in row["detail"]


def test_unsafe_selection_and_members(tmp_path, capsys):
    parent = tmp_path / "inventory"
    parent.mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir(mode=0o700)
    (parent / "linked").symlink_to(outside)
    for name in ("", ".", "..", "../elsewhere", str(outside), "linked", "nested/child"):
        assert report(capsys, parent, "--verify", name, status=1)["error"]
    assert report(capsys, parent / "linked", status=1)["error"]
    folder = parent / "unsafe"
    folder.mkdir(mode=0o700)
    path = folder / "manifest.json"
    path.symlink_to(outside / "missing")
    assert report(capsys, parent, "--verify", folder.name, status=1)["bundles"][0]["metadata"] == "inaccessible"
    path.unlink()
    path.write_bytes(b"x" * (inventory.MAX_MANIFEST + 1))
    path.chmod(0o600)
    assert report(capsys, parent)["bundles"][0]["metadata"] == "invalid"
    path.chmod(0o644)
    assert report(capsys, parent)["bundles"][0]["metadata"] == "inaccessible"
    path.chmod(0o600)
    folder.chmod(0o755)
    assert report(capsys, parent)["bundles"][0]["metadata"] == "inaccessible"


def test_payload_links_and_extra_members_refused(bundles, tmp_path, capsys):
    bundle = bundles / "intact"
    learner = bundle / "learner.sqlite3"
    external = tmp_path / "external"
    learner.rename(external)
    learner.symlink_to(external)
    assert report(capsys, bundles, "--verify", "intact", status=1)["bundles"][0]["metadata"] == "inaccessible"
    learner.unlink()
    os.link(external, learner)
    assert report(capsys, bundles, "--verify", "intact", status=1)["bundles"][0]["metadata"] == "inaccessible"
    learner.unlink()
    external.rename(learner)
    (bundle / "extra").touch()
    assert report(capsys, bundles, "--verify", "intact", status=1)["bundles"][0]["metadata"] == "invalid"


def test_changed_bundle_refused_after_verifier_passes(bundles, monkeypatch, capsys):
    original = recovery.verify_bundle

    def change_source_after_check(snapshot):
        original(snapshot)
        (bundles / "intact" / "new-entry").touch()

    monkeypatch.setattr(recovery, "verify_bundle", change_source_after_check)
    row, = report(capsys, bundles, "--verify", "intact", status=1)["bundles"]
    assert row["integrity"] == "failed" and "changed" in row["detail"]


def test_temp_directory_inside_bundle_refused_without_writes(bundles, monkeypatch, capsys):
    before = contents(bundles)
    monkeypatch.setenv("TMPDIR", str(bundles / "intact"))
    row, = report(capsys, bundles, "--verify", "intact", status=1)["bundles"]
    assert row["integrity"] == "unavailable" and contents(bundles) == before
