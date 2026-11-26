"""Offline release validation using original synthetic content and a test-only vendor policy."""
from copy import deepcopy
import hashlib
import json

import pytest

from cloudforge import package_validation as validation


POLICY = {"training": ["docs.example.test"]}


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


def store(blobs, value):
    raw = value if isinstance(value, bytes) else encode(value)
    key = hashlib.sha256(raw).hexdigest()
    blobs[key] = raw
    return key


def bundle():
    blobs = {}
    syllabus = store(blobs, b"Training source, edition 1.")
    common = dict(revision=1, direct_objective_ids=["read"], supporting_objective_ids=[],
                  mapping_note="Read a resource.", source_ids=["syllabus"], prerequisite_ids=[])
    lesson = dict(common, kind="lesson", content_sha256=store(blobs, {
        "title": "Reading", "body": "Inspect a printed value.", "learning_outcome": "Locate the value.",
        "worked_example": "The printed value is 4.",
    }))
    question = dict(common, kind="question", strategy_id="single-select-v1", validator_id="answer-key-v1",
                    prerequisite_ids=["intro"], content_sha256=store(blobs, {
                        "prompt": "Which value was printed?", "options": [{"id": "a", "text": "4"}, {"id": "b", "text": "2"}],
                    }), private_grading_sha256=store(blobs, {"correct_option_id": "a", "explanation": "Private fixture rationale."}))
    manifest = dict(purpose="release-candidate", vendor_id="training", certification_id="skills",
                    exam_version="2026.1", package_revision=1, title="Skill € / 🚀",
                    attribution="Original training fixture.", sources={"syllabus": {
                        "url": "https://docs.example.test/outline/v1", "revision": "2026-11-01", "sha256": syllabus,
                    }}, curriculum={"revision": "1", "source_ids": ["syllabus"], "domains": {"sample": {
                        "title": "Sample", "objectives": {"read": "Read the value"},
                        "weight_percent_range": {"min": 25, "max": 35},
                    }}}, activities={"intro": lesson, "check": question})
    return {"descriptor_version": 1, "manifest": manifest, "review_refs": {}}, blobs


def check(envelope, blobs):
    return validation.validate_bundle(encode(envelope), blobs, POLICY)


def test_digest_uses_jcs_over_only_the_manifest():
    descriptor, blobs = bundle()
    manifest, digest = check(descriptor, blobs)
    assert manifest == descriptor["manifest"]
    # Independently hashed using JavaScript's JSON.stringify with UTF-16-sorted object keys.
    assert digest == "9a85e60b52126535a9d866fbf716f5dc644df05054788054b2c746f66ec6bc96"
    other = json.dumps(descriptor, indent=4, sort_keys=True, ensure_ascii=True).encode()
    assert validation.validate_bundle(other, blobs, POLICY) == (manifest, digest)
    descriptor["manifest"]["exam_version"] = "2026.2"
    assert check(descriptor, blobs)[1] != digest


@pytest.mark.parametrize("field,value", [
    ("purpose", "design-fixture"), ("exam_version", "v1\n"), ("package_revision", 9007199254740992),
    ("package_revision", True), ("package_revision", 1.0), ("package_revision", float("nan")),
    ("title", "\udc00"),
])
def test_invalid_release_metadata(field, value):
    descriptor, blobs = bundle()
    descriptor["manifest"][field] = value
    raw = json.dumps(descriptor).encode()
    with pytest.raises(ValueError):
        validation.validate_bundle(raw, blobs, POLICY)


def test_legacy_identity_reviews_and_nested_duplicate_fields_rejected():
    descriptor, blobs = bundle()
    original = encode(descriptor)
    with pytest.raises(ValueError):
        validation.validate_bundle(original.replace(b'"exam_version":', b'"exam_version":"spoof","exam_version":'), blobs, POLICY)
    descriptor["manifest"].update(vendor_id="cncf", certification_id="cka")
    with pytest.raises(ValueError, match="legacy"):
        validation.validate_bundle(encode(descriptor), blobs, {"cncf": POLICY["training"]})
    descriptor["manifest"].update(vendor_id="training", certification_id="skills")
    descriptor["review_refs"]["technical"] = "forged"
    with pytest.raises(ValueError, match="authority"):
        check(descriptor, blobs)


@pytest.mark.parametrize("url", ["https://sub.docs.example.test/x", "http://docs.example.test/x",
                                  "https://user@docs.example.test/x", "https://docs.example.test:8443/x",
                                  "https://docs.example.test\\discard/x"])
def test_source_policy_requires_exact_trusted_authority(url):
    descriptor, blobs = bundle()
    descriptor["manifest"]["sources"]["syllabus"]["url"] = url
    with pytest.raises(ValueError):
        check(descriptor, blobs)


def test_digest_integrity_completeness_and_privacy_boundaries():
    descriptor, blobs = bundle()
    activity = descriptor["manifest"]["activities"]["check"]
    private = activity["private_grading_sha256"]
    with pytest.raises(ValueError, match="digest"):
        check(descriptor, {**blobs, private: b"changed-data"})
    with pytest.raises(ValueError, match="differ"):
        check(descriptor, {key: val for key, val in blobs.items() if key != private})
    unused = dict(blobs)
    store(unused, b"unused")
    with pytest.raises(ValueError, match="differ"):
        check(descriptor, unused)
    descriptor["manifest"]["sources"]["syllabus"]["sha256"] = private
    with pytest.raises(ValueError, match="Private"):
        check(descriptor, blobs)


