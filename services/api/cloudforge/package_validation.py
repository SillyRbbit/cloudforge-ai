"""Offline validation for immutable certification package releases. No grading keys leave this boundary."""
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
import rfc8785

from .authoring_adapter import verify_authored_bundle


POLICY_VERSION = "certification-package-v1-text-captures-1"
MAX_DESCRIPTOR_BYTES = 512 * 1024
MAX_BLOBS = 256
MAX_BLOB_BYTES = 2 * 1024 * 1024
MAX_BUNDLE_BYTES = 16 * 1024 * 1024
MAX_JSON_DEPTH = 32
MAX_JSON_VALUES = 50_000
MAX_SAFE_INTEGER = 2**53 - 1
ID = re.compile(r"[a-z][a-z0-9-]{0,79}")
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
DIGEST = re.compile(r"[a-f0-9]{64}")
SOURCE_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


@lru_cache(maxsize=1)
def descriptor_validator():
    path = Path(__file__).with_name("package_schemas") / "descriptor-v1.schema.json"
    schema = json.loads(path.read_bytes())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def distinct_members(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Repeated JSON member")
        result[key] = value
    return result


def safe_integer(token):
    if len(token) > 17:
        raise ValueError("Number outside safe integer range")
    value = int(token)
    if abs(value) > MAX_SAFE_INTEGER:
        raise ValueError("Number outside safe integer range")
    return value


def reject_number(token):
    raise ValueError("Only integer literals are supported")


def parse_object(raw, name):
    """Validate UTF-8, Unicode scalars, unique members, depth and numeric domain."""
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=distinct_members,
                         parse_int=safe_integer, parse_float=reject_number, parse_constant=reject_number)
        if not isinstance(obj, dict):
            raise ValueError
        pending = [(obj, 1)]
        nodes = 1
        while pending:
            current, depth = pending.pop()
            if depth > MAX_JSON_DEPTH:
                raise ValueError
            if isinstance(current, (list, dict)):
                nodes += len(current) * (2 if isinstance(current, dict) else 1)
                if nodes > MAX_JSON_VALUES:
                    raise ValueError
            if isinstance(current, dict):
                pending.extend((key, depth + 1) for key in current)
                pending.extend((value, depth + 1) for value in current.values())
            elif isinstance(current, list):
                pending.extend((value, depth + 1) for value in current)
            elif isinstance(current, str):
                # json.loads accepts unpaired surrogate escapes; JCS and UTF-8 forbid them.
                current.encode("utf-8")
    except (ValueError, RecursionError):
        raise ValueError(f"{name}: invalid bounded UTF-8 JSON object") from None
    return obj


def check_source(source, allowed_hosts):
    url = source["url"]
    try:
        parsed = urlsplit(url)
        trusted = (parsed.scheme == "https" and parsed.hostname in allowed_hosts and parsed.port in (None, 443)
                   and parsed.username is None and parsed.password is None
                   and "\\" not in url and not any(ord(c) < 32 or c.isspace() for c in url))
    except ValueError:
        trusted = False
    if not trusted:
        raise ValueError("Source URL must use an approved HTTPS host")


def check_source_capture(raw):
    # This operator workflow imports text excerpts. The retained CKA PDF has its own adapter.
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("Source capture must be a readable UTF-8 text excerpt") from None
    first = text.lstrip()
    if not first or SOURCE_CONTROL.search(text) or first.startswith(("#!", "%PDF-")):
        raise ValueError("Source capture must be a readable UTF-8 text excerpt")


def nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def fields(obj, required, label):
    if not isinstance(obj, dict) or obj.keys() != required:
        raise ValueError(f"{label}: unexpected or missing fields")


def check_lesson(payload, label):
    fields(payload, {"title", "body", "learning_outcome", "worked_example"}, label)
    if not all(nonempty_text(value) for value in payload.values()):
        raise ValueError(f"{label}: expected nonempty lesson text")


