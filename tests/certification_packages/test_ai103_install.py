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
