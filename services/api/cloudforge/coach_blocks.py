"""Fixed calendar reservations for dashboard recommendations."""
from collections import defaultdict
from copy import deepcopy
from datetime import date, timedelta
from hashlib import sha256
import json

from sqlalchemy import select

from . import coach
from .models import Attempt, CoachBlock, FollowupReview, OutageReview

MINUTES = 15
ACTIVITY_FIELDS = ("objective_id", "action", "target_id", "reason")


def activity(state):
    return {**{key: state[key] for key in ACTIVITY_FIELDS}, "evidence": deepcopy(state.get("evidence", []))}


def decision_key(decision):
    return sha256(json.dumps(decision, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def reservations(db, owner):
    """Additional dated work outside the saved lesson and quiz-review entries."""
    for model in (FollowupReview, OutageReview, CoachBlock):
        statuses = ("scheduled",) if model == CoachBlock else ("scheduled", "needs_repair")
        dates = select(model.scheduled_date).where(model.owner_id == owner, model.status.in_(statuses))
        for day in db.scalars(dates):
            yield {"scheduled_date": day, "estimated_minutes": MINUTES}


def available_dates(plan, reserved, day):
    if plan is None:
        return {}, "Create a study plan with a weekly time budget to see available dates."
    start = date.fromisoformat(plan["start_date"])
    budget = plan["weekly_minutes"]
    occupied, used = set(), defaultdict(int)
    for entry in [*plan["entries"], *reserved]:
        if entry.get("completed") or entry.get("skipped"):
            continue
        scheduled = date.fromisoformat(entry["scheduled_date"])
        occupied.add(scheduled)
        used[(scheduled - start).days // 7] += entry["estimated_minutes"]
    dates = {}
    for offset in range(7):
        slot = date.fromisoformat(day) + timedelta(days=offset)
        week = (slot - start).days // 7
        free = budget - used[week]
        if slot >= start and slot not in occupied and free >= MINUTES:
            dates[slot.isoformat()] = (f"{slot.isoformat()} is open, and {free} of your {budget} weekly minutes "
                                       "are available before this 15-minute block.")
    return dates, next(iter(dates.values()), "No open date fits a 15-minute block within your weekly budget in the next seven days.")


def decision_now(db, owner, session, day, review_sources):
    # Run the same dashboard selection on a copy; opening a block cannot switch the active session.
    state = deepcopy(session.state)
    if session.status != "active":
        state.pop("deferred_reviews", None)
    state.pop("redirect", None)
    state.pop("activity_candidate", None)
    state.pop("selected_review", None)
    state.pop("due_review", None)
    state.pop("review_first", None)
    coach.select_regular(db, owner, state)
    coach.choose_review(db, owner, state, day, review_sources, prioritize=True)
    if state.get("selected_review"):
        due = state["due_review"]
        return {"objective_id": due["objective_id"], "action": "followup", "target_id": due["id"],
                "reason": due["reason"], "evidence": due["evidence"]}
    return activity(state)


def pinned_attempt(db, owner, decision):
    if decision["action"] == "diagnostic":
        return db.scalar(select(Attempt.id).where(Attempt.owner_id == owner,
                         Attempt.lesson_id == decision["target_id"], Attempt.status == "in_progress"))


def view(row, current=None):
    candidate = None
    if current and row.status == "scheduled" and current != row.activity:
        key = decision_key(current)
        if current["action"] == "followup" or key != row.baseline_key:
            candidate = current
    return {"id": row.id, "session_id": row.session_id, "revision": row.revision, "status": row.status,
            "scheduled_date": row.scheduled_date, "date_reason": row.date_reason, "activity": row.activity,
            "attempt_id": row.attempt_id, "candidate": candidate,
            "candidate_key": decision_key(candidate) if candidate else None}
