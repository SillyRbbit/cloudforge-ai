"""Compare two local generic certification bundles using their validated manifests."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/api"))
from cloudforge import package_validation as validation
from cloudforge.package_store import KEY, _read_bundle
from scripts.terraform_course import POLICY as TERRAFORM_POLICY


PACKAGES = ROOT / "packages/certifications"
SOURCE_POLICY = {"microsoft": ["learn.microsoft.com"], **TERRAFORM_POLICY}


class ComparisonError(ValueError):
    """Safe operator message without validator input or grading data."""


@dataclass
class Release:
    manifest: dict
    digest: str
    blobs: dict

    def identity(self):
        return {**{field: self.manifest[field] for field in KEY}, "manifest_sha256": self.digest}

    def source_pins(self, ids):
        return {key: self.manifest["sources"][key] for key in ids}

    def curriculum(self):
        graph = self.manifest["curriculum"]
        return {**graph, "source_ids": self.source_pins(graph["source_ids"])}

    def lesson_order(self, activity):
        if activity["kind"] == "question" or self.manifest.get("study_path"):
            return [key for key in activity["prerequisite_ids"] if self.manifest["activities"][key]["kind"] == "lesson"]
        return []

    def asset(self, digest, private):
        if digest is None:
            return None
        obj = json.loads(self.blobs[digest])
        if private and "correct_option_ids" in obj:
            obj["correct_option_ids"] = sorted(obj["correct_option_ids"])
        return obj


def load(edition, revision):
    vendor, cert, exam = edition
    if not (validation.ID.fullmatch(vendor) and validation.ID.fullmatch(cert) and validation.VERSION.fullmatch(exam)):
        raise ComparisonError("Invalid vendor, certification or exam identifier.")
    if not 1 <= revision <= validation.MAX_SAFE_INTEGER:
        raise ComparisonError("Use a positive package revision in the supported integer range.")
    if vendor not in SOURCE_POLICY:
        raise ComparisonError("Unsupported vendor for checked-in generic packages.")
    path = PACKAGES.joinpath(*edition, f"r{revision}")
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        raise ComparisonError(f"Cannot resolve the package directory for revision {revision}.") from None
    if resolved != path:
        raise ComparisonError("Package paths must not contain symbolic links.")
    if not path.is_dir():
        raise ComparisonError(f"Checked-in package directory for revision {revision} is missing.")
    try:
        descriptor, blobs = _read_bundle(path)
        manifest, digest = validation.validate_bundle(descriptor, blobs, SOURCE_POLICY)
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        # Never forward a validator diagnostic: some identify the failing private blob.
        reason = {
            "Referenced and supplied blobs differ": "missing referenced asset or unexpected blob",
            "Blob digest does not match its filename": "asset bytes differ from the declared digest",
            "Package descriptor does not match the version 1 schema": "invalid or unsupported descriptor format",
        }.get(str(exc), "package, asset or source-policy validation failed")
        raise ComparisonError(f"Cannot compare revision {revision}: {reason}.") from None
    if tuple(manifest[k] for k in KEY) != (*edition, revision):
        raise ComparisonError(f"The descriptor identity does not match the requested edition and revision {revision}.")
    return Release(manifest, digest, blobs)


def changed_fields(left, right, key):
    a, b = (r.manifest["activities"][key] for r in (left, right))
    fields = [f for f in ("kind", "revision", "strategy_id", "validator_id", "mapping_note") if a.get(f) != b.get(f)]
    if any(set(a[f]) != set(b[f]) for f in ("direct_objective_ids", "supporting_objective_ids")):
        fields.append("objective_mapping")
    if left.source_pins(a["source_ids"]) != right.source_pins(b["source_ids"]):
        fields.append("source_pins")
    if a["prerequisite_ids"] != b["prerequisite_ids"] and (
        set(a["prerequisite_ids"]) != set(b["prerequisite_ids"]) or left.lesson_order(a) != right.lesson_order(b)
    ):
        fields.append("prerequisites")
    for field, label in (("content_sha256", "public_content"), ("private_grading_sha256", "private_grading")):
        old, new = a.get(field), b.get(field)
        private = label == "private_grading"
        if old != new and left.asset(old, private) != right.asset(new, private):
            fields.append(label)
    return fields


def compare(left, right):
    a, b = left.manifest, right.manifest
    release_fields = [f for f in ("package_revision", "title", "attribution", "authoring_provenance",
                                  "study_path", "sources") if a.get(f) != b.get(f)]
    if left.curriculum() != right.curriculum():
        release_fields.append("curriculum")
    old, new = a["activities"].keys(), b["activities"].keys()
    changed = {}
    for key in sorted(old & new):
        fields = changed_fields(left, right, key)
        if fields:
            changed[key] = fields
    return dict(version=1, before=left.identity(), after=right.identity(), release_changes=release_fields,
                activities=dict(added=sorted(new - old), removed=sorted(old - new), changed=changed))


def display(report):
    for direction in ("before", "after"):
        identity = report[direction]
        print(f"{direction.capitalize():6} {' / '.join(str(identity[k]) for k in KEY)}  {identity['manifest_sha256']}")
    print("Release changes:", ", ".join(report["release_changes"]) or "none")
    for action, items in report["activities"].items():
        print(f"{action.capitalize()} ({len(items)})")
        for key in list(items)[:8]:
            detail = " · " + ", ".join(items[key]) if action == "changed" else ""
            print(f"  {key}{detail}")
        if len(items) > 8:
            print(f"  … {len(items) - 8} more (use --json for all IDs)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("vendor", "certification", "exam"):
        parser.add_argument(name)
    parser.add_argument("before", type=int)
    parser.add_argument("after", type=int)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    edition = (args.vendor, args.certification, args.exam)
    try:
        left = load(edition, args.before)
        right = left if args.before == args.after else load(edition, args.after)
        result = compare(left, right)
    except ComparisonError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, sort_keys=True, indent=2))
    else:
        display(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
