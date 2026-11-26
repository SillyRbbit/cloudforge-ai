"""Verify ownership on historical links before attributing v19 records to enrollments."""
from functools import lru_cache

from sqlalchemy import JSON, inspect, select, text

from .models import (LiveLabEvent, LivePractical, NotePracticeResult, OutageCheckedResult, OutageReview,
                     PolicyConnectionComparison, SelectorNote)


# Each reference points to an existing row unless its source was intentionally deletable.
# Indirect results take their ownership from the associated run.
_LINKS = {
    "idempotency_records": {"attempt_id": "attempts"},
    "followup_reviews": dict.fromkeys(("id", "first_result_id", "last_result_id"), "exercise_results"),
    "outage_reviews": {
        "source_run_id": "outage_runs", "run_id": "outage_runs",
        **dict.fromkeys(("id", "source_miss_id", "first_result_id", "last_result_id"), "outage_results"),
    },
    "coach_blocks": {"session_id": "coach_sessions", "attempt_id": "attempts"},
    "selector_notes": {"result_id": "exercise_results"},
    "note_suggestion_dismissals": {"result_id": "exercise_results"},
    "note_practices": {"note_id": "selector_notes", "source_result_id": "exercise_results"},
    "policy_connection_comparisons": {"repair_miss_id": "exercise_results"},
    "storage_practice_links": {"storage_run_id": "live_lab_runs"},
    "course_positions": {"target_id": "course_finals"},
}


def validate_legacy_edges(connection):
    """Fail closed on inconsistent links. Valid deleted source notes keep their historical IDs."""
    inspector = inspect(connection)
    columns = inspector.get_multi_columns()

    def scope(table, alias):
        # Older incremental upgrades can temporarily contain old roots and newly created empty roots.
        names = {c["name"] for c in columns[None, table]}
        name = "owner_id" if "owner_id" in names else "enrollment_id"
        return f"{alias}.{name}"

    _validate_exact_ids(connection)
    _validate_saved_decisions(connection, scope)

    for source, links in _LINKS.items():
        for field, target in links.items():
            joins = ""
            if source == "policy_connection_comparisons":
                joins += " LEFT JOIN exercise_results origin ON origin.id = src.result_id"
                left = scope("exercise_results", "origin")
            elif source == "storage_practice_links":
                joins += " LEFT JOIN live_lab_events ev ON ev.id = src.source_event_id"
                joins += " LEFT JOIN live_lab_runs origin ON origin.id = ev.run_id"
                left = scope("live_lab_runs", "origin")
            else:
                left = scope(source, "src")
            joins += f" LEFT JOIN {target} dst ON dst.id = src.{field}"
            if target == "outage_results":
                joins += " LEFT JOIN outage_runs parent ON parent.id = dst.run_id"
                right = scope("outage_runs", "parent")
            else:
                right = scope(target, "dst")
            when = f"src.{field} IS NOT NULL"
            if (source, field) == ("note_practices", "note_id"):
                when += " AND dst.id IS NOT NULL"
            if source == "course_positions":
                when += " AND src.kind = 'final'"
            query = (f"SELECT 1 FROM {source} src{joins} WHERE {when} "
                     f"AND ({left} IS NULL OR {right} IS NULL OR {left} <> {right}) LIMIT 1")
            if connection.execute(text(query)).first():
                raise RuntimeError(f"Inconsistent learner ownership on {source}.{field}; migration stopped")

def _decision_links(state):
    """Only server-generated link fields are IDs. Manifests, learner text and content IDs are opaque."""
    for proof in state.get("evidence", []):
        outage = bool(proof.get("run_id")) or proof.get("kind") == "checkpoint"
        target = "attempts" if proof.get("kind") == "quiz" else ("outage_results" if outage else "exercise_results")
        yield target, proof.get("result_id")
        yield "outage_runs", proof.get("run_id")
        yield "outage_reviews" if outage else "followup_reviews", proof.get("review_id")
    if state.get("action") == "checkpoint":
        yield "outage_runs", state.get("target_id")
    elif state.get("action") == "followup":
        yield "review", state.get("target_id")
    for key in ("due_review", "last_review", "switch_candidate"):
        review = state.get(key)
        if review:
            outage = review.get("kind") == "outage"
            yield "outage_reviews" if outage else "followup_reviews", review.get("id")
            yield "outage_results" if outage else "exercise_results", review.get("result_id")
            yield "outage_runs", review.get("run_id")
            yield from _decision_links(review)
    if state.get("activity_candidate"):
        yield from _decision_links(state["activity_candidate"])
    yield "review", state.get("selected_review")
    for review_id in state.get("deferred_reviews", []):
        yield "review", review_id
    for key in ("repair_result_id", "transfer_result_id"):
        yield "exercise_results", state.get(key)
    for key in ("repair_focus", "network_focus", "network_outcome"):
        yield "exercise_results", (state.get(key) or {}).get("result_id")
    for hint in state.get("hints", []):
        yield "exercise_results", hint.get("result_id")
    redirect = state.get("redirect", {})
    if redirect.get("action") in ("original", "diagnostic"):
        yield "exercise_results" if redirect["action"] == "original" else "attempts", redirect.get("marker")


