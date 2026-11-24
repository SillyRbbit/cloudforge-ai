"""Deterministic scheduling; persisted dates are never silently regenerated."""

from collections import defaultdict
from datetime import date, timedelta
import uuid

from .catalog import LESSONS, LESSON_BY_ID


def generate_entries(owner_id, start_date, weekly_minutes, completed_ids, fixed_reviews=()):
    start = date.fromisoformat(start_date)
    day_offset = 0
    used = defaultdict(int)
    occupied = set()
    for review in fixed_reviews:
        offset = (date.fromisoformat(review["scheduled_date"]) - start).days
        occupied.add(offset)
        if not review.get("completed", False) and not review.get("skipped", False):
            used[offset // 7] += 10
    entries = []
    for lesson in LESSONS:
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
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"cloudforge-plan:{owner_id}:{lesson['id']}")),
            "lesson_id": lesson["id"], "scheduled_date": scheduled_date, "skipped": False,
        })
        used[week] += cost
        day_offset += 1
    return entries


def plan_view(plan, completed_ids):
    entries = []
    for record in plan.entries:
        lesson = LESSON_BY_ID[record["lesson_id"]]
        source_attempt_id = record.get("source_attempt_id")
        is_review = source_attempt_id is not None
        entries.append({
            **record, "source_attempt_id": source_attempt_id,
            "title": f"Review: {lesson['title']}" if is_review else lesson["title"],
            "estimated_minutes": 10 if is_review else lesson["minutes"] + 10,
            "completed": bool(record.get("completed", False)) if is_review else lesson["id"] in completed_ids,
        })
    remaining = [entry for entry in entries if not entry["completed"] and not entry["skipped"]]
    weekly = defaultdict(int)
    start = date.fromisoformat(plan.start_date)
    for entry in remaining:
        bucket = (date.fromisoformat(entry["scheduled_date"]) - start).days // 7
        weekly[bucket] += entry["estimated_minutes"]
    warnings = []
    for bucket, minutes in sorted(weekly.items()):
        if minutes > plan.weekly_minutes:
            week_start = (start + timedelta(days=bucket * 7)).isoformat()
            warnings.append(f"Week starting {week_start} has {minutes} minutes of remaining work, above your {plan.weekly_minutes}-minute budget.")
    by_lesson = {entry["lesson_id"]: entry for entry in entries if entry["source_attempt_id"] is None}
    for entry in remaining:
        if entry["source_attempt_id"] is not None:
            continue
        for prerequisite_id in LESSON_BY_ID[entry["lesson_id"]]["prerequisite_ids"]:
            prerequisite = by_lesson[prerequisite_id]
            if prerequisite["completed"]:
                continue
            if prerequisite["skipped"]:
                warnings.append(f"{entry['title']} depends on {prerequisite['title']}, which is skipped.")
            elif prerequisite["scheduled_date"] >= entry["scheduled_date"]:
                warnings.append(f"Schedule {prerequisite['title']} before {entry['title']} to follow the suggested learning order.")
    return {
        "revision": plan.revision, "weekly_minutes": plan.weekly_minutes,
        "start_date": plan.start_date, "entries": entries,
        "remaining_minutes": sum(entry["estimated_minutes"] for entry in remaining),
        "warnings": warnings,
    }
