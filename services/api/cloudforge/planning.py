"""Deterministic scheduling; persisted dates are never silently regenerated."""

from collections import defaultdict
from datetime import date, timedelta
import uuid

from .catalog import LESSONS, LESSON_BY_ID


def lesson_entry_id(enrollment_id, lesson_id):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"cloudforge-plan:{enrollment_id}:{lesson_id}"))


def generate_entries(owner_id, start_date, weekly_minutes, completed_ids, fixed_reviews=(), catalog_lessons=None):
    start = date.fromisoformat(start_date)
    day_offset = 0
    used = defaultdict(int)
    occupied = set()
    for review in fixed_reviews:
        offset = (date.fromisoformat(review["scheduled_date"]) - start).days
        occupied.add(offset)
        if not review.get("completed", False) and not review.get("skipped", False):
            used[offset // 7] += review.get("estimated_minutes", 10)
    entries = []
    for lesson in (LESSONS if catalog_lessons is None else catalog_lessons):
        minutes = lesson["minutes"] + 10
        cost = 0 if lesson["id"] in completed_ids else minutes
        while True:
            if day_offset in occupied:
                day_offset += 1
                continue
            week = day_offset // 7
            if cost and used[week] + cost > weekly_minutes:
                day_offset = (week + 1) * 7
                continue
            break
        scheduled_date = (start + timedelta(days=day_offset)).isoformat()
        entries.append({
            "id": lesson_entry_id(owner_id, lesson["id"]),
            "lesson_id": lesson["id"], "scheduled_date": scheduled_date, "skipped": False,
        })
        used[week] += cost
        day_offset += 1
    return entries


def plan_view(plan, completed_ids, catalog_lessons=None, review_titles=None, reservations=()):
    active_lessons = LESSONS if catalog_lessons is None else catalog_lessons
    active_ids = {lesson["id"] for lesson in active_lessons}
    lesson_by_id = {lesson["id"]: lesson for lesson in active_lessons}
    review_titles = review_titles or {}
    entries = []
    for record in plan.entries:
        lesson = lesson_by_id.get(record["lesson_id"]) or LESSON_BY_ID[record["lesson_id"]]
        source_attempt_id = record.get("source_attempt_id")
        is_review = source_attempt_id is not None
        review_title = record.get("source_lesson_title") or review_titles.get(source_attempt_id) or lesson["title"]
        entries.append({
            **record, "source_attempt_id": source_attempt_id,
            "title": f"Review: {review_title}" if is_review else lesson["title"],
            "estimated_minutes": 10 if is_review else lesson["minutes"] + 10,
            "completed": bool(record.get("completed", False)) if is_review else lesson["id"] in completed_ids,
        })
    remaining = [entry for entry in entries if not entry["completed"] and not entry["skipped"]]
    weekly = defaultdict(int)
    start = date.fromisoformat(plan.start_date)
    for entry in (*remaining, *reservations):
        bucket = (date.fromisoformat(entry["scheduled_date"]) - start).days // 7
        weekly[bucket] += entry["estimated_minutes"]
    warnings = []
    planned_lessons = {entry["lesson_id"] for entry in entries if entry["source_attempt_id"] is None}
    if active_ids - planned_lessons:
        warnings.append("New lessons are available. Regenerate the plan to include them; your saved dates and reviews have not been changed.")
    for bucket, minutes in sorted(weekly.items()):
        if minutes > plan.weekly_minutes:
            week_start = (start + timedelta(days=bucket * 7)).isoformat()
            warnings.append(f"Week starting {week_start} has {minutes} minutes of remaining work, above your {plan.weekly_minutes}-minute budget.")
    by_lesson = {entry["lesson_id"]: entry for entry in entries if entry["source_attempt_id"] is None}
    for entry in remaining:
        if entry["source_attempt_id"] is not None:
            continue
        for prerequisite_id in (lesson_by_id.get(entry["lesson_id"]) or LESSON_BY_ID[entry["lesson_id"]])["prerequisite_ids"]:
            prerequisite = by_lesson.get(prerequisite_id)
            if prerequisite is None:
                warnings.append(f"The prerequisite for {entry['title']} is missing from this saved plan. Regenerate the plan to include it.")
                continue
            if prerequisite["completed"]:
                continue
            if prerequisite["skipped"]:
                warnings.append(f"{entry['title']} depends on {prerequisite['title']}, which is skipped.")
            elif prerequisite["scheduled_date"] >= entry["scheduled_date"]:
                warnings.append(f"Schedule {prerequisite['title']} before {entry['title']} to follow the suggested learning order.")
    return {
        "revision": plan.revision, "weekly_minutes": plan.weekly_minutes,
        "start_date": plan.start_date, "entries": entries,
        "remaining_minutes": sum(weekly.values()),
        "warnings": warnings,
    }