def check_question(public, private, label, strategy):
    multi = strategy == "multi-select-v1"
    public_fields = {"source_passage", "ai_reply"} if multi and ("source_passage" in public or "ai_reply" in public) else set()
    fields(public, {"prompt", "options"} | public_fields, label)
    if not all(nonempty_text(public[key]) for key in public_fields):
        raise ValueError(f"{label}: expected source passage and reply")
    options = public["options"]
    if not nonempty_text(public["prompt"]) or not isinstance(options, list) or not 2 <= len(options) <= 12:
        raise ValueError(f"{label}: expected a prompt and 2–12 choices")
    ids, texts = set(), set()
    for option in options:
        fields(option, {"id", "text"}, label + " option")
        key, text = option["id"], option["text"]
        if not isinstance(key, str) or not ID.fullmatch(key) or not nonempty_text(text):
            raise ValueError(f"{label}: invalid choice")
        ids.add(key)
        texts.add(text.strip().casefold())
    if len(ids) != len(options) or len(texts) != len(options):
        raise ValueError(f"{label}: choices must be distinct")
    if multi:
        fields(private, {"correct_option_ids", "option_explanations"}, label + " grading asset")
        answers = private["correct_option_ids"]
        if (not isinstance(answers, list) or not answers or
                any(not isinstance(answer, str) or answer not in ids for answer in answers) or
                len(set(answers)) != len(answers)):
            raise ValueError(f"{label}: invalid exact-set grading asset")
        explanations = private["option_explanations"]
        fields(explanations, ids, label + " choice explanations")
        if not all(nonempty_text(value) for value in explanations.values()):
            raise ValueError(f"{label}: each choice needs an explanation")
        return
    fields(private, {"correct_option_id", "explanation"}, label + " grading asset")
    answer = private["correct_option_id"]
    if not isinstance(answer, str) or answer not in ids or not nonempty_text(private["explanation"]):
        raise ValueError(f"{label}: invalid single-select grading asset")


def check_scope(manifest, trusted_sources):
    if manifest["purpose"] != "release-candidate":
        raise ValueError("Design fixtures cannot be published")
    vendor = manifest["vendor_id"]
    if (vendor, manifest["certification_id"]) == ("cncf", "cka"):
        raise ValueError("CKA release identities belong to the legacy CKA registry")
    if not ID.fullmatch(vendor) or not ID.fullmatch(manifest["certification_id"]) or not VERSION.fullmatch(manifest["exam_version"]):
        raise ValueError("Invalid release identity")
    hosts = trusted_sources.get(vendor)
    if not isinstance(hosts, list) or not hosts or any(not isinstance(host, str) for host in hosts):
        raise ValueError("No source policy for this vendor")
    for source in manifest["sources"].values():
        check_source(source, hosts)


