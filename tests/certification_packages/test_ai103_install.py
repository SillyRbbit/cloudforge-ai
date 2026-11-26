"""Operator installation accepts the reviewed pilot and preserves subsequent edition choices."""
import importlib.util
import json
from pathlib import Path
import shutil

import pytest

script = Path(__file__).resolve().parents[2] / "scripts/install-ai103-pilot.py"
spec = importlib.util.spec_from_file_location("install_ai103", script)
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)


def test_reinstall_is_stable_and_preserves_a_later_default(tmp_path):
    path = tmp_path / "catalog.sqlite3"
    first = pilot.install(path)
    assert first == pilot.install(path)
    assert (first["active_revision"], first["generation"]) == (1, 1)
    store = pilot.PackageStore(path, pilot.POLICY)
    course = store.read_course(*pilot.EDITION, 1)
    assert [a["kind"] for a in course["activities"].values()].count("lesson") == 1
    questions = {k: a for k, a in course["activities"].items() if a["kind"] == "question"}
    assert len(questions) == 4
    public = json.dumps(course)
    for key, question in questions.items():
        assert question["prerequisite_ids"] == ["evaluate-grounded-answers"]
        assert store.read_grading(*pilot.EDITION, 1, key)["explanation"] not in public

    # Simulate an operator later choosing a different reviewed release in this disposable store.
    bundle = tmp_path / "later"
    shutil.copytree(pilot.SOURCE / "r1", bundle)
    descriptor = bundle / "descriptor.json"
    envelope = json.loads(descriptor.read_text())
    envelope["manifest"].update(package_revision=2, title="Later release fixture")
    descriptor.write_text(json.dumps(envelope))
    stage = store.stage(bundle)
    digest = store.validate(stage)["digest"]
    for role in ("technical", "editorial"):
        store.review(stage, role, "fixture-" + role, "Disposable default-preservation case.", digest)
    store.publish(stage)
    store.activate(*pilot.EDITION, 2, 1)
    again = pilot.install(path)
    assert again["release"] == first["release"]
    assert (again["active_revision"], again["generation"]) == (2, 2)


def test_modified_candidate_cannot_reuse_reviews(tmp_path, monkeypatch):
    copy = tmp_path / "source"
    shutil.copytree(pilot.SOURCE, copy)
    descriptor = copy / "r1/descriptor.json"
    envelope = json.loads(descriptor.read_text())
    envelope["manifest"]["title"] += " modified"
    descriptor.write_text(json.dumps(envelope))
    monkeypatch.setattr(pilot, "SOURCE", copy)
    path = tmp_path / "isolated.sqlite3"
    with pytest.raises(ValueError, match="differs from the reviewed"):
        pilot.install(path)
    assert pilot.PackageStore(path, pilot.POLICY).list_releases() == []


def test_claims_release_extends_the_reviewed_pilot_and_preserves_its_assets(tmp_path):
    registry = tmp_path / "packages.sqlite3"
    first = pilot.install(registry)
    store = pilot.PackageStore(registry, pilot.POLICY)
    original = store.read_course(*pilot.EDITION, 1)
    second = pilot.install(registry, 2)
    assert (second["active_revision"], second["generation"]) == (2, 2)
    assert pilot.install(registry, 2) == second
    assert pilot.install(registry)["active_revision"] == 2
    assert store.read_course(*pilot.EDITION, 1) == original
    assert original["metadata"]["digest"] == first["release"]["digest"]

    updated = store.read_course(*pilot.EDITION, 2)
    for key, spec in original["activities"].items():
        assert updated["activities"][key] == spec
    added = updated["activities"].keys() - original["activities"].keys()
    assert added == {"supported-claims", "archive-claims", "ferry-claims"}
    public = json.dumps(updated)
    for key in ("archive-claims", "ferry-claims"):
        activity = updated["activities"][key]
        assert activity["prerequisite_ids"] == ["supported-claims"]
        assert activity["strategy_id"] == "multi-select-v1"
        grade = store.read_grading(*pilot.EDITION, 2, key)
        assert all(feedback not in public for feedback in grade["option_explanations"].values())
    for field in ("correct_option_ids", "option_explanations", "private_grading_sha256"):
        assert field not in public
