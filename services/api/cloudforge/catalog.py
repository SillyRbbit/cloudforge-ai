"""Immutable published curriculum packs and safe content projections."""

import secrets
import uuid

from .content_registry import freeze, load_curriculum, load_published

DEFAULT_LESSON_ID = "cka-service-selectors"
_raw_packs, ACTIVE_PACK_REVISION = load_published()
PUBLISHED_PACKS = freeze({pack["revision"]: pack for pack in _raw_packs})
CURRICULUM = freeze(load_curriculum())
OBJECTIVE_DOMAINS = CURRICULUM["domains"]


def get_pack(revision=None):
    revision = ACTIVE_PACK_REVISION if revision is None else revision
    if type(revision) is not int or revision not in PUBLISHED_PACKS:
        raise ValueError("Content pack revision is not published")
    return PUBLISHED_PACKS[revision]


LESSONS = get_pack()["lessons"]
LESSON_BY_ID = freeze({lesson["id"]: lesson for lesson in LESSONS})
QUESTION_BANKS = freeze({lesson["id"]: tuple(item for item in get_pack()["questions"] if item["lesson_id"] == lesson["id"]) for lesson in LESSONS})
LESSON_REVISIONS = freeze({(lesson["id"], lesson["revision"]): lesson for pack in PUBLISHED_PACKS.values() for lesson in pack["lessons"]})


def historical_lesson_title(lesson_id, revision):
    lesson = LESSON_REVISIONS.get((lesson_id, revision))
    return lesson["title"] if lesson is not None else lesson_id


def answer_is_correct(responses, item):
    answer = responses.get(item["id"])
    if item.get("strategy_id") == "multi-select-v1":
        return isinstance(answer, list) and set(answer) == set(item["correct_option_ids"])
    return answer == item["correct_option_id"]


def snapshot_questions(lesson_id=DEFAULT_LESSON_ID, pack_revision=None):
    pack = get_pack(pack_revision)
    lesson = next(lesson for lesson in pack["lessons"] if lesson["id"] == lesson_id)
    snapshot = []
    for definition in pack["questions"]:
        if definition["lesson_id"] != lesson_id:
            continue
        options = [{"id": str(uuid.uuid4()), "text": value} for value in definition["options"]]
        correct = options[definition["answer"]]["id"]
        secrets.SystemRandom().shuffle(options)
        snapshot.append({
            "id": str(uuid.uuid4()), "revision": definition["revision"],
            "item_id": definition["id"], "item_revision": definition["revision"],
            "pack_id": pack["pack_id"], "pack_revision": pack["revision"],
            "curriculum_revision": pack["curriculum_revision"],
            "lesson_id": lesson_id, "lesson_revision": lesson["revision"], "lesson_title": lesson["title"],
            "objective_ids": list(definition["objective_ids"]),
            "supporting_objective_ids": list(definition["supporting_objective_ids"]),
            "prompt": definition["prompt"], "options": options,
            "correct_option_id": correct, "explanation": definition["explanation"],
        })
    return snapshot


def objective_projection(pack, completed_ids=(), started_ids=()):
    completed_ids, started_ids = set(completed_ids), set(started_ids)
    domains = []
    for domain in CURRICULUM["domains"]:
        outcomes = []
        for objective in domain["objectives"]:
            identifier = objective["id"]
            lesson_ids = [lesson["id"] for lesson in pack["lessons"] if identifier in lesson["objective_ids"]]
            supporting_lesson_ids = [lesson["id"] for lesson in pack["lessons"] if identifier in lesson["supporting_objective_ids"]]
            questions = [item for item in pack["questions"] if identifier in item["objective_ids"]]
            supporting_questions = [item for item in pack["questions"] if identifier in item["supporting_objective_ids"]]
            owners = {item["lesson_id"] for item in questions}
            practice_lesson_ids = [lesson["id"] for lesson in pack["lessons"] if lesson["id"] in owners]
            coverage = "lesson_and_practice" if lesson_ids and questions else "lesson_only" if lesson_ids else "practice_only" if questions else "gap"
            completed = len(set(lesson_ids) & completed_ids)
            if coverage == "gap":
                status = "not_covered"
            elif lesson_ids and completed == len(lesson_ids):
                status = "studied"
            elif completed or (set(lesson_ids) | owners) & started_ids:
                status = "in_progress"
            else:
                status = "not_started"
            outcomes.append({
                "id": identifier, "title": objective["title"], "lesson_ids": lesson_ids,
                "lesson_count": len(lesson_ids), "question_count": len(questions),
                "practice_lesson_ids": practice_lesson_ids,
                "supporting_lesson_ids": supporting_lesson_ids,
                "supporting_question_count": len(supporting_questions), "coverage": coverage,
                "status": status, "completed_lessons": completed, "total_lessons": len(lesson_ids),
            })
        domains.append({"id": domain["id"], "title": domain["title"], "weight_percent": domain["weight_percent"], "objectives": outcomes})
    return {
        "title": "CKA objective coverage", "curriculum_revision": pack["curriculum_revision"],
        "pack_revision": pack["revision"], "source_url": CURRICULUM["source_url"],
        "verified_on": CURRICULUM["verified_on"],
        "scope": ("Every pinned objective has instruction and scored practice. Lesson completion is self-reported."
                  if pack["revision"] >= 4 else
                  "Explore partial coverage of the pinned curriculum. Find linked lessons, practice questions and gaps. Lesson completion is self-reported."),
        "domains": domains,
    }
