import json
import sqlite3

import pytest

from cloudforge.package_store import PackageStore
from test_package_store import EDITION, POLICY, approve, write_bundle


def test_published_course_and_grading_read_exact_pinned_blobs(tmp_path):
    store = PackageStore(tmp_path / "registry.sqlite3", POLICY)
    stage = store.stage(write_bundle(tmp_path / "package"))
    with pytest.raises(KeyError):
        store.read_course(*EDITION, 1)
    publication = approve(store, stage)
    reader = PackageStore(store.path, {})
    course = reader.read_course(*EDITION, 1)
    assert course["metadata"] == publication
    assert course["activities"]["intro"]["content"]["title"] == "Reading"
    assert course["activities"]["check"]["prerequisite_ids"] == ["intro"]
    assert set(reader.read_grading(*EDITION, 1, "check")) == {"correct_option_id", "explanation"}
    assert not any(term in json.dumps(course) for term in ("correct_option_id", "private_grading", "rationale", "explanation"))
    with pytest.raises(KeyError):
        reader.read_grading(*EDITION, 1, "intro")
    with sqlite3.connect(store.path) as conn:
        raw, = conn.execute("SELECT descriptor FROM stages WHERE id=?", (stage,)).fetchone()
        envelope = json.loads(raw)
        envelope["manifest"]["title"] = "Content from a different release"
        conn.execute("UPDATE stages SET descriptor=? WHERE id=?", (json.dumps(envelope).encode(), stage))
    with pytest.raises(ValueError, match="digest"):
        reader.read_course(*EDITION, 1)
    with pytest.raises(ValueError, match="digest"):
        reader.read_grading(*EDITION, 1, "check")
