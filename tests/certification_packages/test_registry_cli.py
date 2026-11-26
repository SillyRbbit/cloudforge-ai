"""Exercise the local package operator boundary in separate processes and disposable stores."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
API = ROOT / "services/api"
PRIVATE_RATIONALE = "Private fixture rationale used only by the assessor."
PRIVATE_FIELDS = {"private_grading_sha256", "correct_option_id", "answer", "explanation"}
VENDOR = "fixture-vendor"
SOURCE_HOST = "syllabus.example.test"


def json_bytes(data):
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")


def candidate(directory, certification, revision=1, curriculum="outline-a"):
    """All candidates intentionally reuse their local domain, objective and activity IDs."""
    blobs = directory / "blobs"
    blobs.mkdir(parents=True)

    def put(data):
        digest = sha256(data).hexdigest()
        (blobs / digest).write_bytes(data)
        return digest

    common = {
        "source_ids": ["outline"],
        "direct_objective_ids": ["identify"],
        "supporting_objective_ids": [],
        "mapping_note": "Direct check of the fixture outline.",
        "revision": revision,
    }
    manifest = {
        "purpose": "release-candidate", "vendor_id": VENDOR,
        "certification_id": certification, "exam_version": "2026", "package_revision": revision,
        "title": "Package " + certification, "attribution": "Original local verification fixture.",
        "sources": {"outline": {
            "url": f"https://{SOURCE_HOST}/{curriculum}", "revision": curriculum,
            "sha256": put(("Reviewed synthetic outline " + curriculum).encode()),
        }},
        "curriculum": {
            "revision": curriculum, "source_ids": ["outline"],
            "domains": {"domain": {"title": "Identification", "weight_percent": 100,
                                   "objectives": {"identify": "Identify the blue label."}}},
        },
        "activities": {
            "read": {**common, "kind": "lesson", "prerequisite_ids": [],
                     "content_sha256": put(json_bytes({
                         "title": "Reading labels", "body": f"Read the {certification} card from {curriculum}.",
                         "learning_outcome": "Identify the named color.", "worked_example": "A blue card is labeled blue.",
                     }))},
            "check": {**common, "kind": "question", "prerequisite_ids": ["read"],
                      "strategy_id": "single-select-v1", "validator_id": "answer-key-v1",
                      "content_sha256": put(json_bytes({
                          "prompt": "Which label describes the blue card?",
                          "options": [{"id": "blue", "text": "Blue"}, {"id": "red", "text": "Red"}],
                      })),
                      "private_grading_sha256": put(json_bytes({
                          "correct_option_id": "blue", "explanation": PRIVATE_RATIONALE,
                      }))},
        },
    }
    descriptor = {"descriptor_version": 1, "manifest": manifest, "review_refs": {}}
    (directory / "descriptor.json").write_bytes(json_bytes(descriptor))
    return descriptor


@pytest.fixture
def operator(tmp_path):
    store = tmp_path / "catalog.sqlite3"
    policy = tmp_path / "allowed-sources.json"
    policy.write_bytes(json_bytes({VENDOR: [SOURCE_HOST]}))
    env = {**os.environ, "PYTHONPATH": str(API)}

    def run(*args, success=True):
        proc = subprocess.run(
            [sys.executable, "-m", "cloudforge.packages", "--registry", str(store),
             "--policy", str(policy), *map(str, args)],
            cwd=tmp_path, env=env, text=True, capture_output=True, timeout=30,
        )
        assert PRIVATE_RATIONALE not in proc.stdout + proc.stderr
        if success is None:
            return proc
        if success:
            assert proc.returncode == 0, proc.stderr
            result = json.loads(proc.stdout)
            for field in PRIVATE_FIELDS:
                assert f'"{field}":' not in proc.stdout
            return result
        assert proc.returncode != 0, proc.stdout
        assert "Traceback" not in proc.stderr
    return run


def checked(operator, directory):
    stage = operator("import", directory)["candidate"]
    digest = operator("validate", stage)["digest"]
    assert len(digest) == 64
    return stage, digest


def review_args(stage, digest, role, reviewer):
    return ("review", stage, "--role", role, "--reviewer", reviewer, "--digest", digest,
            "--evidence", "Checked source and rubric against this fixture.")


def approve(operator, stage, digest):
    operator(*review_args(stage, digest, "technical", "casey"))
    operator(*review_args(stage, digest, "editorial", "jordan"))


def test_exact_legacy_lookup_remains_compatible(operator):
    pack_dir = API / "cloudforge/content_packs"
    index = json.loads((pack_dir / "index.json").read_bytes())
    assert [p["revision"] for p in index["packs"]] == [1, 2, 3, 4]
    for pack in index["packs"]:
        result = operator("show", "cncf", "cka", "v1.37", pack["revision"])
        raw = (pack_dir / pack["file"]).read_bytes()
        assert result["digest"] == pack["sha256"] == sha256(raw).hexdigest()
        assert result["package_revision"] == pack["revision"]
        question = next(q for q in json.loads(raw)["questions"] if q["id"] == "cka-contexts-q01")
        saved = operator("activity", "cncf", "cka", "v1.37", pack["revision"], question["id"])
        assert saved["revision"] == question["revision"]
        assert saved["content"]["prompt"] == question["prompt"]
    operator("show", "cncf", "cka", "different-exam", 4, success=False)


def test_publish_then_switch_defaults_without_rebinding_historical_releases(operator, tmp_path):
    releases = {}
    for cert, rev, outline in [("first", 1, "outline-a"), ("second", 1, "outline-a"), ("first", 2, "outline-b")]:
        directory = tmp_path / f"{cert}-{rev}"
        candidate(directory, cert, rev, outline)
        stage, digest = checked(operator, directory)
        approve(operator, stage, digest)
        # Two independent publisher processes can retry the same immutable candidate.
        with ThreadPoolExecutor(max_workers=2) as pool:
            published = list(pool.map(lambda _: operator("publish", stage), range(2)))
        assert [p["digest"] for p in published] == [digest, digest]
        releases[(cert, rev)] = digest

    def activate(revision):
        return operator("activate", VENDOR, "first", "2026", revision, "--expected-generation", 0, success=None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        raced = list(pool.map(activate, [1, 2]))
    assert sum(proc.returncode == 0 for proc in raced) == 1
    winner = 1 if raced[0].returncode == 0 else 2
    other = 3 - winner
    assert operator("activate", VENDOR, "first", "2026", other, "--expected-generation", 1)["generation"] == 2
    assert operator("activate", VENDOR, "first", "2026", winner, "--expected-generation", 2)["generation"] == 3
    operator("activate", VENDOR, "first", "2026", other, "--expected-generation", 1, success=False)
    assert operator("activate", VENDOR, "second", "2026", 1, "--expected-generation", 0)["generation"] == 1
    rows = [r for r in operator("list")["releases"] if r["vendor_id"] == VENDOR]
    assert {(r["certification_id"], r["package_revision"]): r["digest"] for r in rows} == releases
    for (cert, rev), digest in releases.items():
        assert operator("show", VENDOR, cert, "2026", rev)["digest"] == digest
        activity = operator("activity", VENDOR, cert, "2026", rev, "read")
        outline = "outline-a" if rev == 1 else "outline-b"
        assert activity["revision"] == rev and activity["content"]["body"] == f"Read the {cert} card from {outline}."
        checked_question = operator("activity", VENDOR, cert, "2026", rev, "check")
        assert set(checked_question["content"]) == {"prompt", "options"}



def test_untrusted_review_and_tampered_bytes_cannot_publish(operator, tmp_path):
    directory = tmp_path / "candidate"
    descriptor = candidate(directory, "first")
    path = directory / "descriptor.json"
    path.write_bytes(json_bytes({**descriptor, "review_refs": {"technical": "self-approved"}}))
    # Import may reject a malformed bundle immediately or allow a staged validation failure.
    def rejected_before_review():
        proc = operator("import", directory, success=None)
        if proc.returncode == 0:
            stage = json.loads(proc.stdout)["candidate"]
            operator("validate", stage, success=False)
            operator("publish", stage, success=False)
        assert not any(row["vendor_id"] == VENDOR for row in operator("list")["releases"])
    rejected_before_review()
    path.write_bytes(json_bytes(descriptor))
    grading_file = directory / "blobs" / descriptor["manifest"]["activities"]["check"]["private_grading_sha256"]
    original = grading_file.read_bytes()
    grading_file.write_bytes(original + b" ")
    rejected_before_review()
    grading_file.write_bytes(original)
    stage, digest = checked(operator, directory)
    operator("publish", stage, success=False)
    operator(*review_args(stage, "0" * 64, "technical", "casey"), success=False)
    operator(*review_args(stage, digest, "technical", "casey"))
    operator("publish", stage, success=False)
    operator(*review_args(stage, digest, "editorial", "casey"), success=None)
    operator("publish", stage, success=False)
    assert not any(row["vendor_id"] == VENDOR for row in operator("list")["releases"])


def test_policy_change_requires_fresh_reviews_and_conflicting_publication_keeps_history(operator, tmp_path):
    directory = tmp_path / "original"
    descriptor = candidate(directory, "first")
    stage, digest = checked(operator, directory)
    approve(operator, stage, digest)

    # The original host is still permitted, but the authority under which it was reviewed changed.
    (tmp_path / "allowed-sources.json").write_bytes(json_bytes({VENDOR: [SOURCE_HOST, "other.example.test"]}))
    operator("publish", stage, success=False)
    approve(operator, stage, digest)
    assert operator("publish", stage)["digest"] == digest
    descriptor["manifest"]["title"] = "Different bytes under the published key"
    (directory / "descriptor.json").write_bytes(json_bytes(descriptor))
    conflict_stage, conflict_digest = checked(operator, directory)
    assert conflict_digest != digest
    approve(operator, conflict_stage, conflict_digest)
    operator("publish", conflict_stage, success=False)
    result = operator("show", VENDOR, "first", "2026", 1)
    assert result["digest"] == digest and result["title"] == "Package first"
