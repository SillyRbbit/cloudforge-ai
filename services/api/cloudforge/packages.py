"""Local certification release catalog and operator commands. No learner mutations."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

from .content_registry import read_cka_releases
from .package_store import PackageStore
from .package_validation import parse_object


def registry_path():
    default = Path(__file__).resolve().parents[3] / ".data" / "certification-packages.sqlite3"
    return Path(os.environ.get("CLOUDFORGE_PACKAGE_REGISTRY", default))


class CkaArchive:
    """Apply the existing publication checks to the exact raw bytes used by the learner API."""

    def __init__(self):
        packs, self.active, self.digests = read_cka_releases()
        self.packs = {p["revision"]: p for p in packs}

    def metadata(self, revision):
        pack = self.packs[revision]
        return {
            "vendor_id": "cncf", "certification_id": "cka", "exam_version": pack["curriculum_revision"],
            "package_revision": revision, "title": "Certified Kubernetes Administrator",
            "digest": self.digests[revision], "curriculum_revision": pack["curriculum_revision"],
        }

    def exact(self, exam_version, revision):
        result = self.metadata(revision)
        if result["exam_version"] != exam_version:
            raise KeyError("CKA release")
        return result

    def activity(self, exam_version, revision, identifier):
        self.exact(exam_version, revision)
        pack = self.packs[revision]
        for lesson in pack["lessons"]:
            if lesson["id"] == identifier:
                content = {key: lesson[key] for key in ("title", "subtitle", "sections", "sources")}
                return dict(id=identifier, kind="lesson", revision=lesson["revision"], content=content)
        for question in pack["questions"]:
            if question["id"] == identifier:
                content = {key: question[key] for key in ("prompt", "options")}
                return dict(id=identifier, kind="question", revision=question["revision"], content=content)
        raise KeyError("CKA activity")


def catalog(path):
    from .package_store import read_catalog
    archive = CkaArchive()
    custom = read_catalog(path)
    releases = [archive.metadata(rev) for rev in archive.packs]
    # CKA activation belongs to the existing validated content-pack publication workflow.
    active = [{**archive.metadata(archive.active), "generation": None}]
    return {"releases": releases + custom["releases"], "active": active + custom["active"]}


def read_policy(path):
    if path is None:
        raise ValueError("Operator writes require --policy with the trusted vendor source hosts.")
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("Source policy exceeds 64 KiB.")
    data = parse_object(raw, "source policy")
    if not data or not all(isinstance(hosts, list) and hosts and
                           all(isinstance(h, str) and h and h == h.lower() and h.isascii()
                               and all(c.isalnum() or c in '.-' for c in h) for h in hosts) for hosts in data.values()):
        raise ValueError("Expected a vendor to exact lowercase HTTPS host list policy.")
    return data


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--registry", type=Path, default=registry_path())
    cli.add_argument("--policy", type=Path, help="Local operator source-host policy JSON")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    commands.add_parser("import").add_argument("bundle", type=Path)
    for name in ("validate", "review", "publish"):
        command = commands.add_parser(name)
        command.add_argument("candidate")
        if name == "review":
            command.add_argument("--digest", required=True)
            command.add_argument("--role", required=True, choices=("technical", "editorial"))
            command.add_argument("--reviewer", required=True)
            command.add_argument("--evidence", required=True)
    for name in ("activate", "show", "activity"):
        command = commands.add_parser(name)
        command.add_argument("vendor")
        command.add_argument("certification")
        command.add_argument("exam")
        command.add_argument("revision", type=int)
        if name == "activate":
            command.add_argument("--expected-generation", required=True, type=int)
        if name == "activity":
            command.add_argument("activity")
    return cli


def run(args):
    if args.command == "list":
        return catalog(args.registry)
    if args.command in {"show", "activity", "activate"}:
        key = (args.vendor, args.certification, args.exam, args.revision)
        if key[:2] == ("cncf", "cka"):
            if args.command == "activate":
                raise ValueError("Use the existing CKA content-pack publication workflow for this edition.")
            archive = CkaArchive()
            return archive.exact(*key[2:]) if args.command == "show" else archive.activity(*key[2:], args.activity)
        if args.command != "activate":
            if not args.registry.exists():
                raise KeyError("release")
            store = PackageStore(args.registry, {})
            return store.get(*key) if args.command == "show" else store.read_public_activity(*key, args.activity)
    store = PackageStore(args.registry, read_policy(args.policy))
    if args.command == "import":
        return {"candidate": store.stage(args.bundle)}
    if args.command == "validate":
        return store.validate(args.candidate)
    if args.command == "review":
        return store.review(args.candidate, args.role, args.reviewer, args.evidence, args.digest)
    if args.command == "publish":
        return store.publish(args.candidate)
    return store.activate(*key, args.expected_generation)


def main():
    args = parser().parse_args()
    try:
        value = run(args)
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        print(f"Package operation failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(value, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
