"""Private, explicit operator backups. No app startup, migration or in-place restore."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import stat
import subprocess
import tarfile
import time


ROOT = Path(__file__).resolve().parents[1]
RUNTIME_PATHS = ("apps/web", "services/api/cloudforge", "services/api/pyproject.toml",
                 "package.json", "package-lock.json", "scripts/dev.mjs", "scripts/setup.sh")
BINDINGS = "SELECT DISTINCT vendor_id, certification_id, exam_version, package_revision FROM enrollments ORDER BY 1,2,3,4"
FORMAT = "cloudforge-private-backup-v1"


class RecoveryError(ValueError):
    """An actionable error that never includes database values or credentials."""


def run(command, *, cwd=None, stdin=None, stdout=subprocess.PIPE):
    try:
        result = subprocess.run(command, cwd=cwd, stdin=stdin, stdout=stdout,
                                env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
                                stderr=subprocess.PIPE, timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RecoveryError(f"{Path(command[0]).name} unavailable or timed out") from exc
    # Never echo subprocess diagnostics: they can contain SQL values or credentials.
    if result.returncode or result.stderr:
        raise RecoveryError(f"{Path(command[0]).name} failed or reported a warning; output was withheld")
    return result.stdout


def regular_file(path, *, private=False):
    try:
        info = path.lstat()
    except OSError as exc:
        raise RecoveryError("Required regular file is missing") from exc
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise RecoveryError("Expected a regular file, not a link or special file")
    if private and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise RecoveryError("Backup files must be private and owned by this operator")


@contextmanager
def new_directory(path):
    path = Path(path).absolute()
    try:
        path.mkdir(mode=0o700)
    except OSError as exc:
        raise RecoveryError("Destination must not exist and its parent must already exist") from exc
    try:
        yield path
    except BaseException:
        shutil.rmtree(path)
        raise


@contextmanager
def private_output(path):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as stream:
        yield stream
        stream.flush()
        os.fsync(stream.fileno())


def fingerprint(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"sha256": digest.hexdigest(), "bytes": path.stat().st_size}


@contextmanager
def sqlite_read(path):
    regular_file(path)
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        yield db


def snapshot_sqlite(source, destination):
    """SQLite's backup API includes committed WAL pages without copying sidecars."""
    started = time.monotonic()
    def bounded(_status, _remaining, _total):
        if time.monotonic() - started > 60:
            raise RecoveryError("SQLite snapshot timed out; stop all writers and retry")
    with private_output(destination):
        pass
    with sqlite_read(Path(source)) as source_db, closing(sqlite3.connect(destination)) as target:
        source_db.backup(target, pages=256, progress=bounded, sleep=0.05)
        target.execute("PRAGMA journal_mode=DELETE")


