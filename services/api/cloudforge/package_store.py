"""Local operator-owned certification registry. Its database is separate from learner state."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from uuid import uuid4

from .authoring_adapter import require_independent_review
from . import package_validation as validation


APPLICATION_ID = 0x4346504B  # CFPK
STORE_VERSION = 1
HEX_DIGEST = re.compile(r"[0-9a-f]{64}")
SCOPE = ("vendor_id", "certification_id", "exam_version")
KEY = (*SCOPE, "package_revision")
PUBLIC = (*KEY, "title", "curriculum_revision", "digest")
SCHEMA = (
    """CREATE TABLE stages (
        id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, descriptor BLOB NOT NULL)""",
    """CREATE TABLE staged_blobs (
        stage TEXT NOT NULL REFERENCES stages(id), digest TEXT NOT NULL, payload BLOB NOT NULL,
        PRIMARY KEY (stage, digest))""",
    """CREATE TABLE reviews (
        stage TEXT NOT NULL REFERENCES stages(id), digest TEXT NOT NULL, policy TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('technical', 'editorial')), reviewer TEXT NOT NULL,
        evidence TEXT NOT NULL, recorded_at TEXT NOT NULL,
        PRIMARY KEY (digest, policy, role),
        UNIQUE (digest, policy, reviewer))""",
    """CREATE TABLE releases (
        vendor_id TEXT NOT NULL, certification_id TEXT NOT NULL, exam_version TEXT NOT NULL,
        package_revision INTEGER NOT NULL, title TEXT NOT NULL, curriculum_revision TEXT NOT NULL,
        digest TEXT NOT NULL, stage TEXT NOT NULL REFERENCES stages(id), policy TEXT NOT NULL,
        PRIMARY KEY (vendor_id, certification_id, exam_version, package_revision))""",
    """CREATE TABLE public_activities (
        stage TEXT NOT NULL, activity TEXT NOT NULL, kind TEXT NOT NULL,
        revision INTEGER NOT NULL, blob TEXT NOT NULL, PRIMARY KEY (stage,activity),
        FOREIGN KEY (stage,blob) REFERENCES staged_blobs(stage,digest))""",
    """CREATE TABLE version_bindings (
        vendor_id TEXT NOT NULL, certification_id TEXT NOT NULL, exam_version TEXT NOT NULL,
        kind TEXT NOT NULL, local_id TEXT NOT NULL, version TEXT NOT NULL, digest TEXT NOT NULL,
        PRIMARY KEY (vendor_id, certification_id, exam_version, kind, local_id, version))""",
    """CREATE TABLE defaults (
        vendor_id TEXT NOT NULL, certification_id TEXT NOT NULL, exam_version TEXT NOT NULL,
        package_revision INTEGER NOT NULL, generation INTEGER NOT NULL,
        PRIMARY KEY (vendor_id, certification_id, exam_version),
        FOREIGN KEY (vendor_id, certification_id, exam_version, package_revision)
          REFERENCES releases(vendor_id, certification_id, exam_version, package_revision))""",
)
EXACT_RELEASE = """SELECT * FROM releases WHERE vendor_id=? AND certification_id=?
                   AND exam_version=? AND package_revision=?"""


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _fingerprint(value):
    """Private deterministic key for validated registry bindings, separate from the JCS release digest."""
    return _hash(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode())


def _fingerprint_bundle(descriptor, blobs):
    return _fingerprint([_hash(descriptor), sorted((name, _hash(data)) for name, data in blobs.items())])


@contextmanager
def _directory(name, parent=None):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(name, flags, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _read_file(fd, name, maximum):
    # Nonblocking open prevents a swapped FIFO from hanging the importer. fstat and read
    # operate on the same descriptor, including when a directory entry is concurrently renamed.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    initial = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if not stat.S_ISREG(initial.st_mode):
        raise ValueError("Bundle entries must be regular files")
    with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o111:
            raise ValueError("Expected a regular, non-executable, single-link bundle file")
        if (initial.st_dev, initial.st_ino) != (info.st_dev, info.st_ino):
            raise ValueError("Bundle entry changed while importing")
        if info.st_size > maximum:
            raise ValueError("Bundle byte limit exceeded")
        data = stream.read(maximum + 1)
        if len(data) > maximum or len(data) != info.st_size:
            raise ValueError("Bundle size changed or exceeded the byte limit")
        return data


def _read_bundle(path):
    try:
        with _directory(path) as root:
            with os.scandir(root) as entries:
                root_names = set()
                for entry in entries:
                    if entry.name not in ("descriptor.json", "blobs"):
                        raise ValueError("Unexpected entry at bundle root")
                    root_names.add(entry.name)
            if root_names != {"descriptor.json", "blobs"}:
                raise ValueError("Bundle must contain descriptor.json and blobs/")
            descriptor = _read_file(root, "descriptor.json", validation.MAX_DESCRIPTOR_BYTES)
            blobs = {}
            budget = validation.MAX_BUNDLE_BYTES - len(descriptor)
            with _directory("blobs", root) as blob_dir, os.scandir(blob_dir) as entries:
                for entry in entries:
                    if not HEX_DIGEST.fullmatch(entry.name) or len(blobs) >= validation.MAX_BLOBS:
                        raise ValueError("Invalid blob filename or file count")
                    data = _read_file(blob_dir, entry.name, min(budget, validation.MAX_BLOB_BYTES))
                    if _hash(data) != entry.name:
                        raise ValueError("Blob digest does not match its filename")
                    blobs[entry.name] = data
                    budget -= len(data)
            return descriptor, blobs
    except OSError as exc:
        raise ValueError("Cannot safely open local package bundle") from exc


def _public(row):
    return {field: row[field] for field in PUBLIC}


def _required(row, name):
    if row is None:
        raise KeyError(name)
    return row


def _bindings(manifest):
    # Changes to a source definition also change the material it substantiates.
    def bound(value):
        sources = {key: manifest["sources"][key] for key in value["source_ids"]}
        return _fingerprint([value, sources])
    curriculum = manifest["curriculum"]
    yield "curriculum", "", curriculum["revision"], bound(curriculum)
    for local_id, activity in manifest["activities"].items():
        yield "activity", local_id, str(activity["revision"]), bound(activity)


class PackageStore:
    def __init__(self, path, trusted_sources):
        self.path = Path(path).absolute()
        self.trusted_sources = trusted_sources

    @contextmanager
    def _connection(self, *, write=False):
        path = self.path
        if write:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            # Only initialize a new/empty file. Never open an existing database in a
            # way that would change its permissions, journal mode, or application ID.
            fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW, 0o600)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError("Registry must be a private regular file")
                # Inspect the header before SQLite can acquire write locks or recover journals in a
                # foreign file. The registry uses SQLite's default rollback journal.
                if info.st_size:
                    header = os.read(fd, 100)
                    if header[:16] != b"SQLite format 3\x00" or int.from_bytes(header[68:72], "big") != APPLICATION_ID:
                        raise ValueError("Unrecognized certification package registry")
            finally:
                os.close(fd)
        elif not path.exists():
            raise KeyError("registry")
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_nlink != 1:
            raise ValueError("Registry must be a private regular file owned by the operator")
        uri = path.as_uri() + ("?mode=rw" if write else "?mode=ro")
        db = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if app_id == 0 and version == 0 and write and not db.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone():
                for statement in SCHEMA:
                    db.execute(statement)
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={STORE_VERSION}")
            elif app_id != APPLICATION_ID or version != STORE_VERSION:
                raise ValueError("Unrecognized or unsupported certification package registry")
            yield db
            db.commit()
        finally:
            db.close()  # Any failed transaction rolls back, including transactional DDL.

    def stage(self, bundle_dir):
        descriptor, blobs = _read_bundle(bundle_dir)
        fingerprint = _fingerprint_bundle(descriptor, blobs)
        with self._connection(write=True) as db:
            previous = db.execute("SELECT id FROM stages WHERE fingerprint=?", (fingerprint,)).fetchone()
            if previous:
                return previous["id"]
            stage = str(uuid4())
            db.execute("INSERT INTO stages VALUES (?,?,?)", (stage, fingerprint, descriptor))
            db.executemany("INSERT INTO staged_blobs VALUES (?,?,?)",
                           ((stage, digest, data) for digest, data in blobs.items()))
            return stage

    def _validated(self, db, stage):
        row = _required(db.execute("SELECT descriptor, fingerprint FROM stages WHERE id=?", (stage,)).fetchone(), "stage")
        blobs = dict(db.execute("SELECT digest,payload FROM staged_blobs WHERE stage=?", (stage,)))
        if _fingerprint_bundle(row["descriptor"], blobs) != row["fingerprint"]:
            raise ValueError("Staged package bytes have changed")
        manifest, digest = validation.validate_bundle(row["descriptor"], blobs, self.trusted_sources)
        return manifest, digest

    @staticmethod
    def _metadata(manifest, digest):
        return {**{field: manifest[field] for field in KEY}, "title": manifest["title"],
                "curriculum_revision": manifest["curriculum"]["revision"], "digest": digest}

    def _policy(self, manifest):
        hosts = self.trusted_sources.get(manifest["vendor_id"], [])
        return _fingerprint([validation.POLICY_VERSION, manifest["vendor_id"], sorted(set(hosts))])

    def validate(self, stage):
        with self._connection() as db:
            manifest, digest = self._validated(db, stage)
            return self._metadata(manifest, digest)

    def review(self, stage, role, reviewer, evidence, expected_digest):
        if role not in ("technical", "editorial") or not isinstance(reviewer, str) or not isinstance(evidence, str):
            raise ValueError("Review needs a valid role, reviewer identity and evidence")
        reviewer = reviewer.strip().casefold()
        evidence = evidence.strip()
        if not reviewer or len(reviewer) > 120 or not evidence or len(evidence) > 4000:
            raise ValueError("Review needs a reviewer identity and evidence within the size limits")
        with self._connection(write=True) as db:
            manifest, digest = self._validated(db, stage)
            if digest != expected_digest:
                raise ValueError("Review digest does not match this package")
            require_independent_review(manifest, digest, role, reviewer, evidence)
            policy = self._policy(manifest)
            existing = db.execute("SELECT * FROM reviews WHERE digest=? AND policy=? AND role=?",
                                  (digest, policy, role)).fetchone()
            if existing and (existing["reviewer"], existing["evidence"]) != (reviewer, evidence):
                raise ValueError("An immutable review for this role already exists")
            if not existing:
                try:
                    db.execute("INSERT INTO reviews VALUES (?,?,?,?,?,?,?)",
                               (stage, digest, policy, role, reviewer, evidence, datetime.now(timezone.utc).isoformat()))
                except sqlite3.IntegrityError as exc:
                    raise ValueError("Technical and editorial review require distinct reviewers") from exc
            return {"stage": stage, "digest": digest, "role": role, "reviewer": reviewer, "policy": policy}

    def _check_reviews(self, db, digest, policy, manifest):
        reviews = db.execute("SELECT role,reviewer,evidence FROM reviews WHERE digest=? AND policy=?",
                             (digest, policy)).fetchall()
        if {row["role"] for row in reviews} != {"technical", "editorial"}:
            raise ValueError("Publication requires technical and editorial reviews for the current digest and policy")
        for row in reviews:
            require_independent_review(manifest, digest, row["role"], row["reviewer"], row["evidence"])

    def publish(self, stage):
        with self._connection(write=True) as db:
            manifest, digest = self._validated(db, stage)
            policy = self._policy(manifest)
            self._check_reviews(db, digest, policy, manifest)
            fields = self._metadata(manifest, digest)
            key = tuple(fields[k] for k in KEY)
            existing = db.execute(EXACT_RELEASE, key).fetchone()
            if existing:
                if existing["digest"] != digest:
                    raise ValueError("Different bytes already occupy this release identity")
                return _public(existing)
            for kind, local_id, version, bound_digest in _bindings(manifest):
                bind_key = (*key[:3], kind, local_id, version)
                db.execute("INSERT OR IGNORE INTO version_bindings VALUES (?,?,?,?,?,?,?)", (*bind_key, bound_digest))
                stored = db.execute("""SELECT digest FROM version_bindings WHERE vendor_id=? AND certification_id=?
                         AND exam_version=? AND kind=? AND local_id=? AND version=?""", bind_key).fetchone()[0]
                if stored != bound_digest:
                    raise ValueError(f"Published {kind} revision cannot change")
            db.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)",
                       (*key, fields["title"], fields["curriculum_revision"], digest, stage, policy))
            db.executemany("INSERT INTO public_activities VALUES (?,?,?,?,?)",
                           ((stage, ident, a["kind"], a["revision"], a["content_sha256"])
                            for ident, a in manifest["activities"].items()))
            return fields

    def activate(self, vendor, certification, exam_version, revision, expected_generation):
        if type(expected_generation) is not int or expected_generation < 0:
            raise ValueError("Expected generation must be a nonnegative integer")
        scope = (vendor, certification, exam_version)
        with self._connection(write=True) as db:
            release = _required(db.execute(EXACT_RELEASE, (*scope, revision)).fetchone(), "release")
            previous = db.execute("""SELECT * FROM defaults WHERE vendor_id=? AND certification_id=?
                                   AND exam_version=?""", scope).fetchone()
            generation = previous["generation"] if previous else 0
            if generation != expected_generation:
                raise ValueError("Stale activation generation")
            manifest, digest = self._validated(db, release["stage"])
            if digest != release["digest"]:
                raise ValueError("Stored release digest has changed")
            self._check_reviews(db, digest, self._policy(manifest), manifest)
            if not previous or previous["package_revision"] != revision:
                generation += 1
                db.execute("""INSERT INTO defaults VALUES (?,?,?,?,?)
                           ON CONFLICT(vendor_id,certification_id,exam_version) DO UPDATE SET
                           package_revision=excluded.package_revision, generation=excluded.generation""",
                           (*scope, revision, generation))
            return {**_public(release), "generation": generation}

    def get(self, vendor, certification, exam_version, revision):
        with self._connection() as db:
            row = db.execute(EXACT_RELEASE, (vendor, certification, exam_version, revision)).fetchone()
            return _public(_required(row, "release"))

    def read_public_activity(self, vendor, certification, exam_version, revision, activity_id):
        with self._connection() as db:
            release = _required(db.execute(EXACT_RELEASE, (vendor, certification, exam_version, revision)).fetchone(), "release")
            row = db.execute("""SELECT a.activity, a.kind, a.revision, a.blob, b.payload FROM public_activities a
                             JOIN staged_blobs b ON b.stage=a.stage AND b.digest=a.blob
                             WHERE a.stage=? AND a.activity=?""", (release["stage"], activity_id)).fetchone()
            _required(row, "activity")
            if _hash(row["payload"]) != row["blob"]:
                raise ValueError("Stored public activity bytes have changed")
            return {"id": row["activity"], "kind": row["kind"], "revision": row["revision"],
                    "content": json.loads(row["payload"])}

    def _published_manifest(self, db, identity):
        release = _required(db.execute(EXACT_RELEASE, identity).fetchone(), "release")
        row = db.execute("SELECT descriptor FROM stages WHERE id=?", (release["stage"],)).fetchone()
        if row is None:
            raise ValueError("Missing published descriptor")
        manifest = validation.parse_object(row["descriptor"], "published descriptor").get("manifest")
        if not isinstance(manifest, dict) or validation.manifest_digest(manifest) != release["digest"]:
            raise ValueError("Published manifest digest has changed")
        if self._metadata(manifest, release["digest"]) != _public(release):
            raise ValueError("Published release identity has changed")
        return release, manifest

    @staticmethod
    def _asset(db, stage, digest):
        row = db.execute("SELECT payload FROM staged_blobs WHERE stage=? AND digest=?", (stage, digest)).fetchone()
        if row is None or _hash(row["payload"]) != digest:
            raise ValueError("Published activity bytes are missing or have changed")
        return validation.parse_object(row["payload"], "published activity")

    def read_course(self, vendor, certification, exam_version, revision):
        """Read a published edition's public teaching materials in one registry snapshot."""
        with self._connection() as db:
            release, manifest = self._published_manifest(db, (vendor, certification, exam_version, revision))
            activities = {}
            payloads = {}
            for key, spec in manifest["activities"].items():
                digest = spec["content_sha256"]
                if digest not in payloads:
                    payloads[digest] = self._asset(db, release["stage"], digest)
                public = {field: spec[field] for field in (
                    "kind", "revision", "prerequisite_ids", "direct_objective_ids", "supporting_objective_ids",
                )}
                if spec["kind"] == "question":
                    public.update(strategy_id=spec["strategy_id"], validator_id=spec["validator_id"])
                if "study_path" in manifest and spec["kind"] == "lesson":
                    public["sources"] = [{"id": source_id, "url": manifest["sources"][source_id]["url"],
                                          "revision": manifest["sources"][source_id]["revision"]}
                                         for source_id in spec["source_ids"]]
                activities[key] = {**public, "content": payloads[digest]}
            outline = {"metadata": _public(release), "curriculum": manifest["curriculum"], "activities": activities}
            if "study_path" in manifest:
                outline["study_path"] = manifest["study_path"]
            return outline

    def read_grading(self, vendor, certification, exam_version, revision, question_id):
        """Server-only grading material for one question from an exact published release."""
        with self._connection() as db:
            release, manifest = self._published_manifest(db, (vendor, certification, exam_version, revision))
            question = manifest["activities"].get(question_id)
            if question is None or question["kind"] != "question":
                raise KeyError("question")
            return self._asset(db, release["stage"], question["private_grading_sha256"])

    def list_releases(self):
        return read_catalog(self.path)["releases"]

    def list_active(self):
        return read_catalog(self.path)["active"]


def read_catalog(path):
    """Read published metadata and its defaults from a single SQLite snapshot."""
    store = PackageStore(path, {})
    # lstat distinguishes an absent registry from a broken link at the configured path.
    try:
        store.path.lstat()
    except FileNotFoundError:
        return {"releases": [], "active": []}
    with store._connection() as db:
        releases = [_public(row) for row in db.execute(
            "SELECT * FROM releases ORDER BY vendor_id, certification_id, exam_version, package_revision")]
        active = [{**_public(row), "generation": row["generation"]} for row in db.execute("""
            SELECT releases.*, defaults.generation FROM defaults JOIN releases
            USING (vendor_id, certification_id, exam_version, package_revision)
            ORDER BY vendor_id, certification_id, exam_version""")]
        return {"releases": releases, "active": active}
