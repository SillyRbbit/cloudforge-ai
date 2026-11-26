"""Closed, offline authoring adapter for the local evidence-reading pilot.

Only two reviewer-prepared teaching wordings are supported by version 1.
Workspace drafts may contain other edits. Export and operator validation
enforce the same content boundaries. This module has no registry writer.
"""
from hashlib import sha256
import json
from pathlib import Path
import re

EDITION = ("cloudforge", "evidence-reading", "local-1")
AUTHOR = "local-workspace-author"
POLICY = {"cloudforge": ["learn.microsoft.com"]}
LESSON = "read-evidence"
QUESTION = "classify-evidence"
_FIXTURE = Path(__file__).with_name("authoring_fixtures") / "pilot-v1.json"
_REVIEW_CATALOG = Path(__file__).with_name("authoring_reviews")
_FIXTURE_DIGEST = "20a0ab867678e074e0d5c9061d7559773b5fb7f67b0a2e335a99ed2efcf310bd"

# In addition to the reserved edition and explicit provenance, recognize the
# pilot's exact original assets after a relabel. Source excerpts may legitimately
# be shared across courses. Local activity IDs are also scoped to each edition.
_PILOT_ASSETS = frozenset((
    "7a5e8f1faff9920801f83e3d805976f1da9056b7bed3e7ac9a31ac1bc491be1c",
    "988dad1cad6db3b2a578f1e8dfec5e0c3e05860752975e370be6afb6274c8839",
    "103a06f5f7bc3abd471a220e5a20a67c5f9f4f9c1cc93aaa6e33098ae0bcb3d9",
    "2d27ba9b02da9123d7f66eef3cbc3761f2c720cd1d1fb894cbf2b1d0122837c4",
))


def _encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _verified_fixture():
    raw = _FIXTURE.read_bytes()
    if sha256(raw).hexdigest() != _FIXTURE_DIGEST:
        raise ValueError("The pinned reviewer-prepared fixture has changed")
    fixture = json.loads(raw)
    source = fixture["source"]
    if sha256(source["text"].encode()).hexdigest() != source["sha256"]:
        raise ValueError("The pinned source passage does not match its capture")
    return fixture


def source_preview():
    source = _verified_fixture()["source"]
    return {key: source[key] for key in ("id", "title", "url", "revision", "sha256", "section", "text")}


def approved_wordings():
    return _verified_fixture()["lesson"]["body_variants"]


def _draft(fixture, wording):
    lesson = fixture["lesson"]
    return {
        "lesson": {"title": lesson["title"], "body": lesson["body_variants"][wording - 1],
                   "learning_outcome": lesson["learning_outcome"], "worked_example": lesson["worked_example"]},
        "question": fixture["question"],
        "grading": fixture["grading"],
    }


def generate_draft(source_id, source_revision, source_sha256, *, wording=1):
    fixture = _verified_fixture()
    source = fixture["source"]
    if (source_id, source_revision, source_sha256) != (source["id"], source["revision"], source["sha256"]):
        raise ValueError("Choose the approved source ID, revision and capture digest")
    if type(wording) is not int or wording not in (1, 2):
        raise ValueError("Select one of the two reviewer-prepared wordings")
    return _draft(fixture, wording)


def _provenance(fixture, author_id):
    if author_id != AUTHOR:
        raise ValueError("Only the local workspace author may generate this edition")
    source = fixture["source"]
    template = {key: fixture[key] for key in ("lesson", "curriculum", "question", "grading")}
    return {"author_id": AUTHOR, "adapter_id": "offline-evidence-reading", "adapter_revision": 1,
            "template_id": "evidence-reading", "template_revision": 1,
            "template_sha256": sha256(_encode(template)).hexdigest(), "fixture_sha256": _FIXTURE_DIGEST,
            "source_id": source["id"], "source_revision": source["revision"], "source_sha256": source["sha256"]}


def provenance(author_id):
    return _provenance(_verified_fixture(), author_id)


def _validate_draft(draft, fixture):
    if not isinstance(draft, dict) or draft.keys() != {"lesson", "question", "grading"}:
        raise ValueError("The draft requires exactly one lesson, one exercise and its private grading asset")
    if not any(draft["lesson"] == _draft(fixture, wording)["lesson"] for wording in (1, 2)):
        raise ValueError("Unsupported lesson claim or example. Use a reviewer-prepared lesson wording")
    if draft["question"] != fixture["question"]:
        raise ValueError("Unsupported question or ambiguous answer. Use the reviewer-prepared exercise and options")
    if draft["grading"] != fixture["grading"]:
        raise ValueError("The private answer and explanation must agree with the reviewer-prepared evidence")


