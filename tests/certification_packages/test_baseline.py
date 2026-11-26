"""Phase 1 preservation and ambiguous-release checks on a disposable CKA database."""
import json
from pathlib import Path
from runpy import run_path
import sqlite3

probe = run_path(str(Path(__file__).resolve().parents[2] / "scripts/check-certification-baseline.py"))

from cloudforge.catalog import snapshot_questions


def test_inventory_distinguishes_recorded_missing_and_conflicting_provenance(tmp_path):
    path = tmp_path / "disposable.sqlite3"
    packs = {p["revision"]: p for p in probe["load_published"]()[0]}
    explicit = snapshot_questions(pack_revision=1)
    missing = [dict(q) for q in explicit]
    del missing[-1]["pack_revision"]
    mixed = [dict(q) for q in explicit]
    mixed[-1]["pack_revision"] = 4
    wrong_owner_of_content = [dict(q, pack_id="different-certification") for q in explicit]
    # Conflicting historical records belong in the migration source, never in a current assignment.
    ddl = Path(__file__).resolve().parents[2] / "services/api/tests/fixtures/learner-v19.sql"
    with sqlite3.connect(path) as db:
        db.executescript(ddl.read_text())
        db.execute("INSERT INTO schema_version (id,version) VALUES (1,19)")
        db.execute("INSERT INTO users (id,owner_slot,email,display_name,password_hash) VALUES (?,?,?,?,?)",
                   ("fixture", 1, "owner@example.test", "Fixture", "unusable"))
        for index, snapshot in enumerate([explicit, missing, mixed, wrong_owner_of_content]):
            db.execute("""INSERT INTO attempts
                (id,owner_id,status,revision,started_at,deadline_at,snapshot,responses)
                VALUES (?,?,'in_progress',0,100,101,?,'{}')""", (str(index), "fixture", json.dumps(snapshot)))

    def rows():
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
            return list(db.iterdump())
    before = rows()
    view = probe["inventory"](path, packs)
    assert view["saved_quiz_release_bindings"] == {"explicit": 1, "incomplete": 1, "conflicting": 2}
    assert view["rows"]["attempts"] == 4
    assert "correct_option_id" not in json.dumps(view)
    assert rows() == before


def test_read_only_probe_cannot_create_an_absent_database(tmp_path):
    import pytest
    absent = tmp_path / "absent.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        probe["inventory"](absent, {})
    assert not absent.exists()
