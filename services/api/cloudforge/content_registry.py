"""Validated, append-only content publication with digest-pinned releases."""

from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from types import MappingProxyType
from urllib.parse import urlparse

PACK_DIRECTORY = Path(__file__).with_name("content_packs")
CURRICULUM_PATH = Path(__file__).with_name("curriculum.json")
PACK_ID = "cloudforge-cka-starter"
CKA_EDITION = "v1.37"
# This legacy filename is an immutable archive. Add new pins for future curricula.
CKA_CURRICULA = {CKA_EDITION: (CURRICULUM_PATH, "211c087e6b1f077e258419d3de57d25f8ce1fae096acd869d0716d8cfc3a6c0d")}


def canonical_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def validate_curriculum(curriculum):
    domains = curriculum.get("domains", [])
    domain_ids = [domain["id"] for domain in domains]
    objective_ids = [objective["id"] for domain in domains for objective in domain.get("objectives", [])]
    if not domains or len(set(domain_ids)) != len(domain_ids):
        raise ValueError("Curriculum domain IDs must be unique")
    if not objective_ids or len(set(objective_ids)) != len(objective_ids):
        raise ValueError("Curriculum objective IDs must be globally unique")
    if sum(domain["weight_percent"] for domain in domains) != 100:
        raise ValueError("Curriculum domain weights must sum to 100")
    return curriculum


def load_curriculum(revision=CKA_EDITION):
    if revision not in CKA_CURRICULA:
        raise ValueError("Unknown archived CKA curriculum")
    path, digest = CKA_CURRICULA[revision]
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Archived CKA curriculum digest changed")
    value = validate_curriculum(json.loads(raw))
    if value["curriculum_revision"] != revision:
        raise ValueError("Archived CKA curriculum revision mismatch")
    return value


def _positive_integer(value):
    return type(value) is int and value > 0


def _source_url(value):
    parsed = urlparse(value)
    return parsed.scheme == "https" and parsed.hostname in {"kubernetes.io", "www.cncf.io", "cncf.io", "github.com"}


