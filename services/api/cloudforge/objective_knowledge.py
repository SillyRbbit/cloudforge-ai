"""Read the learner's frozen knowledge items and submitted course-final findings."""
from time import time

from sqlalchemy import select
from sqlalchemy.orm import load_only

from .catalog import answer_is_correct
from .evidence_item import item, link, route
from .models import Attempt, CourseFinal


def _mapped_questions(snapshot, objective):
    # Early snapshots have no direct objective mapping. The current pack cannot reconstruct it.
    return [q for q in snapshot if objective in q.get("objective_ids", ())]


def _lesson_items(db, owner, objective):
    items = []
    seen_lessons = set()
    rows = db.scalars(select(Attempt).where(Attempt.owner_id == owner)
                      .order_by(Attempt.started_at, Attempt.id))
    for row in rows:
        repeated = row.lesson_id in seen_lessons
        seen_lessons.add(row.lesson_id)
        if row.status not in ("submitted", "expired") or row.score is None:
            continue
        questions = _mapped_questions(row.snapshot, objective)
        if not questions:
            continue
        correct = sum(answer_is_correct(row.responses, q) for q in questions)
        frozen = questions[0]
        versions = [f"Lesson revision {row.lesson_revision}"]
        if frozen.get("pack_revision") is not None:
            versions.append(f"Content pack {frozen['pack_revision']}")
        if frozen.get("curriculum_revision"):
            versions.append(f"Curriculum {frozen['curriculum_revision']}")
        revisions = sorted({q["item_revision"] for q in questions if "item_revision" in q})
        if revisions:
            versions.append("Question revisions " + ", ".join(map(str, revisions)))
        status = "Time expired" if row.status == "expired" else "Submitted"
        items.append(item(
            f"quiz:{row.id}", "knowledge", frozen.get("lesson_title") or "Lesson knowledge check",
            f"{correct}/{len(questions)} correct · {status}",
            "Only questions directly mapped to this objective in the saved quiz are included.",
            href=route("history", row.id, row.lesson_id), at=row.submitted_at, versions=versions,
            exposure="Repeat lesson practice" if repeated else "First recorded lesson attempt",
        ))
    return items


def _final_items(db, owner, objective):
    items = []
    pending_capstones = []
    rows = db.scalars(select(CourseFinal).options(load_only(CourseFinal.id, CourseFinal.number, CourseFinal.snapshot,
                                                          CourseFinal.result)).where(CourseFinal.owner_id == owner,
                                                          CourseFinal.result.is_not(None)).order_by(CourseFinal.number))
    for row in rows:
        snap, result = row.snapshot, row.result
        href = route("course", "final", row.id)
        versions = [f"Content pack {snap['course_pack_revision']}", f"Final form revision {snap['form_revision']}",
                    f"Curriculum {snap['curriculum_revision']}"]
        exposure = ("Repeat final form" if not snap["fresh"] else
                    "First final form" if row.number == 1 else "Retry on a fresh final form")
        selected = {q["id"] for q in snap["questions"] if q["objective_id"] == objective}
        reviews = [q for q in result["review"] if q["id"] in selected]
        if reviews:
            correct = sum(q["correct"] for q in reviews)
            items.append(item(
                f"final-knowledge:{row.id}", "knowledge", f"Course final {row.number} · knowledge",
                f"{correct}/{len(reviews)} correct",
                "The submitted final recorded these answers on questions mapped to this objective.",
                href=href, exposure=exposure, versions=versions,
            ))
        tasks = {t["id"] for t in snap["tasks"] if t["objective_id"] == objective}
        checks = [f for f in result["findings"] if f["task_id"] in tasks]
        if checks:
            passed = {f["id"] for f in checks if f["passed"]}
            failed = {f["id"] for f in checks if not f["passed"]}
            entry = item(
                f"final-capstone:{row.id}", "manifest", f"Course final {row.number} · capstone",
                f"{len(passed)}/{len(checks)} requirements met · manifest checked",
                "The local grader checked the submitted manifest against this objective’s capstone requirements.",
                href=href, exposure=exposure, versions=[*versions, f"Grader revision {snap['grader_revision']}"],
                finding="miss" if failed else "met",
            )
            for prior, missed in pending_capstones:
                if prior["resolved_by"] is None and missed <= passed:
                    prior["resolved_by"] = link(f"Open resolving course final {row.number}", href)
            if failed:
                pending_capstones.append((entry, failed))
            items.append(entry)
    return items


def knowledge_items(db, owner, objective_id):
    return _lesson_items(db, owner, objective_id) + _final_items(db, owner, objective_id)


def knowledge_resume(db, owner, objective_id):
    # Never settle an elapsed quiz deadline or create an attempt from this projection.
    active = db.scalars(select(Attempt).where(Attempt.owner_id == owner, Attempt.status == "in_progress",
                                              Attempt.deadline_at > time()).order_by(Attempt.started_at, Attempt.id))
    for row in active:
        if _mapped_questions(row.snapshot, objective_id):
            return dict(label="Resume saved quiz",
                        href=route("practice", row.lesson_id, row.id),
                        reason="An unfinished quiz contains questions mapped to this objective.")
    finals = db.scalars(select(CourseFinal).where(CourseFinal.owner_id == owner, CourseFinal.result.is_(None))
                       .order_by(CourseFinal.number))
    for row in finals:
        if any(q["objective_id"] == objective_id for q in [*row.snapshot["questions"], *row.snapshot["tasks"]]):
            return dict(label="Resume saved course final", href=route("course", "final", row.id),
                        reason="Your assigned course final has unfinished work for this objective.")
    return None
