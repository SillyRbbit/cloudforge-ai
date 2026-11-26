"""Install a repository-reviewed AI-103 course release in a private local operator registry."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/api"))

from cloudforge.package_store import PackageStore
from cloudforge.packages import registry_path

EDITION = ("microsoft", "ai-103", "2026-04-16")
SOURCE = ROOT / "packages/certifications/microsoft/ai-103/2026-04-16"
POLICY = {"microsoft": ["learn.microsoft.com"]}


def install(path, revision=1):
    if revision not in (1, 2, 3):
        raise ValueError("Choose a reviewed AI-103 package revision (1, 2 or 3).")
    # The attestations belong to this checked-in release. A submitted descriptor
    # cannot supply reviewers or choose the source policy.
    record = json.loads((SOURCE / f"r{revision}-reviews.json").read_text(encoding="utf-8"))
    store = PackageStore(path, POLICY)
    stage = store.stage(SOURCE / f"r{revision}")
    expected = record["manifest_sha256"]
    validated = store.validate(stage)
    if (validated["vendor_id"], validated["certification_id"], validated["exam_version"],
            validated["package_revision"], validated["digest"]) != (*EDITION, revision, expected):
        raise ValueError("The package differs from the reviewed AI-103 release.")
    for role in ("technical", "editorial"):
        attestation = record[role]
        store.review(stage, role, attestation["reviewer"], attestation["evidence"], expected)
    release = store.publish(stage)
    current = next((row for row in store.list_active()
                    if (row["vendor_id"], row["certification_id"], row["exam_version"]) == EDITION), None)
    if current is None or current["package_revision"] < revision:
        generation = current["generation"] if current else 0
        try:
            current = store.activate(*EDITION, revision, expected_generation=generation)
        except ValueError:
            # Another installer may have activated the same reviewed release.
            current = next((row for row in store.list_active()
                            if (row["vendor_id"], row["certification_id"], row["exam_version"]) == EDITION
                            and row["digest"] == release["digest"]), None)
            if current is None:
                raise
    return {"release": release, "active_revision": current["package_revision"], "generation": current["generation"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=registry_path())
    parser.add_argument("--revision", type=int, choices=(1, 2, 3), default=1,
                        help="Install this reviewed release and advance an older edition default.")
    args = parser.parse_args()
    try:
        print(json.dumps(install(args.registry, args.revision), ensure_ascii=False))
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        sys.exit(f"AI-103 installation failed: {error}")