def _validate_saved_decisions(connection, scope):
    # Look up referenced identities only, and bound the cache even on a long-lived installation.
    @lru_cache(maxsize=2048)
    def owner_of(target, record_id):
        if target == "review":
            return owner_of("followup_reviews", record_id) or owner_of("outage_reviews", record_id)
        if target == "outage_results":
            sql = (f"SELECT {scope('outage_runs', 'r')} FROM outage_runs r "
                   "JOIN outage_results e ON e.run_id = r.id WHERE e.id = :id")
        else:
            sql = f"SELECT {scope(target, 'r')} FROM {target} r WHERE r.id = :id"
        return connection.scalar(text(sql), {"id": record_id})

    for table, column in (("study_plans", "entries"), ("coach_sessions", "state"), ("coach_blocks", "activity"),
                          ("service_case_progress", "hints"), ("outage_runs", "hints")):
        statement = text(f"SELECT {scope(table, 'r')}, r.{column} AS saved FROM {table} r").columns(saved=JSON)
        for owner, saved in connection.execute(statement):
            if table == "study_plans":
                links = (("attempts", entry.get("source_attempt_id")) for entry in saved)
            elif column == "hints":
                target = "outage_results" if table == "outage_runs" else "exercise_results"
                links = ((target, hint.get(key)) for hint in saved for key in ("result_id", "used_during_repair"))
            else:
                links = _decision_links(saved)
            for target, value in links:
                if value is not None and owner_of(target, value) != owner:
                    raise RuntimeError(f"Inconsistent learner link in {table}.{column} to {target}; migration stopped")


def _validate_exact_ids(connection):
    # These snapshots include identity in addition to the actual key/foreign key.
    for payload, field, identity in (
        (SelectorNote.evidence, "result_id", SelectorNote.result_id),
        (PolicyConnectionComparison.answer, "result_id", PolicyConnectionComparison.result_id),
        (NotePracticeResult.snapshot, "id", NotePracticeResult.id),
        (OutageCheckedResult.snapshot, "id", OutageCheckedResult.id),
        (OutageCheckedResult.snapshot, "run_id", OutageCheckedResult.run_id),
    ):
        if connection.scalar(select(1).where(payload[field].as_string() != identity).limit(1)):
            raise RuntimeError(f"Inconsistent saved identity in {payload}.{field}; migration stopped")

    # The original and delayed results of a review must point back to their respective run.
    for result_id, run_id in ((OutageReview.id, OutageReview.source_run_id),
                              (OutageReview.source_miss_id, OutageReview.source_run_id),
                              (OutageReview.first_result_id, OutageReview.run_id),
                              (OutageReview.last_result_id, OutageReview.run_id)):
        right_run = select(OutageCheckedResult.id).where(
            OutageCheckedResult.id == result_id, OutageCheckedResult.run_id == run_id,
        ).exists()
        if connection.scalar(select(1).where(result_id.is_not(None), ~right_run).limit(1)):
            raise RuntimeError(f"Inconsistent saved outage review run for {result_id}; migration stopped")

    # Even two live attempts in the same enrollment must keep their own observed submission.
    event_id = LivePractical.result["event_id"].as_string()
    matched = select(LiveLabEvent.id).where(LiveLabEvent.id == event_id,
                                            LiveLabEvent.run_id == LivePractical.run_id).exists()
    if connection.scalar(select(1).select_from(LivePractical).where(event_id.is_not(None), ~matched).limit(1)):
        raise RuntimeError("Inconsistent live_practicals.result event; migration stopped")
