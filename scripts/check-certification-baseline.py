"""Read-only Phase 1 inventory of the CKA catalog and optional schema-19 through schema-33 SQLite copies."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/api"))
from cloudforge.content_registry import CKA_EDITION, PACK_ID, load_curriculum, load_published

from cloudforge.enrollment_provenance import quiz_release


def quiz_binding(snapshot, packs):
    """Distinguish missing historic provenance from a contradictory claim."""
    try:
        revision = quiz_release(snapshot, packs)
    except ValueError:
        return "conflicting"
    return "explicit" if revision is not None else "incomplete"


def inventory(path, packs):
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        version = db.execute("SELECT version FROM schema_version WHERE id=1").fetchone()
        if not version or not 19 <= version[0] <= 33:
            raise ValueError("Supply a schema-19 through schema-33 database copy.")
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",) or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("SQLite integrity or foreign-key check failed.")
        quiz_query = "SELECT snapshot FROM attempts"
        if version[0] >= 20:
            quiz_query += """ JOIN enrollments e ON e.id=attempts.enrollment_id
                WHERE e.vendor_id='cncf' AND e.certification_id='cka' AND e.exam_version=?"""
        counts = Counter(quiz_binding(json.loads(snapshot), packs)
                         for snapshot, in db.execute(quiz_query, (CKA_EDITION,) if version[0] >= 20 else ()))
        families = ("users", "attempts", "study_plans", "course_finals", "coach_sessions",
                    "live_lab_runs", "live_lab_events", "storage_practice_links")
        if version[0] >= 29:
            families += ("service_practice_links",)
        if version[0] >= 30:
            families += ("cka_mock_exams",)
        sizes = {name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in families}
        return {"rows": sizes, "saved_quiz_release_bindings": dict(counts)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", nargs="*", type=Path, help="Optional SQLite comparison copies")
    args = parser.parse_args()
    curriculum = load_curriculum()
    releases, active = load_published(curriculum=curriculum)
    by_revision = {p["revision"]: p for p in releases}
    print(json.dumps({
        "pack_id": PACK_ID, "active_revision": active, "curriculum": curriculum["curriculum_revision"],
        "releases": [{"revision": p["revision"], "lessons": len(p["lessons"]), "questions": len(p["questions"])}
                     for p in releases],
        "databases_in_argument_order": [inventory(path, by_revision) for path in args.database],
    }, indent=2))


if __name__ == "__main__":
    main()
