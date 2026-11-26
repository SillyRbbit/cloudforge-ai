"""Scheduled, cross-objective checkpoints pinned to a repaired original result."""

from collections import Counter
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import select

from . import followups, outage
from .models import OutageCheckedResult, OutageReview, OutageRun


def offer(db, run, result, day):
    if result["outcome"] not in ("hinted_repair", "unassisted_repair"):
        return
    first_miss = db.scalar(outage.result_query(run).where(OutageCheckedResult.outcome == "miss")
                           .order_by(OutageCheckedResult.draft_revision).limit(1))
    finding = next(item for item in first_miss.snapshot["feedback"] if not item["passed"])
    label = {"diagnosis": "diagnosis", "evidence": "supporting observation", "repair": "manifest repair"}[finding["id"]]
    assistance = "with a requested hint" if result["hints"] else "without requesting a hint"
    reason = (f"Your original check scored {first_miss.score}/{outage.TOTAL} and missed the {label}, "
              f"then you reached {result['score']}/{result['total']} {assistance}, so try another incident.")
    db.add(OutageReview(id=result["id"], owner_id=run.owner_id, source_run_id=run.id, source_miss_id=first_miss.id,
                        objective_id="troubleshooting-05" if run.content["answer"]["diagnosis"] == "service" else "networking-02",
                        repaired_on=day, reason=reason, status="offered", revision=1))


def open_run(db, review, cases, day):
    followups.expose(review, day, read_only=True)
    if review.run_id is None:
        if not cases:
            raise ValueError("There is no published outage recheck in this installation.")
        exposures = Counter(db.scalars(select(OutageRun.case_id).join(OutageReview, OutageReview.run_id == OutageRun.id)
                                       .where(OutageReview.owner_id == review.owner_id)))
        def priority(case_id):
            tie_break = sha256(f"{review.owner_id}:{case_id}".encode()).digest()
            return exposures[case_id], tie_break, case_id
        key = min(cases, key=priority)
        run = outage.assign(db, review.owner_id, cases[key])
        review.run_id = run.id
        review.revision += 1
        return run
    return outage.owned_run(db, review.owner_id, review.run_id)


def for_run(db, run):
    return db.scalar(select(OutageReview).where(OutageReview.run_id == run.id, OutageReview.owner_id == run.owner_id))


def record(review, result):
    if not review.first_result_id:
        review.first_result_id = result["id"]
    review.last_result_id = result["id"]
    review.revision += 1
    review.recommendation = result["recommendation"]
    if result["outcome"] == "miss":
        review.status = "needs_repair"
    else:
        review.status = "completed"
        review.outcome = result["outcome"]


def due_summary(db, review):
    repairing = review.status == "needs_repair"
    result = db.scalar(select(OutageCheckedResult).join(OutageRun).where(
        OutageCheckedResult.id == (review.last_result_id if repairing else review.id),
        OutageRun.id == (review.run_id if repairing else review.source_run_id),
        OutageRun.enrollment_id == review.enrollment_id,
    ))
    if result is None:
        raise HTTPException(404, "The saved checkpoint review result is unavailable.")
    reason = f"For your outage recheck scheduled for {review.scheduled_date}, {review.reason[0].lower()}{review.reason[1:]}"
    if repairing:
        reason = f"Your outage recheck scheduled for {review.scheduled_date} scored {result.score}/{outage.TOTAL}, so resume the saved investigation."
    proof = {"kind": "delayed_review" if repairing else "checkpoint", "objective_id": review.objective_id,
             "result_id": result.id, "run_id": result.run_id, "review_id": review.id, "exercise_id": None,
             "score": result.score, "total": outage.TOTAL, "outcome": "failed" if repairing else result.outcome}
    return {"kind": "outage", "run_id": review.run_id, "id": review.id, "objective_id": review.objective_id,
            "scheduled_date": review.scheduled_date, "status": review.status, "revision": review.revision,
            "reason": reason, "recommendation": review.recommendation, "evidence": [proof]}
