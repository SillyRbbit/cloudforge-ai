"""Digest-checked exercise revisions. Lesson/question packs keep their own identities."""

from functools import partial
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Callable, NamedTuple

from . import configmap_deployment, network_policy, secret_deployment, service_case
from .schemas import ExerciseDetail


DIRECTORY = Path(__file__).with_name("exercises")


class Grader(NamedTuple):
    check: Callable
    requirements: tuple[str, ...]
    source_url: str


TRANSFER_ID = "cka-secret-deployment-transfer"
FOLLOWUP_ID = "cka-secret-deployment-followup"
NETWORK_FOLLOWUP_ID = "cka-network-policy-followup"
COACH_EXERCISE_IDS = (TRANSFER_ID, FOLLOWUP_ID, NETWORK_FOLLOWUP_ID, service_case.FOLLOWUP_ID)


GRADERS = {
    (service_case.ID, 1): Grader(service_case.check_manifest, service_case.REQUIREMENTS, service_case.SOURCE),
    (service_case.FOLLOWUP_ID, 1): Grader(service_case.check_manifest, service_case.REQUIREMENTS, service_case.SOURCE),
    (NETWORK_FOLLOWUP_ID, 1): Grader(partial(network_policy.check_manifest, task=network_policy.FOLLOWUP),
        network_policy.REQUIREMENTS, "https://kubernetes.io/docs/concepts/services-networking/network-policies/"),
    (FOLLOWUP_ID, 1): Grader(secret_deployment.check_followup, secret_deployment.REQUIREMENTS,
        "https://kubernetes.io/docs/concepts/configuration/secret/"),
    (TRANSFER_ID, 1): Grader(secret_deployment.check_transfer, secret_deployment.REQUIREMENTS,
        "https://kubernetes.io/docs/concepts/configuration/secret/"),
    ("cka-secret-deployment", 1): Grader(secret_deployment.check_manifest, secret_deployment.REQUIREMENTS,
        "https://kubernetes.io/docs/concepts/configuration/secret/"),
    ("cka-network-policy-ingress", 1): Grader(network_policy.check_manifest, network_policy.REQUIREMENTS,
        "https://kubernetes.io/docs/concepts/services-networking/network-policies/"),
    ("cka-configmap-deployment", 1): Grader(configmap_deployment.check_manifest, configmap_deployment.REQUIREMENTS,
        "https://kubernetes.io/docs/concepts/configuration/configmap/"),
}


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
        grader = GRADERS[identifier, exercise["grader_revision"]]
        if (not 1 <= len(exercise["title"].strip()) <= 250 or not exercise["instructions"].strip()
                or exercise["source_url"] != grader.source_url
                or tuple(row["id"] for row in exercise["requirements"]) != grader.requirements
                or not all(row["label"].strip() for row in exercise["requirements"])):
            raise ValueError(f"Invalid exercise content or grading requirements in {name}")
        if identifier in ("cka-secret-deployment", TRANSFER_ID, FOLLOWUP_ID) and not (exercise.get("input_notice") or "").strip():
            raise ValueError(f"Secret exercise requires a synthetic-value and account-storage notice: {name}")
        if identifier == NETWORK_FOLLOWUP_ID and (exercise["objective_id"], exercise["lesson_id"]) != (
                "networking-02", "cka-network-policy"):
            raise ValueError(f"Delayed NetworkPolicy task must map to its NetworkPolicy lesson and objective: {name}")
        if identifier in (service_case.ID, service_case.FOLLOWUP_ID):
            if (exercise["objective_id"], exercise["lesson_id"]) != ("troubleshooting-05", "cka-service-selectors"):
                raise ValueError(f"Service troubleshooting case must map to its lesson and objective: {name}")
            service_case.validate_fixture(candidate.get("fixture"), revision, worker_routing=identifier == service_case.FOLLOWUP_ID)
            exercise["fixture"] = candidate["fixture"]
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
        # A lesson can host an exercise for an objective it does not directly teach.
        if exercise["lesson_id"] not in lessons:
            raise ValueError(f"Unknown exercise host lesson for {identifier}")
        active[identifier] = exercise
    for lesson in lessons.values():
        links = lesson.get("exercise_ids", ())
        if (not isinstance(links, (list, tuple))
                or not all(isinstance(link, str) and link in active for link in links)
                or len(set(links)) != len(links)):
            raise ValueError(f"Lesson {lesson['id']} must link distinct exercises available in this pack revision")
    return active
