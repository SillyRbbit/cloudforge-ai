"""Owner-scoped, read-only view over the original learning and practical ledgers."""
from urllib.parse import quote

from sqlalchemy import select

from . import coach, followups, objective_checks, objective_knowledge, objective_live, service_case
from .catalog import objective_projection
from .evidence_item import item, link, route
from .models import Completion, ExerciseDraft, ExerciseResult, FollowupReview, OutageReview, OutageRun

OBJECTIVES = frozenset(objective_live.REQUIREMENTS)
LIMITS = {
    "troubleshooting-05": "These Service cases cover selector and endpoint routing. DNS and other causes of application connectivity failures need separate evidence.",
    "networking-02": "The practical checks one ingress path. Egress rules and other peer or port combinations need separate evidence.",
    "storage-03": "The live workflow checks persistence across Pod replacement. Node loss and recovery from backup need separate evidence.",
}


def unfinished(db, owner, objective, live_resume, published):
    for session in coach.active_sessions(db, owner):
        if session.state.get("objective_id") == objective:
            return dict(label="Resume saved coach session", href="?coach=" + quote(session.id, safe="") + "#coach",
                        reason="Your active coach session already has a saved activity on this objective.")
    if live_resume:
        return live_resume
    knowledge = objective_knowledge.knowledge_resume(db, owner, objective)
    if knowledge:
        return knowledge
    if objective == "storage-03":
        return None
    source = coach.NETWORK if objective == coach.NETWORKING else service_case.ID
    # The checkpoint is assigned to both objectives. Looking here must never identify an active variant's cause.
    run = db.scalar(select(OutageRun.id).where(OutageRun.owner_id == owner, OutageRun.status == "active")
                    .order_by(OutageRun.sequence.desc()).limit(1))
    if run:
        return dict(label="Resume saved checkpoint", href=route("checkpoint", run),
                    reason="Your assigned outage checkpoint has an unfinished investigation.")
    draft = db.get(ExerciseDraft, (owner, source))
    if draft and source in published:
        checked = db.scalar(select(ExerciseResult.draft_revision).where(ExerciseResult.owner_id == owner,
                            ExerciseResult.exercise_id == source).order_by(ExerciseResult.draft_revision.desc()).limit(1))
        if checked is None or draft.revision > checked:
            return dict(label="Resume saved draft", href=route("exercise", source),
                        reason="Your saved draft contains edits that have not been checked.")
    return None


def due_review(db, owner, objective, now):
    sources = [key for key, value in followups.SOURCE_OBJECTIVES.items() if value == objective]
    day = followups.today(now)
    candidates = []
    for model, scope in ((FollowupReview, FollowupReview.source_exercise_id.in_(sources)),
                         (OutageReview, OutageReview.objective_id == objective)):
        row = db.scalar(select(model).where(model.owner_id == owner, scope, model.scheduled_date <= day,
                        model.status.in_(("scheduled", "needs_repair"))).order_by(model.scheduled_date, model.id).limit(1))
        if row:
            candidates.append(row)
    if candidates:
        first = min(candidates, key=lambda r: (r.scheduled_date, r.id))
        return dict(label="Open due review", href=route("coach-review", first.id),
                    reason=f"Your follow-up review for this objective was scheduled for {first.scheduled_date}.")
    return None


def next_action(db, owner, objective, live_resume, items, lessons, published, now):
    resume = unfinished(db, owner, objective, live_resume, published)
    if resume:
        return resume
    due = due_review(db, owner, objective, now)
    if due:
        return due
    for row in items:
        if row["finding"] != "miss" or row["resolved_by"] or not row["href"]:
            continue
        if row["kind"] == "timed_live":
            if objective == "storage-03":
                return dict(label="View linked storage practice", href=row["href"] + "/storage-practice",
                            reason="This timed result missed the storage readback requirement.")
            return dict(label="Open practical coaching", href=row["href"] + "/coach",
                        reason="This graded practical finding identifies an observation to revisit.")
        return dict(label="Review saved finding", href=row["href"],
                    reason="This check contains an unresolved finding on the selected objective.")
    if lessons:
        lesson = next((lesson for lesson in lessons if not lesson["completed"]), lessons[0])
        return dict(label="Open " + lesson["title"], href=route("lesson", lesson["id"]),
                    reason="This lesson provides instruction and practice directly mapped to the objective.")
    return None


def project(db, owner, objective, pack, catalog_exercises, now):
    completed = dict(db.execute(select(Completion.lesson_id, Completion.completed_at)
                                .where(Completion.owner_id == owner)).all())
    coverage = next(row for domain in objective_projection(pack, completed)["domains"]
                    for row in domain["objectives"] if row["id"] == objective)
    lessons = [dict(id=row["id"], title=row["title"], completed=row["id"] in completed)
               for row in pack["lessons"] if row["id"] in coverage["lesson_ids"]]
    published = {task["id"] for task in catalog_exercises if task["objective_id"] == objective}
    rows = [item("study:" + row["id"], "study", row["title"], "Marked as studied",
                 "You marked this lesson complete.", at=completed[row["id"]], href=route("lesson", row["id"]))
            for row in lessons if row["completed"]]
    rows.extend(objective_knowledge.knowledge_items(db, owner, objective))
    if objective != "storage-03":
        rows.extend(objective_checks.exercise_items(db, owner, objective, published))
        rows.extend(objective_checks.checkpoint_items(db, owner, objective))
    if objective == coach.TROUBLE:
        rows.extend(objective_checks.note_items(db, owner))
    live_rows, live_resume = objective_live.live_items(db, owner, objective, now)
    rows.extend(live_rows)
    rows.sort(key=lambda row: (row["at"] or "", row["id"]), reverse=True)
    remaining = [LIMITS[objective]]
    if not any(row["kind"] == "knowledge" for row in rows):
        remaining.append("No scored knowledge questions are recorded for this objective.")
    if not any(row["kind"] == "timed_live" and row["finding"] == "met" for row in rows):
        remaining.append("No timed live submission has met this objective’s practical requirement.")
    return dict(objective_id=objective, title=coverage["title"], items=rows, remaining=remaining,
                coverage=dict(lessons=[link(row["title"], route("lesson", row["id"])) for row in lessons],
                              lesson_ids=coverage["lesson_ids"], lesson_count=coverage["lesson_count"],
                              question_count=coverage["question_count"], completed_lessons=coverage["completed_lessons"],
                              exercise_count=len(published)),
                next_action=next_action(db, owner, objective, live_resume, rows, lessons, published, now))