def check_graph(manifest):
    sources = set(manifest["sources"])
    curriculum = manifest["curriculum"]
    local_names = [*sources, *curriculum["domains"],
                   *(key for domain in curriculum["domains"].values() for key in domain["objectives"])]
    if not all(ID.fullmatch(name) for name in local_names):
        raise ValueError("Invalid source, domain or objective identifier")
    if not VERSION.fullmatch(curriculum["revision"]) or not all(
            VERSION.fullmatch(source["revision"]) for source in manifest["sources"].values()):
        raise ValueError("Invalid source or curriculum revision")
    if not set(curriculum["source_ids"]) <= sources:
        raise ValueError("Curriculum refers to an unknown source")
    objectives = set()
    for domain in curriculum["domains"].values():
        weight = domain.get("weight_percent_range")
        if weight and ("weight_percent" in domain or weight["min"] > weight["max"]):
            raise ValueError("Invalid domain weight range")
        if objectives.intersection(domain["objectives"]):
            raise ValueError("Duplicate objective within the curriculum")
        objectives.update(domain["objectives"])
    activities = manifest["activities"]
    path = manifest.get("study_path", [])
    preceding = set()
    for lesson_id in path:
        lesson = activities.get(lesson_id)
        if not lesson or lesson["kind"] != "lesson":
            raise ValueError("Study path must reference lessons in this package")
        prerequisites = {p for p in lesson["prerequisite_ids"] if activities.get(p, {}).get("kind") == "lesson"}
        if not prerequisites <= preceding:
            raise ValueError("Study path must include prerequisite lessons before their dependents")
        preceding.add(lesson_id)
    graph = TopologicalSorter()
    for name, activity in activities.items():
        if not ID.fullmatch(name):
            raise ValueError("Invalid activity ID")
        direct, supporting = set(activity["direct_objective_ids"]), set(activity["supporting_objective_ids"])
        mapped = direct | supporting
        if not mapped or not mapped <= objectives or direct & supporting:
            raise ValueError(f"{name}: invalid objective mapping")
        if not set(activity["source_ids"]) <= sources:
            raise ValueError(f"{name}: unknown source reference")
        dependencies = activity["prerequisite_ids"]
        if not all(target in activities for target in dependencies):
            raise ValueError(f"{name}: unknown prerequisite")
        graph.add(name, *dependencies)
        if "component_ids" in activity or "adapter_id" in activity:
            raise ValueError(f"{name}: compound activities and execution adapters are unavailable")
        if activity["kind"] == "lesson":
            continue
        if (activity["kind"], activity["strategy_id"], activity["validator_id"]) not in {
            ("question", "single-select-v1", "answer-key-v1"), ("question", "multi-select-v1", "exact-set-v1"),
        }:
            raise ValueError(f"{name}: unsupported assessment strategy or validator")
    try:
        tuple(graph.static_order())
    except CycleError:
        raise ValueError("Cyclic activity prerequisites") from None


def manifest_digest(manifest):
    return hashlib.sha256(rfc8785.dumps(manifest)).hexdigest()


def validate_bundle(descriptor_bytes: bytes, blobs: dict[str, bytes],
                    trusted_sources: dict[str, list[str]]) -> tuple[dict, str]:
    if not isinstance(descriptor_bytes, bytes) or not 0 < len(descriptor_bytes) <= MAX_DESCRIPTOR_BYTES:
        raise ValueError("Descriptor size outside limits")
    if not isinstance(blobs, dict) or len(blobs) > MAX_BLOBS:
        raise ValueError("Bundle blob count outside limits")
    size = len(descriptor_bytes)
    for digest, raw in blobs.items():
        if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
            raise ValueError("Invalid blob digest")
        if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BLOB_BYTES:
            raise ValueError("Blob size outside limits")
        size += len(raw)
        if size > MAX_BUNDLE_BYTES or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Bundle size or blob digest mismatch")

    envelope = parse_object(descriptor_bytes, "descriptor")
    if not descriptor_validator().is_valid(envelope):
        raise ValueError("Package descriptor does not match the version 1 schema")
    if envelope["review_refs"]:
        raise ValueError("Review authority cannot be imported from a bundle")
    manifest = envelope["manifest"]
    check_scope(manifest, trusted_sources)
    check_graph(manifest)

    sources = {s["sha256"] for s in manifest["sources"].values()}
    activities = manifest["activities"]
    public = {a["content_sha256"] for a in activities.values()}
    private = {a["private_grading_sha256"] for a in activities.values() if "private_grading_sha256" in a}
    if private & (sources | public):
        raise ValueError("Private grading assets cannot be referenced as source or public content")
    if sources | public | private != blobs.keys():
        raise ValueError("Referenced and supplied blobs differ")

    for key in sources:
        check_source_capture(blobs[key])

    # Reuse decoded and verified payloads when activities share immutable bytes.
    decoded = {key: parse_object(blobs[key], "activity asset " + key) for key in public | private}
    verified = set()
    for name, activity in activities.items():
        content = activity["content_sha256"]
        grading = activity.get("private_grading_sha256")
        binding = (content, grading, activity.get("strategy_id"))
        if binding in verified:
            continue
        if grading is None:
            check_lesson(decoded[content], name)
        else:
            check_question(decoded[content], decoded[grading], name, activity["strategy_id"])
        verified.add(binding)
    verify_authored_bundle(manifest, blobs, decoded)
    return manifest, manifest_digest(manifest)