def validate_pack(pack, curriculum, prior_packs=(), require_review=True):
    """Fail closed before publication; direct links and supporting links differ."""
    def require(condition, message):
        if not condition:
            raise ValueError(message)

    require(isinstance(pack, dict), "Pack must be an object")
    require(pack.get("pack_id") == PACK_ID, "Unknown pack ID")
    require(_positive_integer(pack.get("revision")), "Pack revision must be a positive integer")
    require(pack.get("curriculum_revision") == curriculum["curriculum_revision"], "Unknown curriculum revision")
    require(pack.get("source_commit") == curriculum["source_commit"] and pack.get("source_sha256") == curriculum["source_sha256"], "Curriculum provenance must match the verified fixture")
    require(bool(pack.get("attribution", "").strip()), "Original-content attribution is required")
    if require_review:
        review = pack.get("publication_review", {})
        require(review.get("status") == "approved", "Editorial review must be approved before publication")
        require(bool(review.get("reviewed_by", "").strip()) and bool(review.get("evidence", "").strip()), "Review provenance is required")
        try:
            date.fromisoformat(review["reviewed_on"])
        except (ValueError, KeyError, TypeError):
            raise ValueError("Review date must be a valid ISO calendar date")
    validate_curriculum(curriculum)
    objective_ids = {objective["id"] for domain in curriculum["domains"] for objective in domain["objectives"]}
    domain_ids = {domain["id"] for domain in curriculum["domains"]}
    lessons, questions = pack.get("lessons"), pack.get("questions")
    require(isinstance(lessons, list) and bool(lessons), "Pack needs lessons")
    require(isinstance(questions, list), "Pack needs a question list")
    lesson_ids = set()
    for lesson in lessons:
        require(isinstance(lesson, dict), "Lesson must be an object")
        identifier = lesson.get("id")
        require(isinstance(identifier, str) and re.fullmatch(r"cka-[a-z0-9-]+", identifier), "Invalid stable lesson ID")
        require(identifier not in lesson_ids, "Duplicate lesson ID")
        lesson_ids.add(identifier)
        require(_positive_integer(lesson.get("revision")), "Invalid lesson revision")
        require(lesson.get("domain_id") in domain_ids, "Unknown lesson domain")
        require(type(lesson.get("minutes")) is int and 1 <= lesson["minutes"] <= 20, "Lesson duration must be 1–20 minutes")
        require(all(isinstance(lesson.get(key), str) and lesson[key].strip() for key in ("title", "subtitle", "domain")), "Lesson display metadata is required")
        require(isinstance(lesson.get("sections"), list) and bool(lesson["sections"]), "Lesson content is required")
        for section in lesson["sections"]:
            require(isinstance(section.get("heading"), str) and bool(section["heading"].strip()), "Section heading is required")
            require(isinstance(section.get("paragraphs"), list) and bool(section["paragraphs"]) and all(isinstance(value, str) and value.strip() for value in section["paragraphs"]), "Section paragraphs are required")
        require(isinstance(lesson.get("sources"), list) and bool(lesson["sources"]), "Lesson sources are required")
        for source in lesson["sources"]:
            require(bool(source.get("title", "").strip()) and _source_url(source.get("url", "")), "Lesson requires attributed official HTTPS sources")
    seen = set()
    for lesson in lessons:
        prerequisites = lesson.get("prerequisite_ids")
        require(isinstance(prerequisites, list) and len(set(prerequisites)) == len(prerequisites), "Invalid prerequisite list")
        require(set(prerequisites) <= seen, "Prerequisites must exist earlier in the pack (no cycles)")
        seen.add(lesson["id"])
    question_ids, counts = set(), {identifier: 0 for identifier in lesson_ids}
    for question in questions:
        require(isinstance(question, dict), "Question must be an object")
        identifier = question.get("id")
        require(isinstance(identifier, str) and re.fullmatch(r"cka-[a-z0-9-]+-q[0-9]{2}", identifier), "Invalid stable item ID")
        require(identifier not in question_ids, "Duplicate item ID")
        question_ids.add(identifier)
        require(question.get("lesson_id") in lesson_ids, "Question refers to an unknown lesson")
        counts[question["lesson_id"]] += 1
        require(_positive_integer(question.get("revision")), "Invalid item revision")
        options = question.get("options")
        require(isinstance(options, list) and len(options) == 4 and all(isinstance(value, str) and value.strip() for value in options) and len(set(options)) == 4, "Question needs four distinct nonempty options")
        require(type(question.get("answer")) is int and 0 <= question["answer"] < len(options), "Correct option is outside the item options")
        require(all(isinstance(question.get(key), str) and question[key].strip() for key in ("prompt", "explanation")), "Question prompt and rationale are required")
        require(isinstance(question.get("source_urls"), list) and bool(question["source_urls"]) and all(_source_url(url) for url in question["source_urls"]), "Item requires official source attribution")
    require(all(count == 5 for count in counts.values()), "Each published lesson must have exactly five practice items")
    for asset in lessons + questions:
        direct, supporting = asset.get("objective_ids"), asset.get("supporting_objective_ids")
        require(isinstance(direct, list) and isinstance(supporting, list), "Explicit direct and supporting mapping lists are required")
        require(len(set(direct)) == len(direct) and len(set(supporting)) == len(supporting), "Duplicate objective mappings")
        require(bool(direct or supporting), "Unmapped content cannot be published")
        require(set(direct + supporting) <= objective_ids, "Unknown objective reference")
        require(not set(direct) & set(supporting), "An objective cannot be both direct and supporting for one asset")
        require(bool(asset.get("mapping_note", "").strip()), "Mapping scope/reason is required")
    previous_assets = {}
    highest_revisions = {}
    for prior in prior_packs:
        require(prior["pack_id"] == pack["pack_id"], "Prior pack identity mismatch")
        require(prior["revision"] < pack["revision"], "Published pack revisions cannot be replaced")
        prior_lessons = {lesson["id"]: lesson for lesson in prior["lessons"]}
        require(set(prior_lessons) <= lesson_ids, "Published lessons cannot be removed while saved plans depend on them")
        for lesson in lessons:
            if lesson["id"] in prior_lessons:
                require(lesson["prerequisite_ids"] == prior_lessons[lesson["id"]]["prerequisite_ids"], "Existing lesson prerequisites cannot change while saved plans depend on them")
        for kind in ("lessons", "questions"):
            for asset in prior[kind]:
                key = (kind, asset["id"], asset["revision"])
                if key in previous_assets:
                    require(previous_assets[key] == asset, "Existing published packs disagree about a stable asset revision")
                previous_assets[key] = asset
                highest_revisions[(kind, asset["id"])] = max(asset["revision"], highest_revisions.get((kind, asset["id"]), 0))
    for kind in ("lessons", "questions"):
        for asset in pack[kind]:
            key = (kind, asset["id"], asset["revision"])
            require(asset["revision"] >= highest_revisions.get((kind, asset["id"]), 0), "Asset revision cannot move backwards")
            if key in previous_assets:
                require(previous_assets[key] == asset, f"Published {kind} ID/revision cannot change: {asset['id']}")
            elif (kind, asset["id"]) in highest_revisions:
                require(asset["revision"] > highest_revisions[(kind, asset["id"])], "Asset revision cannot move backwards")
    if pack["revision"] >= 4:
        taught = {obj for lesson in lessons for obj in lesson["objective_ids"]}
        assessed = {obj for item in questions for obj in item["objective_ids"]}
        require(taught == assessed == objective_ids, "The full course must teach and assess every pinned objective")
        primary = re.compile(r"https://github\.com/(?:kubernetes/website|helm/helm-www|kubernetes-sigs/gateway-api)/blob/[0-9a-f]{40}/[^?#]+(?:#[^ ]+)?")
        for lesson in lessons:
            headings = {section["heading"] for section in lesson["sections"]}
            require({"Learning outcome", "Worked example", "Expected result", "Cleanup"} <= headings,
                    "Course lessons require an outcome, worked example, expected result and cleanup")
            require(bool(headings & {"Snapshot exercise", "Manifest exercise", "Offline client exercise"}),
                    "Course lessons must identify their exercise evidence")
            require(all(primary.fullmatch(source["url"]) for source in lesson["sources"]),
                    "Course lesson sources must pin primary documentation by commit")
        require(all(primary.fullmatch(url) for item in questions for url in item["source_urls"]),
                "Course practice sources must pin primary documentation by commit")
    return pack


