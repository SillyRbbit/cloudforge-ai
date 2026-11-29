"""List CloudForge backups or verify one explicitly selected direct child."""
import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

from scripts import backup_recovery as recovery


MANIFEST = "manifest.json"
PAYLOADS = {"application.tar", "learner.sqlite3", "learner.dump", "registry.sqlite3"}
MAX_MANIFEST = 1024 * 1024
DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY


@dataclass
class Entry:
    name: str
    created_at: str | None = None
    engine: str | None = None
    application_commit: str | None = None
    registry: bool | None = None
    metadata: str = "incomplete"
    integrity: str = "not_checked"
    detail: str = ""


class Refused(ValueError):
    """Fixed messages suitable for a public diagnostic."""


@contextmanager
def directory(path):
    # Pin every component. Neither a symlink nor a renamed child can redirect subsequent opens.
    if ".." in path.parts:
        raise Refused("Use a directory path without parent traversal.")
    fd = os.open(path.anchor or ".", DIRECTORY)
    try:
        for part in path.parts[int(bool(path.anchor)):]:
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def private(info):
    return info.st_uid == os.geteuid() and not info.st_mode & 0o077


def check_member(info, *, identify_only=False):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid() or (not identify_only and not private(info)):
        raise Refused("Bundle members must be private, owned regular files without links.")


@contextmanager
def member(folder, name, *, identify_only=False):
    check_member(os.stat(name, dir_fd=folder, follow_symlinks=False), identify_only=identify_only)
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        check_member(os.fstat(fd), identify_only=identify_only)
        with open(fd, "rb", closefd=False) as stream:
            yield stream
    finally:
        os.close(fd)


def file_stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def describe(row, manifest, names):
    if not isinstance(manifest, dict):
        raise ValueError

    # Only normalized, known fields reach the terminal. Other manifest values can be private.
    engine = manifest.get("database")
    if isinstance(engine, dict) and engine.get("engine") in ("sqlite", "postgresql"):
        row.engine = engine["engine"]
    commit = manifest.get("application_commit")
    if isinstance(commit, str) and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", commit):
        row.application_commit = commit
    if type(manifest.get("registry")) is bool:
        row.registry = manifest["registry"]
    try:
        timestamp = datetime.fromisoformat(manifest.get("created_at"))
        if timestamp.tzinfo is not None:
            row.created_at = timestamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, TypeError, OverflowError):
        pass
    fmt = manifest.get("format")
    if fmt != recovery.FORMAT:
        row.metadata = "unsupported" if fmt else "invalid"
        row.detail = "Unsupported or missing manifest format."
        return
    if row.created_at is None:
        raise ValueError
    if not row.engine or not row.application_commit or row.registry is None:
        raise ValueError
    expected = {MANIFEST, "application.tar", "learner.sqlite3" if row.engine == "sqlite" else "learner.dump"}
    if row.registry:
        expected.add("registry.sqlite3")
    declared = manifest.get("files")
    if not isinstance(declared, dict) or manifest.get("writers_stopped_by_operator") is not True:
        row.detail = "Missing file inventory or writer acknowledgement."
    elif expected - names or (expected - {MANIFEST}) - declared.keys():
        row.detail = "Required bundle members are missing."
    elif names != expected or declared.keys() != expected - {MANIFEST}:
        row.metadata, row.detail = "invalid", "Unexpected bundle members."
    else:
        row.metadata = "listed"


def verify(parent, path, folder, raw, stamps):
    # The verifier may open SQLite files in WAL mode. Give it a private copy, preserving
    # its exact-inventory and source-permission checks without touching the original stores.
    scratch = Path(os.environ.get("TMPDIR") or "/tmp").resolve()
    if scratch.is_relative_to(path.resolve()):
        return "unavailable", "Choose a TMPDIR outside the selected bundle."
    with tempfile.TemporaryDirectory(prefix="cloudforge-inventory-", dir=scratch) as temp:
        snapshot = Path(temp)
        with recovery.private_output(snapshot / MANIFEST) as target:
            target.write(raw)
        for filename in stamps.keys() - {MANIFEST}:
            with member(folder, filename) as source, recovery.private_output(snapshot / filename) as target:
                shutil.copyfileobj(source, target)
        try:
            recovery.verify_bundle(snapshot)
        except recovery.RecoveryError as exc:
            if str(exc).startswith("pg_restore ") and isinstance(exc.__cause__, (FileNotFoundError, PermissionError)):
                return "unavailable", "pg_restore is unavailable. Provide a compatible local PostgreSQL client."
            return "failed", str(exc)
        except Exception:
            # Archive and database libraries may include arbitrary names or data in exceptions.
            return "failed", "The existing verifier rejected the bundle."
    linked = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
    if (not os.path.samestat(linked, os.fstat(folder)) or not private(linked)
            or set(os.listdir(folder)) != stamps.keys()
            or any(file_stamp(os.stat(f, dir_fd=folder, follow_symlinks=False)) != stamp
                   for f, stamp in stamps.items())):
        return "failed", "The bundle changed during verification."
    return "verified", "Bundle integrity passed. Sign-in and saved work require a recovery rehearsal."