def build_bundle(draft, *, author_id, draft_revision):
    """Return an import envelope and its immutable blobs without staging or publication."""
    if type(draft_revision) is not int or not 1 <= draft_revision <= 2**53 - 1:
        raise ValueError("Draft revision must be a positive safe integer")
    fixture = _verified_fixture()
    origin = {**_provenance(fixture, author_id), "draft_revision": draft_revision}
    _validate_draft(draft, fixture)
    source = fixture["source"]
    blobs = {source["sha256"]: source["text"].encode()}
    assets = {}
    for name in ("lesson", "question", "grading"):
        raw = _encode(draft[name])
        digest = sha256(raw).hexdigest()
        blobs[digest] = raw
        assets[name] = digest

    source_ids = [source["id"]]
    curriculum = fixture["curriculum"]
    common = {"revision": 1, "direct_objective_ids": ["evaluate-response"], "supporting_objective_ids": [],
              "source_ids": source_ids, "mapping_note": curriculum["objective"]}
    manifest = {
        "purpose": "release-candidate", "vendor_id": EDITION[0], "certification_id": EDITION[1],
        "exam_version": EDITION[2], "package_revision": 1, "title": curriculum["title"],
        "attribution": "Original CloudForge teaching and fictional examples, based on the cited Microsoft Learn passage.",
        "sources": {source["id"]: {key: source[key] for key in ("url", "revision", "sha256")}},
        "curriculum": {"revision": "pilot-1", "source_ids": source_ids, "domains": {
            "evidence": {"title": curriculum["title"], "objectives": {"evaluate-response": curriculum["objective"]}}}},
        "study_path": [LESSON], "authoring_provenance": origin,
        "activities": {
            LESSON: {**common, "kind": "lesson", "prerequisite_ids": [], "content_sha256": assets["lesson"]},
            QUESTION: {**common, "kind": "question", "prerequisite_ids": [LESSON], "content_sha256": assets["question"],
                       "private_grading_sha256": assets["grading"], "strategy_id": "single-select-v1",
                       "validator_id": "answer-key-v1"},
        },
    }
    return {"descriptor_version": 1, "manifest": manifest, "review_refs": {}}, blobs


def verify_authored_bundle(manifest, blobs, decoded):
    """Check candidate semantics again at the operator's import boundary."""
    activities = manifest["activities"]
    reserved = (manifest["vendor_id"], manifest["certification_id"]) == EDITION[:2]
    if not reserved and "authoring_provenance" not in manifest and _PILOT_ASSETS.isdisjoint(blobs):
        return
    origin = manifest.get("authoring_provenance")
    if not origin or activities.keys() != {LESSON, QUESTION}:
        raise ValueError("The authored pilot requires its original provenance and two activities")
    if activities[LESSON]["kind"] != "lesson" or activities[QUESTION]["kind"] != "question":
        raise ValueError("The authored pilot requires its original lesson and scored exercise")
    draft = {"lesson": decoded[activities[LESSON]["content_sha256"]],
             "question": decoded[activities[QUESTION]["content_sha256"]],
             "grading": decoded[activities[QUESTION]["private_grading_sha256"]]}
    expected, expected_blobs = build_bundle(draft, author_id=origin["author_id"], draft_revision=origin["draft_revision"])
    if manifest != expected["manifest"] or blobs != expected_blobs:
        raise ValueError("The authored pilot must retain its verified source, template, provenance and exact assets")


def require_independent_review(manifest, digest, role, reviewer, evidence):
    """The author and importer cannot mint the independent decision used here."""
    if "authoring_provenance" not in manifest:
        return
    if reviewer == manifest["authoring_provenance"]["author_id"]:
        raise ValueError("The author cannot approve their own package")
    if role not in ("technical", "editorial") or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("An independent review requires an exact role and valid digest")
    path = _REVIEW_CATALOG / digest / (role + ".json")
    try:
        receipt = json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError("Missing or unreadable independent review receipt for this exact digest and role") from exc
    # The existing registry uses case-insensitive operator identities. Preserve
    # the reviewer spelling in the independent receipt and compare its identity.
    if isinstance(receipt, dict) and isinstance(receipt.get("reviewer"), str):
        receipt["reviewer"] = receipt["reviewer"].strip().casefold()
    if receipt != {"digest": digest, "role": role, "reviewer": reviewer, "evidence": evidence}:
        raise ValueError("Reviewer identity and evidence must match the independent review receipt for this digest")