@pytest.mark.parametrize("field,value", [
    ("direct_objective_ids", ["unknown"]), ("supporting_objective_ids", ["read"]),
    ("prerequisite_ids", ["check"]), ("prerequisite_ids", ["absent"]),
    ("source_ids", ["missing"]), ("adapter_id", "shell"), ("strategy_id", "other"),
    ("component_ids", ["intro"]), ("validator_id", "other"),
])
def test_bad_reference_or_unavailable_capability(field, value):
    descriptor, blobs = bundle()
    descriptor["manifest"]["activities"]["check"][field] = value
    with pytest.raises(ValueError):
        check(descriptor, blobs)


@pytest.mark.parametrize("asset,change", [
    ("content_sha256", lambda obj: obj.update(correct_option_id="sensitive")),
    ("content_sha256", lambda obj: obj["options"][1].update(id="a")),
    ("content_sha256", lambda obj: obj["options"][1].update(text="4")),
    ("private_grading_sha256", lambda obj: obj.update(correct_option_id="sensitive")),
    ("private_grading_sha256", lambda obj: obj.update(explanation="")),
])
def test_payload_shapes_and_private_answers_do_not_leak_through_errors(asset, change):
    descriptor, blobs = bundle()
    question = descriptor["manifest"]["activities"]["check"]
    obj = json.loads(blobs.pop(question[asset]))
    change(obj)
    question[asset] = store(blobs, obj)
    with pytest.raises(ValueError) as error:
        check(descriptor, blobs)
    assert "sensitive" not in str(error.value)
    assert "Private fixture rationale" not in str(error.value)


def test_invalid_domain_graph_and_depth():
    descriptor, blobs = bundle()
    domains = descriptor["manifest"]["curriculum"]["domains"]
    domains["sample"]["weight_percent_range"] = {"min": 25, "max": 10}
    with pytest.raises(ValueError, match="weight"):
        check(descriptor, blobs)
    domains["sample"].pop("weight_percent_range")
    domains["second"] = deepcopy(domains["sample"])
    with pytest.raises(ValueError, match="Duplicate objective"):
        check(descriptor, blobs)
    with pytest.raises(ValueError):
        validation.validate_bundle(b'{"data":' + b"["*1000 + b"]"*1000 + b"}", blobs, POLICY)


def test_source_policy_types_and_identifier_newline():
    descriptor, blobs = bundle()
    with pytest.raises(ValueError, match="policy"):
        validation.validate_bundle(encode(descriptor), blobs, {"training": "not-docs.example.test"})
    domains = descriptor["manifest"]["curriculum"]["domains"]
    domains["sample\n"] = domains.pop("sample")
    with pytest.raises(ValueError):
        check(descriptor, blobs)


def test_asset_json_limits():
    descriptor, blobs = bundle()
    question = descriptor["manifest"]["activities"]["check"]
    del blobs[question["content_sha256"]]
    question["content_sha256"] = store(blobs, b'{"prompt": [0' + b',0' * 50001 + b']}')
    with pytest.raises(ValueError, match="bounded"):
        check(descriptor, blobs)


@pytest.mark.parametrize("raw", [
    b"\x7fELF\x02\x01", b"MZ\x00\x00", b"\xca\xfe\xba\xbe", b"notes\x00more",
    b"outline\x1b", "control\u0085text".encode(), b"#! /bin/sh\necho hello",
    "\ufeff  \n#!/usr/bin/env python3".encode(), b"%PDF-1.7\n1 0 obj", b"  \r\n",
])
def test_inert_source_capture_rejects_binaries_and_script_headers(raw):
    descriptor, blobs = bundle()
    source = descriptor["manifest"]["sources"]["syllabus"]
    del blobs[source["sha256"]]
    source["sha256"] = store(blobs, raw)
    with pytest.raises(ValueError, match="text excerpt"):
        check(descriptor, blobs)


def test_source_capture_preserves_original_utf8_bytes_and_line_endings():
    descriptor, blobs = bundle()
    source = descriptor["manifest"]["sources"]["syllabus"]
    del blobs[source["sha256"]]
    raw = "\ufeffCurriculum – édition 1\r\n\tFirst domain.\n".encode()
    source["sha256"] = store(blobs, raw)
    accepted, _ = check(descriptor, blobs)
    assert accepted["sources"]["syllabus"]["sha256"] == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("path", [["intro", "intro"], ["unknown"], ["check"], ["advanced", "intro"], ["advanced"]])
def test_study_path_rejects_unresolved_or_out_of_order_lessons(path):
    descriptor, blobs = bundle()
    manifest = descriptor["manifest"]
    manifest["activities"]["advanced"] = dict(manifest["activities"]["intro"], prerequisite_ids=["intro"])
    manifest["study_path"] = path
    with pytest.raises(ValueError):
        check(descriptor, blobs)