def sqlite_integrity(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise RecoveryError("SQLite integrity or foreign-key check failed")


def sqlite_metadata(path):
    with sqlite_read(path) as db:
        sqlite_integrity(db)
        version = db.execute("SELECT version FROM schema_version WHERE id=1").fetchone()
        if not version:
            raise RecoveryError("Learner schema version is missing")
        return {"engine": "sqlite", "schema_version": version[0],
                "releases": release_bindings(db, "sqlite") if version[0] >= 20 else []}


def quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def release_bindings(db, engine):
    """Include historical frozen releases after an explicit enrollment upgrade."""
    bindings = set(db.execute(BINDINGS).fetchall())
    if engine == "sqlite":
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        columns = {table: {row[1] for row in db.execute(f"PRAGMA table_info({quote(table)})")} for table in tables}
    else:
        columns = {}
        for table, column in db.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public'"):
            columns.setdefault(table, set()).add(column)
    for table, names in columns.items():
        if {"enrollment_id", "package_revision"} <= names:
            bindings.update(db.execute(f"""SELECT DISTINCT e.vendor_id, e.certification_id, e.exam_version, t.package_revision
                FROM {quote(table)} t JOIN enrollments e ON e.id=t.enrollment_id WHERE t.package_revision IS NOT NULL""").fetchall())
    return [list(row) for row in sorted(bindings)]


def postgres_snapshot(destination):
    # libpq reads PGHOST/PGPORT/PGUSER/PGDATABASE/PGPASSFILE; no DSN in argv or manifest.
    if not os.environ.get("PGDATABASE") or not re.fullmatch(r"[A-Za-z0-9_-]+", os.environ["PGDATABASE"]):
        raise RecoveryError("Set PGDATABASE to an explicit plain database name and configure libpq locally")
    try:
        import psycopg
    except ImportError as exc:
        raise RecoveryError("PostgreSQL backup requires the existing API postgres dependency and pg_dump") from exc
    try:
        with psycopg.connect("", connect_timeout=10, autocommit=True) as db, db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            snapshot = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
            version = db.execute("SELECT version FROM schema_version WHERE id=1").fetchone()[0]
            bindings = release_bindings(db, "postgresql") if version >= 20 else []
            with private_output(destination) as stream:
                run(["pg_dump", "--no-password", "--format=custom", "--no-owner", "--no-acl",
                     "--snapshot=" + snapshot], stdout=stream)
            return {"engine": "postgresql", "schema_version": version,
                    "releases": bindings}
    except psycopg.Error as exc:
        raise RecoveryError("PostgreSQL snapshot failed; connection details and server diagnostics were withheld") from exc


def archive_application(root, destination):
    root = Path(root).resolve()
    commit = run(["git", "rev-parse", "HEAD"], cwd=root).decode().strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise RecoveryError("Application commit is invalid")
    dirty = run(["git", "status", "--porcelain", "--untracked-files=all", "--", *RUNTIME_PATHS], cwd=root)
    if dirty:
        raise RecoveryError("Commit or isolate runtime changes before backing up; no unfinished source is copied")
    with private_output(destination) as stream:
        run(["git", "archive", "--format=tar", commit], cwd=root, stdout=stream)
    # Detect checkout movement while archiving without changing any Git state.
    if run(["git", "rev-parse", "HEAD"], cwd=root).decode().strip() != commit or run(
            ["git", "status", "--porcelain", "--untracked-files=all", "--", *RUNTIME_PATHS], cwd=root):
        raise RecoveryError("Application source changed during backup")
    return commit


def archive_members(archive):
    """Validate the entire archive before creating files; never use extractall."""
    seen = set()
    for member in archive.getmembers():
        path = PurePosixPath(member.name)
        if (not member.name or path.is_absolute() or ".." in path.parts or str(path) != member.name.rstrip("/")
                or path.parts[0] in {".git", ".data", ".venv", "node_modules", "work"}
                or path.name == ".env" or path.name.startswith(".env.") and path.name != ".env.example"
                or not (member.isfile() or member.isdir()) or member.name in seen):
            raise RecoveryError("Application archive contains an unsafe or duplicate entry")
        seen.add(member.name)
    return archive.getmembers()


def check_releases(archive, database, registry):
    source = archive.extractfile("services/api/cloudforge/database.py").read().decode()
    version = re.search(r"^SCHEMA_VERSION = (\d+)$", source, re.MULTILINE)
    if not version or int(version[1]) != database["schema_version"]:
        raise RecoveryError("Application and learner schema versions do not match; use the matching checkout")
    index = json.load(archive.extractfile("services/api/cloudforge/content_packs/index.json"))
    cka = set()
    for entry in index["packs"]:
        payload = archive.extractfile("services/api/cloudforge/content_packs/" + entry["file"]).read()
        if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
            raise RecoveryError("Archived CKA release digest does not match")
        pack = json.loads(payload)
        cka.add(("cncf", "cka", pack["curriculum_revision"], pack["revision"]))
    portable = set()
    if registry:
        with sqlite_read(registry) as db:
            sqlite_integrity(db)
            if (db.execute("PRAGMA application_id").fetchone()[0] != 0x4346504B
                    or db.execute("PRAGMA user_version").fetchone()[0] != 1):
                raise RecoveryError("Unrecognized package registry")
            portable = set(db.execute("SELECT vendor_id, certification_id, exam_version, package_revision FROM releases"))
            for digest, payload in db.execute("SELECT digest, payload FROM staged_blobs"):
                if hashlib.sha256(payload).hexdigest() != digest:
                    raise RecoveryError("Registry content digest does not match")
    if any(tuple(binding) not in cka | portable for binding in database["releases"]):
        raise RecoveryError("An enrolled release is missing from the archived application or package registry")


def create_bundle(destination, *, app_root=ROOT, sqlite_path=None, registry=None, writers_stopped=False):
    if not writers_stopped:
        raise RecoveryError("Stop all app, terminal and registry writers, then acknowledge --writers-stopped")
    with new_directory(destination) as output:
        commit = archive_application(app_root, output / "application.tar")
        if sqlite_path is not None:
            snapshot_sqlite(sqlite_path, output / "learner.sqlite3")
            database = sqlite_metadata(output / "learner.sqlite3")
        else:
            database = postgres_snapshot(output / "learner.dump")
        if registry is not None:
            snapshot_sqlite(registry, output / "registry.sqlite3")
        manifest = {"format": FORMAT, "created_at": datetime.now(timezone.utc).isoformat(),
                    "application_commit": commit, "database": database,
                    "registry": registry is not None, "writers_stopped_by_operator": True,
                    "files": {p.name: fingerprint(p) for p in sorted(output.iterdir())}}
        # Manifest is the completion marker. Interrupted output is not a valid backup.
        with private_output(output / "manifest.json") as stream:
            stream.write((json.dumps(manifest, indent=2) + "\n").encode())
        verify_bundle(output)
        return manifest


def verify_bundle(bundle):
    bundle = Path(bundle).absolute()
    info = bundle.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise RecoveryError("Bundle must be a private directory owned by this operator")
    regular_file(bundle / "manifest.json", private=True)
    manifest = json.loads((bundle / "manifest.json").read_text())
    if (manifest.get("format") != FORMAT or manifest.get("writers_stopped_by_operator") is not True
            or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", manifest.get("application_commit", ""))
            or type(manifest.get("registry")) is not bool):
        raise RecoveryError("Unsupported or incomplete backup manifest")
    engine = manifest["database"]["engine"]
    if engine not in {"sqlite", "postgresql"}:
        raise RecoveryError("Unsupported database engine")
    expected = {"application.tar", "learner.sqlite3" if engine == "sqlite" else "learner.dump"}
    if manifest["registry"]:
        expected.add("registry.sqlite3")
    if set(manifest["files"]) != expected or {p.name for p in bundle.iterdir()} != expected | {"manifest.json"}:
        raise RecoveryError("Backup file inventory does not match")
    for name in expected:
        path = bundle / name
        regular_file(path, private=True)
        if fingerprint(path) != manifest["files"][name]:
            raise RecoveryError("Backup checksum or size does not match")
    if engine == "sqlite":
        if sqlite_metadata(bundle / "learner.sqlite3") != manifest["database"]:
            raise RecoveryError("Learner metadata does not match the snapshot")
    else:
        with (bundle / "learner.dump").open("rb") as stream:
            run(["pg_restore", "--list"], stdin=stream, stdout=subprocess.DEVNULL)
    with tarfile.open(bundle / "application.tar", "r:") as archive:
        archive_members(archive)
        if archive.pax_headers.get("comment") != manifest["application_commit"]:
            raise RecoveryError("Archived application revision does not match")
        check_releases(archive, manifest["database"], bundle / "registry.sqlite3" if manifest["registry"] else None)
    return manifest


def restore_bundle(bundle, destination):
    bundle = Path(bundle).absolute()
    manifest = verify_bundle(bundle)
    with new_directory(destination) as output:
        # Copy, then verify again before using the snapshot. Never restore from a
        # mutable source after verifying only its earlier bytes.
        snapshot = output / "backup"
        snapshot.mkdir(mode=0o700)
        for name in ["manifest.json", *manifest["files"]]:
            with (bundle / name).open("rb") as source, private_output(snapshot / name) as target:
                shutil.copyfileobj(source, target)
        if verify_bundle(snapshot) != manifest:
            raise RecoveryError("Bundle changed during restore")
        application = output / "application"
        application.mkdir(mode=0o700)
        with tarfile.open(snapshot / "application.tar", "r:") as archive:
            for member in archive_members(archive):
                path = application / member.name
                if member.isdir():
                    path.mkdir(mode=0o700, parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with archive.extractfile(member) as source, private_output(path) as target:
                        shutil.copyfileobj(source, target)
                    if member.mode & 0o111:
                        path.chmod(0o700)
        data = application / ".data"
        data.mkdir(mode=0o700)
        mapping = {"registry.sqlite3": "certification-packages.sqlite3"} if manifest["registry"] else {}
        mapping["learner.sqlite3" if manifest["database"]["engine"] == "sqlite" else "learner.dump"] = (
            "cloudforge.sqlite3" if manifest["database"]["engine"] == "sqlite" else "learner.dump")
        for source, target in mapping.items():
            with (snapshot / source).open("rb") as reader, private_output(data / target) as writer:
                shutil.copyfileobj(reader, writer)
        return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="Capture a private bundle after stopping all writers")
    create.add_argument("destination", type=Path)
    create.add_argument("--app-root", type=Path, default=ROOT)
    database = create.add_mutually_exclusive_group(required=True)
    database.add_argument("--sqlite", type=Path)
    database.add_argument("--postgres", action="store_true", help="Use local libpq environment and pg_dump")
    registry = create.add_mutually_exclusive_group(required=True)
    registry.add_argument("--registry", type=Path)
    registry.add_argument("--without-registry", action="store_true", help="Explicitly record no package registry")
    create.add_argument("--writers-stopped", action="store_true")
    verify = sub.add_parser("verify", help="Check bundle integrity; this is not an application restore rehearsal")
    verify.add_argument("bundle", type=Path)
    restore = sub.add_parser("restore", help="Materialize a separate copy; never start services or import into PostgreSQL")
    restore.add_argument("bundle", type=Path)
    restore.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            result = create_bundle(args.destination, app_root=args.app_root, sqlite_path=args.sqlite,
                                   registry=args.registry, writers_stopped=args.writers_stopped)
        elif args.command == "verify":
            result = verify_bundle(args.bundle)
        else:
            result = restore_bundle(args.bundle, args.destination)
    except (RecoveryError, OSError, sqlite3.Error, tarfile.TarError, KeyError, TypeError, ValueError, AttributeError) as exc:
        message = str(exc) if isinstance(exc, RecoveryError) else "Invalid or inaccessible recovery input; private details withheld"
        parser.exit(1, f"Recovery refused: {message}\n")
    print(f"{args.command}: bundle integrity checked; {result['database']['engine']}; application {result['application_commit']}")
    print("Application recovery is unverified until a separate restore is opened and checked. No services were started.")
    if result["database"]["engine"] == "postgresql":
        print("PostgreSQL requires an explicit restore into a new empty database; see docs/BACKUP_RECOVERY.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
