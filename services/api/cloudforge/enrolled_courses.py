"""Public outlines and server-only frozen practice forms for one explicit edition and release."""
import secrets
import sqlite3
import uuid
from contextlib import contextmanager

from . import packages
from .catalog import CURRICULUM, get_pack, snapshot_questions
from .content_registry import CKA_EDITION
from .package_store import PackageStore

CKA = ("cncf", "cka", CKA_EDITION)
COURSE_PRACTICE = "_practice"  # Package activity IDs must begin with a lowercase letter.
MAX_LEARNER_REVISION = 2**31 - 1


class CatalogUnavailable(Exception):
    pass


@contextmanager
def registry_read():
    try:
        yield
    except (KeyError, OSError, ValueError, sqlite3.Error) as exc:
        raise CatalogUnavailable("The published course could not be read.") from exc


def active_releases(selected_pack):
    with registry_read():
        active = packages.catalog(packages.registry_path())["active"]
    return {identity(row): row for row in active}


def identity(row):
    return (row["vendor_id"], row["certification_id"], row["exam_version"])


def enrollment_identity(row):
    return (row.vendor_id, row.certification_id, row.exam_version)


def _lesson_content(lesson):
    sections = lesson["sections"]
    def section_text(section):
        return "\n".join([*section["paragraphs"], *([section["code"]] if section.get("code") else [])])
    worked = next((section_text(s) for s in sections if s["heading"].lower() == "worked example"), "")
    return {"title": lesson["title"], "learning_outcome": lesson["subtitle"], "worked_example": worked,
            "body": "\n\n".join(s["heading"] + "\n" + section_text(s) for s in sections)}


def load(edition, revision):
    if edition == CKA:
        pack = get_pack(revision)
        lessons = {l["id"]: {**_lesson_content(l), "revision": l["revision"]} for l in pack["lessons"]}
        groups = {key: [] for key in lessons}
        for item in pack["questions"]:
            groups[item["lesson_id"]].append(item["id"])
        mapped = {objective for item in (*pack["lessons"], *pack["questions"]) for objective in item["objective_ids"]}
        return dict(edition=edition, revision=revision, title="Certified Kubernetes Administrator", lessons=lessons,
                    groups=groups, question_count=len(pack["questions"]), covered=len(mapped),
                    objectives=sum(len(d["objectives"]) for d in CURRICULUM["domains"]), unavailable_reason=None)

    store = PackageStore(packages.registry_path(), {})
    with registry_read():
        data = store.read_course(*edition, revision)
    activities = data["activities"]
    lessons = {k: {**v["content"], "revision": v["revision"]} for k, v in activities.items() if v["kind"] == "lesson"}
    study_path = data.get("study_path", [])
    if study_path:
        domains = data["curriculum"]["domains"].values()
        lessons = {key: lessons[key] for key in dict.fromkeys([*study_path, *lessons])}
        for key, lesson in lessons.items():
            activity = activities[key]
            lesson["sources"] = activity["sources"]
            lesson["prerequisites"] = [{"id": p, "title": lessons[p]["title"]}
                                       for p in activity["prerequisite_ids"] if p in lessons]
            lesson["domains"] = [d["title"] for d in domains
                                 if set(activity["direct_objective_ids"]).intersection(d["objectives"])]
    groups = {key: [] for key in lessons}
    questions = {k: v for k, v in activities.items() if v["kind"] == "question"}
    for key, question in questions.items():
        # A question may depend on several activities. Place it once, with its
        # first explicit lesson prerequisite. Standalone items remain available.
        group = next((p for p in question["prerequisite_ids"] if p in lessons), COURSE_PRACTICE)
        groups.setdefault(group, []).append(key)
    if COURSE_PRACTICE in groups:
        lessons[COURSE_PRACTICE] = dict(title="Course practice", body="", learning_outcome="", worked_example="", revision=1)
    reason = None
    if not lessons:
        reason = "This release has no learner activities."
    elif revision > MAX_LEARNER_REVISION or any(l["revision"] > MAX_LEARNER_REVISION for l in lessons.values()):
        reason = "This release uses a revision outside the learner database’s supported range."
    mapped = {o for v in activities.values() for o in v["direct_objective_ids"]}
    return dict(edition=edition, revision=revision, title=data["metadata"]["title"], lessons=lessons, groups=groups, study_path=study_path,
                domains=data["curriculum"]["domains"],
                lesson_objectives={k: v["direct_objective_ids"] for k, v in activities.items() if v["kind"] == "lesson"},
                question_count=len(questions), questions=questions, curriculum=data["metadata"]["curriculum_revision"],
                objectives=sum(len(d["objectives"]) for d in data["curriculum"]["domains"].values()),
                covered=len(mapped), unavailable_reason=reason)


def card(data, enrollment, generation):
    vendor, certification, exam = data["edition"]
    return dict(vendor_id=vendor, certification_id=certification, exam_version=exam, title=data["title"],
                package_revision=data["revision"], generation=generation, is_cka=data["edition"] == CKA,
                enrollment_id=enrollment.id if enrollment else None, enrolled_revision=enrollment.package_revision if enrollment else None,
                lesson_count=len(data["lessons"]) - int(COURSE_PRACTICE in data["lessons"]), question_count=data["question_count"],
                covered_objective_count=data["covered"], objective_count=data["objectives"], unavailable_reason=data["unavailable_reason"])


def snapshot(data, lesson_id):
    if data["edition"] == CKA:
        return snapshot_questions(lesson_id, data["revision"])
    store = PackageStore(packages.registry_path(), {})
    frozen = []
    for key in data["groups"][lesson_id]:
        item = data["questions"][key]
        with registry_read():
            grade = store.read_grading(*data["edition"], data["revision"], key)
        content = item["content"]
        ids = {choice["id"]: str(uuid.uuid4()) for choice in content["options"]}
        options = [{"id": ids[choice["id"]], "text": choice["text"]} for choice in content["options"]]
        if item["strategy_id"] == "multi-select-v1":
            frozen_grading = dict(correct_option_ids=[ids[key] for key in grade["correct_option_ids"]],
                                  option_explanations={ids[k]: v for k, v in grade["option_explanations"].items()})
            if "source_passage" in content:
                frozen_grading.update(source_passage=content["source_passage"], ai_reply=content["ai_reply"])
        else:
            frozen_grading = dict(correct_option_id=ids[grade["correct_option_id"]], explanation=grade["explanation"])
        if data["study_path"]:
            review_lessons = [{"id": k, "title": data["lessons"][k]["title"]} for k in item["prerequisite_ids"]
                              if k in data["lessons"] and k != lesson_id]
            if review_lessons:
                frozen_grading["review_lessons"] = review_lessons
        secrets.SystemRandom().shuffle(options)
        frozen.append(dict(id=str(uuid.uuid4()), item_id=key, item_revision=item["revision"], prompt=item["content"]["prompt"],
                           options=options, **frozen_grading,
                           pack_id="/".join(data["edition"]), pack_revision=data["revision"], curriculum_revision=data["curriculum"],
                           lesson_title=data["lessons"][lesson_id]["title"], objective_ids=item["direct_objective_ids"],
                           strategy_id=item["strategy_id"], validator_id=item["validator_id"]))
    return frozen