def markers(folder):
    # Probe a fixed set of names, even if a neighboring unrelated directory is very large.
    found = set()
    for name in PAYLOADS | {MANIFEST}:
        try:
            os.stat(name, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            continue
        found.add(name)
    return found


def inspect(parent, path, selected=False):
    name = path.name
    try:
        fd = os.open(name, DIRECTORY, dir_fd=parent)
    except OSError:
        if selected:
            raise Refused("Select an accessible direct child directory, without links.") from None
        return None
    row = Entry(name)
    try:
        try:
            found = markers(fd)
        except PermissionError:
            if selected:
                raise
            return None
        if not found:
            return None
        private_dir = private(os.fstat(fd))
        if not private_dir and found != {MANIFEST}:
            raise Refused("The bundle directory must be private and owned by this operator.")
        if MANIFEST not in found:
            row.detail = "Missing completion manifest."
        else:
            with member(fd, MANIFEST, identify_only=found == {MANIFEST}) as source:
                info = os.fstat(source.fileno())
                manifest_stamp = file_stamp(info)
                raw = source.read(MAX_MANIFEST + 1)
            safe = private_dir and private(info)
            try:
                if len(raw) > MAX_MANIFEST:
                    raise ValueError
                manifest = json.loads(raw.decode("utf-8"))
            except (ValueError, RecursionError):
                if not safe:
                    raise Refused("Bundle permissions are not private.") from None
                raise
            if found == {MANIFEST} and isinstance(manifest, dict):
                fmt = manifest.get("format")
                if not isinstance(fmt, str) or not fmt.startswith("cloudforge-private-backup-"):
                    return None
            if not safe:
                raise Refused("Bundle permissions are not private.")
            names = set(os.listdir(fd))
            describe(row, manifest, names)
            if row.metadata == "listed":
                stamps = {MANIFEST: manifest_stamp}
                for filename in names - {MANIFEST}:
                    info = os.stat(filename, dir_fd=fd, follow_symlinks=False)
                    check_member(info)
                    stamps[filename] = file_stamp(info)
                if selected:
                    try:
                        row.integrity, row.detail = verify(parent, path, fd, raw, stamps)
                    except OSError:
                        row.integrity, row.detail = "failed", "Cannot read a stable bundle or create its verification copy."
    except (Refused, OSError):
        row.metadata, row.detail = "inaccessible", "Check bundle access, ownership, private permissions and links."
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        row.metadata, row.detail = "invalid", "Invalid manifest fields, timestamp, encoding or size."
    finally:
        os.close(fd)
    if selected and row.integrity == "not_checked":
        row.integrity = "failed"
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--verify", metavar="NAME", help="Check the integrity of one named bundle")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    rows = []
    error = None
    try:
        choice = args.verify
        if choice is not None and (not choice or choice in (".", "..") or "/" in choice or "\0" in choice):
            raise Refused("Select one bundle by direct child name.")
        with directory(args.directory) as parent:
            if choice is None:
                for name in sorted(os.listdir(parent)):
                    row = inspect(parent, args.directory / name)
                    if row:
                        rows.append(row)
                rows.sort(key=lambda r: r.created_at or "", reverse=True)
            else:
                row = inspect(parent, args.directory / choice, selected=True)
                if not row:
                    raise Refused("Selected directory has no CloudForge backup markers.")
                rows.append(row)
    except Refused as exc:
        error = str(exc)
    except OSError:
        error = "Cannot open the inventory directory. Check its path, permissions and links."

    if args.json:
        print(json.dumps({"version": 1, "bundles": [asdict(row) for row in rows], "error": error}))
    elif error:
        print(error)
    elif not rows:
        print("No backup candidates found.")
    else:
        print("NAME  CREATED (UTC)  ENGINE  APPLICATION COMMIT  REGISTRY  METADATA  INTEGRITY")
        for row in rows:
            registry = {True: "yes", False: "no", None: "-"}[row.registry]
            status = "integrity not checked" if row.integrity == "not_checked" else row.integrity
            print(ascii(row.name), row.created_at or "-", row.engine or "-", row.application_commit or "-",
                  registry, row.metadata, status, row.detail, sep="  ")
    return int(bool(error) or (args.verify is not None and rows[0].integrity != "verified"))


if __name__ == "__main__":
    raise SystemExit(main())