def read_cka_releases(directory=PACK_DIRECTORY, curriculum=None):
    """Read the bytes and release hashes from a single generation of the legacy index."""
    index = json.loads((Path(directory) / "index.json").read_text())
    packs = []
    digests = {}
    for entry in sorted(index["packs"], key=lambda value: value["revision"]):
        expected_name = f"cka-starter-v{entry['revision']}.json"
        if entry["file"] != expected_name:
            raise ValueError("Published pack filename does not match its revision")
        raw = (Path(directory) / expected_name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"Published pack digest changed: {expected_name}")
        pack = json.loads(raw)
        if pack["revision"] != entry["revision"]:
            raise ValueError("Pack revision differs from index")
        revision = pack["revision"]
        if revision in digests:
            raise ValueError("Duplicate CKA pack revision")
        archived = load_curriculum(pack["curriculum_revision"])
        if curriculum is not None and curriculum != archived:
            raise ValueError("Supplied curriculum differs from its archived revision")
        validate_pack(pack, archived, packs)
        packs.append(pack)
        digests[revision] = entry["sha256"]
    if not packs or index["active_revision"] not in {pack["revision"] for pack in packs}:
        raise ValueError("Active pack revision is not published")
    return packs, index["active_revision"], digests


def load_published(directory=PACK_DIRECTORY, curriculum=None):
    packs, active, _ = read_cka_releases(directory, curriculum)
    return packs, active


def publish_pack(candidate_path, directory=PACK_DIRECTORY, curriculum=None):
    """Validate before any write; register a new immutable file and atomic index."""
    import fcntl
    from .exercise_registry import load_exercises
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    curriculum = curriculum or load_curriculum()
    with (directory / ".publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        index_path = directory / "index.json"
        prior, _active = load_published(directory) if index_path.exists() else ([], None)
        candidate = json.loads(Path(candidate_path).read_text())
        archived = load_curriculum(candidate.get("curriculum_revision"))
        if curriculum != archived:
            raise ValueError("Publication requires the exact archived CKA curriculum")
        validate_pack(candidate, archived, prior)
        expected = max((pack["revision"] for pack in prior), default=0) + 1
        if candidate["revision"] != expected:
            raise ValueError(f"Next published revision must be {expected}")
        load_exercises(candidate, curriculum)
        name = f"cka-starter-v{expected}.json"
        raw = canonical_bytes(candidate)
        target = directory / name
        # Recover an interrupted publication only when the orphan is exactly the validated candidate.
        if target.exists():
            if target.read_bytes() != raw:
                raise ValueError("Unregistered pack file differs from the validated candidate; refusing overwrite")
        else:
            temporary_pack = None
            try:
                with tempfile.NamedTemporaryFile("wb", dir=directory, prefix=".pack-", delete=False) as output:
                    temporary_pack = output.name
                    output.write(raw)
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary_pack, target)
            finally:
                if temporary_pack and Path(temporary_pack).exists():
                    Path(temporary_pack).unlink()
        index = json.loads(index_path.read_text()) if index_path.exists() else {"packs": []}
        index["packs"].append({"revision": expected, "file": name, "sha256": hashlib.sha256(raw).hexdigest()})
        index["active_revision"] = expected
        temporary = None
        try:
            with tempfile.NamedTemporaryFile("wb", dir=directory, prefix=".index-", delete=False) as output:
                temporary = output.name
                output.write(canonical_bytes(index))
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, index_path)
        finally:
            if temporary and Path(temporary).exists():
                Path(temporary).unlink()
        return expected


def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(freeze(item) for item in value)
    return value
