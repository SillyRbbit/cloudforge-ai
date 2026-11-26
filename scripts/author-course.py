#!/usr/bin/env python3
"""Owner-local offline certification draft workspace. Use cloudforge.packages for operator actions."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/api"))
from cloudforge import authoring_adapter as adapter
from cloudforge.package_validation import parse_object, validate_bundle

AUTHOR = adapter.AUTHOR
APPLICATION_ID = 0x43464157
LIMIT = 64 * 1024


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def private_workspace(path, create=False):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("Choose a private directory owned by your OS account (mode 0700).")


@contextmanager
def database(path, *, create=False, write=False):
    private_workspace(path, create)
    file = path / "drafts.sqlite3"
    if create and not file.exists():
        if any(path.iterdir()):
            raise ValueError("Initialize in an empty private directory.")
        fd = os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        os.close(fd)
    info = file.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or
            info.st_mode & 0o077 or info.st_nlink != 1):
        raise ValueError("Draft storage must be a private file owned by your OS account.")
    if info.st_size:
        with file.open("rb") as stream:
            header = stream.read(100)
        if header[:16] != b"SQLite format 3\x00" or int.from_bytes(header[68:72], "big") != APPLICATION_ID:
            raise ValueError("This file belongs to a different application.")
    uri = file.absolute().as_uri() + ("?mode=rw" if write else "?mode=ro")
    db = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        identity = db.execute("PRAGMA application_id").fetchone()[0]
        if identity == 0 and create and not db.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone():
            db.execute(f"PRAGMA application_id={APPLICATION_ID}")
            db.execute("""CREATE TABLE revisions (
                revision INTEGER PRIMARY KEY, content TEXT NOT NULL, provenance TEXT NOT NULL,
                saved_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')))""")
        elif identity != APPLICATION_ID:
            raise ValueError("Unrecognized authoring workspace.")
        yield db
        db.commit()
    finally:
        db.close()


def read_draft(db, revision=None):
    if revision is None:
        row = db.execute("SELECT * FROM revisions ORDER BY revision DESC LIMIT 1").fetchone()
    else:
        row = db.execute("SELECT * FROM revisions WHERE revision=?", (revision,)).fetchone()
    if row is None:
        raise ValueError("Draft revision does not exist.")
    return {"revision": row["revision"], "saved_utc": row["saved_utc"],
            "provenance": json.loads(row["provenance"]), "content": json.loads(row["content"])}


def save(db, revision, content, provenance):
    if len(encode(content)) > LIMIT:
        raise ValueError("Draft exceeds 64 KiB.")
    db.execute("INSERT INTO revisions (revision,content,provenance) VALUES (?,?,?)",
               (revision, json.dumps(content), json.dumps(provenance)))
    return read_draft(db, revision)


def current_provenance():
    source = adapter.source_preview()
    return {**adapter.provenance(AUTHOR), "source_url": source["url"], "source_section": source["section"]}


def require_adapter(record):
    expected = current_provenance()
    # Early pilot workspaces retained the fixture digest and source pin without display locators.
    stored = record["provenance"]
    if stored != expected and stored != adapter.provenance(AUTHOR):
        raise ValueError("The pinned authoring inputs have changed. Reopen with the original adapter and template.")


def edit(args, db):
    record = read_draft(db)
    if record["revision"] != args.expected_revision:
        raise ValueError(f"Draft is now revision {record['revision']}. Reopen it before saving.")
    require_adapter(record)
    content = record["content"]
    if args.body_variant:
        content["lesson"]["body"] = adapter.approved_wordings()[args.body_variant - 1]
    else:
        data = sys.stdin.buffer.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("Draft exceeds 64 KiB.")
        if args.json_stdin:
            content = parse_object(data, "edited draft")
            if content.keys() != record["content"].keys():
                raise ValueError("Edit the document from show --content-only.")
        else:
            content["lesson"]["body"] = data.decode().rstrip("\n")
    if content == read_draft(db)["content"]:
        return record
    return save(db, record["revision"] + 1, content, record["provenance"])


def export(path, record):
    require_adapter(record)
    revision = record["revision"]
    descriptor, blobs = adapter.build_bundle(record["content"], author_id=AUTHOR, draft_revision=revision)
    descriptor_bytes = encode(descriptor)
    _, digest = validate_bundle(descriptor_bytes, blobs, adapter.POLICY)
    destination = path / f"export-r{revision}"
    # Build privately, then expose the complete directory in a single rename.
    with tempfile.TemporaryDirectory(dir=path, prefix=".export-") as temp:
        bundle = Path(temp) / "bundle"
        blob_dir = bundle / "blobs"
        blob_dir.mkdir(parents=True, mode=0o700)
        (bundle / "descriptor.json").write_bytes(descriptor_bytes)
        for name, data in blobs.items():
            (blob_dir / name).write_bytes(data)
        if destination.exists() or destination.is_symlink():
            from cloudforge.package_store import _read_bundle
            if _read_bundle(destination) != (descriptor_bytes, blobs):
                raise ValueError("The existing export has different bytes. Preserve it and investigate.")
        else:
            bundle.rename(destination)
    return {"revision": revision, "digest": digest, "bundle": str(destination.absolute())}


def run(args):
    if args.command == "source":
        return adapter.source_preview()
    if args.command == "wordings":
        return adapter.approved_wordings()
    with database(args.workspace, create=args.command == "init",
                  write=args.command in ("init", "edit", "export")) as db:
        if args.command == "init":
            if db.execute("SELECT 1 FROM revisions LIMIT 1").fetchone():
                return read_draft(db)
            source = adapter.source_preview()
            draft = adapter.generate_draft(source["id"], source["revision"], source["sha256"])
            return save(db, 1, draft, current_provenance())
        if args.command == "history":
            return [dict(row) for row in db.execute("SELECT revision,saved_utc FROM revisions ORDER BY revision")]
        if args.command == "edit":
            return edit(args, db)
        record = read_draft(db, args.revision)
        if args.command == "export":
            return export(args.workspace, record)
        return record["content"] if args.content_only else record


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workspace", type=Path, required=True, help="Private directory for this author's pilot")
    sub = cli.add_subparsers(dest="command", required=True)
    for cmd in ["source", "wordings", "init", "history"]:
        sub.add_parser(cmd)
    show = sub.add_parser("show")
    show.add_argument("--content-only", action="store_true", help="Print the editable document including private scoring")
    show.add_argument("--revision", type=int)
    change = sub.add_parser("edit")
    change.add_argument("--expected-revision", required=True, type=int)
    mode = change.add_mutually_exclusive_group(required=True)
    mode.add_argument("--body-variant", type=int, choices=(1, 2))
    mode.add_argument("--body-stdin", action="store_true", help="Save custom lesson body text; export checks support")
    mode.add_argument("--json-stdin", action="store_true", help="Save the edited show --content-only document")
    sub.add_parser("export").add_argument("--revision", type=int)
    args = cli.parse_args()
    os.umask(0o077)
    try:
        print(encode(run(args)).decode(), end="")
    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error) as error:
        print(f"Authoring operation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
