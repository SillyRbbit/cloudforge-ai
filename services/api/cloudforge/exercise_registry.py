"""Digest-checked exercise revisions. Lesson/question packs keep their own identities."""

import hashlib
import json
import re
from datetime import date
from pathlib import Path

from .network_policy import REQUIREMENTS, check_manifest
from .schemas import ExerciseDetail


DIRECTORY = Path(__file__).with_name("exercises")
GRADERS = {("cka-network-policy-ingress", 1): check_manifest}


def load_exercises(pack, curriculum, directory=DIRECTORY):
    directory = Path(directory)
    index = json.loads((directory / "index.json").read_text())
    lessons = {lesson["id"]: lesson for lesson in pack["lessons"]}
    objectives = {objective["id"] for domain in curriculum["domains"] for objective in domain["objectives"]}
    versions = {}
    for entry in index["revisions"]:
        name = entry["file"]
        if not re.fullmatch(r"[a-z0-9-]+-v[1-9][0-9]*\.json", name):
            raise ValueError("Invalid exercise revision filename")
        raw = (directory / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"Exercise revision digest changed: {name}")
        candidate = json.loads(raw)
        exercise = ExerciseDetail.model_validate(candidate, strict=True).model_dump()
        identifier, revision = exercise["id"], exercise["revision"]
        review = candidate.get("review", {})
        if (name != f"{identifier}-v{revision}.json" or revision < 1
                or (identifier, exercise["grader_revision"]) not in GRADERS):
            raise ValueError(f"Unknown exercise or grader identity in {name}")
        if (review.get("status") != "approved" or not review.get("reviewed_by", "").strip()
                or not review.get("evidence", "").strip() or not date.fromisoformat(review["reviewed_on"])):
            raise ValueError(f"Exercise revision requires editorial review: {name}")
        if (not 1 <= len(exercise["title"].strip()) <= 250 or not exercise["instructions"].strip()
                or exercise["source_url"] != "https://kubernetes.io/docs/concepts/services-networking/network-policies/"
                or tuple(row["id"] for row in exercise["requirements"]) != REQUIREMENTS
                or not all(row["label"].strip() for row in exercise["requirements"])):
            raise ValueError(f"Invalid exercise content or grading requirements in {name}")
        if exercise["objective_id"] not in objectives:
            raise ValueError(f"Unknown exercise objective in {name}")
        introduction = candidate["introduced_in_pack"]
        if type(introduction) is not int or introduction < 1:
            raise ValueError(f"Invalid introduction revision in {name}")
        if (identifier, revision) in versions:
            raise ValueError(f"Duplicate exercise revision: {name}")
        versions[identifier, revision] = (introduction, exercise)

    active = {}
    for (identifier, _revision), (introduction, exercise) in sorted(versions.items()):
        if introduction > pack["revision"]:
            continue
        lesson = lessons.get(exercise["lesson_id"])
        if not lesson or exercise["objective_id"] not in lesson["objective_ids"]:
            raise ValueError(f"Broken lesson/objective reference for {identifier}")
        active[identifier] = exercise
    return active
