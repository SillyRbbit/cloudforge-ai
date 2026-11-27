"""Compare an untouched legacy SQLite backup with its migrated copy, without printing learner values."""
import argparse
import sqlite3
from pathlib import Path


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def verify(before, after, *, after_signin=False):
    if before.resolve() == after.resolve():
        raise ValueError("Specify the original backup and a separate migrated database")
    with sqlite3.connect(after.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.execute("ATTACH DATABASE ? AS legacy", (before.resolve().as_uri() + "?mode=ro",))
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        old = db.execute("SELECT version FROM legacy.schema_version WHERE id=1").fetchone()
        new = db.execute("SELECT version FROM main.schema_version WHERE id=1").fetchone()
        if not old or not new or not (1 <= old[0] < new[0] and new[0] in (20, 21, 22, 23, 24, 25, 26, 27)):
            raise ValueError("Expected an earlier SQLite backup and its schema-20 through schema-27 upgrade")
        if db.execute("PRAGMA main.integrity_check").fetchone() != ("ok",) or db.execute("PRAGMA main.foreign_key_check").fetchone():
            raise ValueError("Migrated database integrity or foreign-key check failed")

        checked = 0
        tables = db.execute("SELECT name FROM legacy.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
        for table, in tables:
            if table == "schema_version" or after_signin and table in ("auth_sessions", "login_limits"):
                continue
            name = quote(table)
            old_cols = [c[1] for c in db.execute(f"PRAGMA legacy.table_info({name})")]
            new_cols = {c[1] for c in db.execute(f"PRAGMA main.table_info({name})")}
            if old[0] < 20 and "owner_id" in old_cols:
                root_fks = {(row[3], row[2], row[4]) for row in db.execute(f"PRAGMA main.foreign_key_list({name})")}
                if "owner_id" in new_cols or ("enrollment_id", "enrollments", "id") not in root_fks:
                    raise ValueError(f"Missing enrollment ownership on {table}")
            projected = ["enrollment_id" if old[0] < 20 and c == "owner_id" else c for c in old_cols]
            if not set(projected) <= new_cols:
                raise ValueError(f"Missing historical columns on {table}")
            if db.execute(f"SELECT (SELECT count(*) FROM legacy.{name}) = (SELECT count(*) FROM main.{name})").fetchone() != (1,):
                raise ValueError(f"Row count changed on {table}")
            legacy = f"SELECT {','.join(map(quote, old_cols))} FROM legacy.{name}"
            migrated = f"SELECT {','.join(map(quote, projected))} FROM main.{name}"
            if any(db.execute(f"{a} EXCEPT {b} LIMIT 1").fetchone() for a, b in ((legacy, migrated), (migrated, legacy))):
                raise ValueError(f"Historical values changed on {table}")
            checked += 1

        missing = db.execute("""SELECT id FROM legacy.users EXCEPT
            SELECT owner_id FROM main.enrollments WHERE id=owner_id AND vendor_id='cncf'
            AND certification_id='cka' AND exam_version='v1.37' LIMIT 1""").fetchone()
        if missing:
            raise ValueError("A pre-existing owner lacks the matching CKA enrollment")
        if old[0] < 21 <= new[0] and db.execute("""
            SELECT 1 FROM main.live_practicals WHERE adapter_id IS NOT 'cka-kubernetes-practical'
            OR adapter_revision IS NOT 1 LIMIT 1""").fetchone():
            raise ValueError("A pre-existing timed practical lacks its original adapter pin")
        return old[0], checked


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--after-signin", action="store_true", help="Exclude sign-in bookkeeping after restarting the app")
    args = parser.parse_args()
    old, count = verify(args.before, args.after, after_signin=args.after_signin)
    print(f"Schema {old} upgrade: {count} original tables matched. CKA enrollments, integrity and FKs verified.")
