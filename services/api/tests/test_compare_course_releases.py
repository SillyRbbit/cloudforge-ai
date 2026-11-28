"""Offline comparisons using the registry validator's synthetic package fixtures."""
from copy import deepcopy
import hashlib
import json

import pytest

from scripts import compare_course_releases as cli
from test_package_store import write_bundle
from test_package_validation import POLICY, bundle, store

ARGS = ["training", "skills", "2026.1", "1", "2"]


@pytest.fixture
def edition(tmp_path, monkeypatch):
    root = tmp_path / "packages"
    course = root.joinpath(*ARGS[:3])
    course.mkdir(parents=True)
    monkeypatch.setattr(cli, "PACKAGES", root)
    monkeypatch.setattr(cli, "SOURCE_POLICY", POLICY)
    return course


def read_report(capsys, *args):
    assert cli.main([*(args or ARGS), "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def test_identical_and_renamed_activities(edition, capsys):
    envelope, blobs = bundle()
    write_bundle(edition / "r1", (envelope, blobs))
    same = read_report(capsys, *ARGS[:-1], "1")
    assert same["before"] == same["after"] and same["release_changes"] == []
    assert same["activities"] == {"added": [], "removed": [], "changed": {}}
    m = envelope["manifest"]
    m["package_revision"] = 2
    m["activities"]["replacement"] = m["activities"].pop("check")
    write_bundle(edition / "r2", (envelope, blobs))
    result = read_report(capsys)
    assert result["activities"] == {"added": ["replacement"], "removed": ["check"], "changed": {}}
    assert result["release_changes"] == ["package_revision"]


@pytest.mark.parametrize("private", [False, True])
def test_asset_change_and_output_privacy(edition, capsys, private):
    envelope, blobs = bundle()
    write_bundle(edition / "r1", (envelope, blobs))
    manifest = envelope["manifest"]
    manifest["package_revision"] = 2
    activity = manifest["activities"]["check"]
    field = "private_grading_sha256" if private else "content_sha256"
    old_private = activity["private_grading_sha256"]
    payload = json.loads(blobs.pop(activity[field]))
    if private:
        payload["explanation"] = "sensitive fixture revision"
    else:
        payload["options"].reverse()
    activity[field] = store(blobs, payload)
    write_bundle(edition / "r2", (envelope, blobs))
    for flag in ([], ["--json"]):
        assert cli.main([*ARGS, *flag]) == 0
        output = capsys.readouterr()
        for hidden in (old_private, activity["private_grading_sha256"], "sensitive fixture revision",
                       "Private fixture rationale.", "correct_option_id"):
            assert hidden not in output.out + output.err
        if flag:
            assert json.loads(output.out)["activities"]["changed"] == {
                "check": ["private_grading" if private else "public_content"]}


def test_set_order_and_curriculum_order(edition, capsys):
    envelope, blobs = bundle()
    m = envelope["manifest"]
    intro = m["activities"]["intro"]
    m["activities"]["second"] = deepcopy(intro)
    m["activities"]["check"]["prerequisite_ids"].append("second")
    m["sources"]["second-pin"] = deepcopy(m["sources"]["syllabus"])
    for ids in (intro["source_ids"], m["curriculum"]["source_ids"]):
        ids.append("second-pin")
    m["curriculum"]["domains"]["sample"]["objectives"]["other"] = "Other"
    intro["direct_objective_ids"].append("other")
    m["study_path"] = ["intro", "second"]
    write_bundle(edition / "r1", (envelope, blobs))
    m["package_revision"] = 2
    for ids in (intro["source_ids"], intro["direct_objective_ids"], m["curriculum"]["source_ids"],
                m["study_path"], m["activities"]["check"]["prerequisite_ids"]):
        ids.reverse()
    write_bundle(edition / "r2", (envelope, blobs))
    result = read_report(capsys)
    assert result["release_changes"] == ["package_revision", "study_path"]
    assert result["activities"]["changed"] == {"check": ["prerequisites"]}


def test_source_repin_and_activity_mapping(edition, capsys):
    envelope, blobs = bundle()
    m = envelope["manifest"]
    write_bundle(edition / "r1", (envelope, blobs))
    m["package_revision"] = 2
    m["sources"]["syllabus"]["revision"] = "2026-12-01"
    m["activities"]["check"].update(revision=2, direct_objective_ids=[], supporting_objective_ids=["read"])
    write_bundle(edition / "r2", (envelope, blobs))
    result = read_report(capsys)
    assert result["release_changes"] == ["package_revision", "sources", "curriculum"]
    assert result["activities"]["changed"] == {"intro": ["source_pins"],
                                               "check": ["revision", "objective_mapping", "source_pins"]}


@pytest.mark.parametrize("fault", ["identity", "missing blob", "invalid grading", "missing release", "unsupported version"])
def test_invalid_requested_release(edition, capsys, fault):
    envelope, blobs = bundle()
    write_bundle(edition / "r1", (envelope, blobs))
    m = envelope["manifest"]
    m["package_revision"] = 1 if fault == "identity" else 2
    key = m["activities"]["check"]["private_grading_sha256"]
    if fault == "missing blob":
        del blobs[key]
    if fault == "invalid grading":
        del blobs[key]
        key = m["activities"]["check"]["private_grading_sha256"] = store(blobs, b"secret-invalid-json")
    if fault == "unsupported version":
        envelope["descriptor_version"] = 9
    if fault != "missing release":
        write_bundle(edition / "r2", (envelope, blobs))
    assert cli.main([*ARGS, "--json"]) != 0
    out = capsys.readouterr()
    assert not out.out and "revision 2" in out.err.lower()
    assert key not in out.err and "secret-invalid-json" not in out.err


def test_checked_in_comparison_is_deterministic_and_read_only(tmp_path, monkeypatch, capsys):
    args = ["microsoft", "ai-103", "2026-04-16", "1", "3"]
    directory = cli.PACKAGES.joinpath(*args[:3])
    def inventory():
        return {p.relative_to(directory): (hashlib.sha256(p.read_bytes()).digest(), p.stat().st_mtime_ns)
                for p in directory.rglob("*") if p.is_file()}

    before = inventory()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLOUDFORGE_DATABASE_URL", f"sqlite:///{tmp_path}/learner")
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(tmp_path / "registry"))
    assert cli.main([*args, "--json"]) == 0
    output = capsys.readouterr().out
    assert cli.main([*args, "--json"]) == 0 and capsys.readouterr().out == output
    result = json.loads(output)
    for side, revision in (("before", 1), ("after", 3)):
        receipt = json.loads((directory / f"r{revision}-reviews.json").read_text())
        assert result[side]["manifest_sha256"] == receipt["manifest_sha256"]
    assert "group-01" in result["activities"]["added"] and "study_path" in result["release_changes"]
    assert inventory() == before and list(tmp_path.iterdir()) == []


def test_exact_set_grading_order_has_no_semantic_change(edition, capsys):
    envelope, blobs = bundle()
    m = envelope["manifest"]
    q = m["activities"]["check"]
    q.update(strategy_id="multi-select-v1", validator_id="exact-set-v1")
    del blobs[q["private_grading_sha256"]]
    grading = {"correct_option_ids": ["a", "b"], "option_explanations": {"a": "First.", "b": "Second."}}
    q["private_grading_sha256"] = store(blobs, grading)
    write_bundle(edition / "r1", (envelope, blobs))
    del blobs[q["private_grading_sha256"]]
    grading["correct_option_ids"].reverse()
    q["private_grading_sha256"] = store(blobs, grading)
    m["package_revision"] = 2
    write_bundle(edition / "r2", (envelope, blobs))
    assert read_report(capsys)["activities"]["changed"] == {}
