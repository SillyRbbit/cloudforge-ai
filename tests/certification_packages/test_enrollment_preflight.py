"""The operator's SQLite comparison must detect changes without modifying either input."""
import json
from pathlib import Path
from runpy import run_path
import sqlite3

import pytest

ROOT = Path(__file__).resolve().parents[2]
verify = run_path(str(ROOT / "scripts/check-enrollment-upgrade.py"))["verify"]
inventory = run_path(str(ROOT / "scripts/check-certification-baseline.py"))["inventory"]

from cloudforge.database import SCHEMA_VERSION, initialize, make_engine


def test_comparison_checks_original_deadlines_and_inventory_filters_the_edition(tmp_path):
    before = tmp_path / "before.sqlite3"
    after = tmp_path / "after.sqlite3"
    with sqlite3.connect(before) as db:
        db.executescript((ROOT / "services/api/tests/fixtures/learner-v19.sql").read_text())
        db.execute("INSERT INTO schema_version (id,version) VALUES (1,19)")
        db.execute("INSERT INTO users (id,owner_slot,email,display_name,password_hash) VALUES (?,?,?,?,?)",
                   ("learner", 1, "fixture@example.test", "Learner", "unusable"))
        db.execute("""INSERT INTO attempts
            (id,owner_id,status,revision,started_at,deadline_at,snapshot,responses)
            VALUES ('retained','learner','in_progress',0,100,900,'[]','{}')""")
        db.commit()
        with sqlite3.connect(after) as copy:
            db.backup(copy)
    engine = make_engine("sqlite:///" + str(after))
    try:
        initialize(engine)
    finally:
        engine.dispose()
    assert verify(before, after)[0] == 19
    with sqlite3.connect(after) as db:
        db.execute("UPDATE attempts SET deadline_at=901 WHERE id='retained'")
    with pytest.raises(ValueError, match="Historical values changed on attempts"):
        verify(before, after)
    with sqlite3.connect(after) as db:
        db.execute("""INSERT INTO enrollments (id,owner_id,vendor_id,certification_id,exam_version,package_revision)
                   VALUES ('second','learner','fixture','other','v1',1)""")
        db.execute("""INSERT INTO attempts
            (id,enrollment_id,status,revision,started_at,deadline_at,snapshot,responses)
            VALUES ('other-attempt','second','in_progress',0,100,900,?,'{}')""",
                   (json.dumps([{"pack_id": "other"}]),))
    report = inventory(after, {})
    assert report["rows"]["cka_mock_exams"] == 0
    assert report["rows"]["attempts"] == 2
    assert report["saved_quiz_release_bindings"] == {"incomplete": 1}

    # Both standalone readers must refuse a later, unreviewed schema.
    with sqlite3.connect(after) as db:
        db.execute("UPDATE schema_version SET version=? WHERE id=1", (SCHEMA_VERSION + 1,))
    supported_range = f"through schema-{SCHEMA_VERSION}"
    with pytest.raises(ValueError, match=supported_range):
        verify(before, after)
    with pytest.raises(ValueError, match=supported_range):
        inventory(after, {})
