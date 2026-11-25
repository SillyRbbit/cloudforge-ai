"""An owner-scoped course outline over existing lesson, quiz and practical evidence."""
from collections import Counter

from sqlalchemy import select

from . import coach, course_final, followups
from .models import (CoachSession, CoursePosition, ExerciseResult, FollowupReview, OutageCheckedResult,
                     OutageRun, PolicyConnectionComparison)


def set_position(db, owner, kind, target):
    row = db.get(CoursePosition, owner)
    if row is None:
        db.add(CoursePosition(owner_id=owner, kind=kind, target_id=target))
    else:
        row.kind, row.target_id = kind, target


def practical_counts(db, owner):
    # Use the already recorded attribution for reviews, cases and outage checks.
    outcomes = Counter(db.scalars(select(OutageCheckedResult.outcome)
                                  .join(OutageRun).where(OutageRun.owner_id == owner)))
    reviews = dict(db.execute(select(FollowupReview.last_result_id, FollowupReview.outcome)
                              .where(FollowupReview.owner_id == owner, FollowupReview.status == "completed")).all())
    sessions = list(db.scalars(select(CoachSession.state).where(CoachSession.owner_id == owner)))
    first_transfers = {state.get("transfer_result_id") for state in sessions
                       if state.get("transfer_outcome") == "first_unassisted"}
    hint_ids = {hint["result_id"] for state in sessions for hint in state.get("hints", [])}
    hint_ids.update(db.scalars(select(PolicyConnectionComparison.repair_miss_id)
                               .join(ExerciseResult, ExerciseResult.id == PolicyConnectionComparison.result_id)
                               .where(ExerciseResult.owner_id == owner, PolicyConnectionComparison.repair_miss_id.is_not(None))))
    previous = {}
    hinted = set()
    rows = db.execute(select(ExerciseResult.id, ExerciseResult.exercise_id, ExerciseResult.score, ExerciseResult.total,
                             ExerciseResult.snapshot["case"]["outcome"].as_string().label("case_outcome"))
                      .where(ExerciseResult.owner_id == owner)
                      .order_by(ExerciseResult.exercise_id, ExerciseResult.draft_revision))
    for row in rows:
        task = row.exercise_id
        passed = row.score == row.total
        if not passed:
            if row.id in hint_ids:
                hinted.add(task)
        elif task.startswith(followups.PREFIX):
            outcomes[reviews.get(row.id)] += 1
        elif row.case_outcome:
            outcomes[row.case_outcome] += 1
        elif task == coach.TRANSFER:
            # Seeing a checked variation outside a coached fresh transfer is insufficient evidence.
            if row.id in first_transfers:
                outcomes["first_unassisted"] += 1
            elif task in hinted:
                outcomes["hinted_repair"] += 1
        elif task not in (*coach.ORIGINALS, coach.NETWORK):
            continue
        elif task not in previous:
            outcomes["first_unassisted"] += 1
        elif not previous[task]:
            outcomes["hinted_repair" if task in hinted else "unassisted_repair"] += 1
        if passed:
            hinted.discard(task)
        previous[task] = passed
    return outcomes["hinted_repair"], outcomes["unassisted_repair"] + outcomes["first_unassisted"]


def outline(db, owner, pack, curriculum, completions, attempts, finals):
    latest_active = {}
    best = {}
    for row in attempts:
        if row.status == "in_progress":
            latest_active.setdefault(row.lesson_id, row.id)
        elif row.score is not None:
            best[row.lesson_id] = max(row.score, best.get(row.lesson_id, 0))
    lessons = [{"id": l["id"], "title": l["title"], "domain_id": l["domain_id"], "objective_ids": l["objective_ids"],
                "completed": l["id"] in completions, "best_score": best.get(l["id"]),
                "active_attempt_id": latest_active.get(l["id"])} for l in pack["lessons"]]
    domains = [{**{key: d[key] for key in ("id", "title", "weight_percent")},
                "objective_ids": [obj["id"] for obj in d["objectives"]]} for d in curriculum["domains"]]
    summaries = [course_final.summary(row) for row in finals]
    lessons_read = sum(l["completed"] for l in lessons)
    complete = lessons_read == len(lessons) and any(f["passed"] for f in summaries)
    position = db.get(CoursePosition, owner)
    by_id = {lesson["id"]: lesson for lesson in lessons}
    first_unread = next((lesson["id"] for lesson in lessons if not lesson["completed"]), None)
    target = first_unread
    kind = "lesson" if target else "final"
    attempt = finals[0].id if kind == "final" and finals else None
    if position and position.kind == "final":
        saved_final = next((f for f in summaries if f["id"] == position.target_id), None)
        if saved_final and (not saved_final["passed"] or not first_unread):
            kind, target, attempt = "final", None, position.target_id
    elif position and position.target_id in by_id:
        lesson = by_id[position.target_id]
        if position.kind == "practice" and latest_active.get(lesson["id"]):
            kind, target, attempt = "practice", lesson["id"], latest_active[lesson["id"]]
        elif not lesson["completed"]:
            kind, target, attempt = position.kind, lesson["id"], None
    elif latest_active:
        target = next((l["id"] for l in lessons if l["id"] in latest_active), None)
        if target:
            kind, attempt = "practice", latest_active[target]
    if complete and not (finals and finals[0].result is None):
        kind, target, attempt = "completion", None, next(f["id"] for f in summaries if f["passed"])
    assisted, unassisted = practical_counts(db, owner)
    return {"title": "Certified Kubernetes Administrator", "pack_revision": pack["revision"],
            "curriculum_revision": curriculum["curriculum_revision"], "source_url": curriculum["source_url"],
            "started": bool(position or lessons_read or best or latest_active or finals),
            "domains": domains, "lessons": lessons, "completed": complete, "lessons_read": lessons_read,
            "quizzes_passed": sum((l["best_score"] or 0) >= 4 for l in lessons),
            "assisted_repairs": assisted, "unassisted_practicals": unassisted,
            "resume": {"kind": kind, "lesson_id": target, "attempt_id": attempt}, "finals": summaries}
