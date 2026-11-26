"""The learner's explicit link from one timed storage miss to one guided storage run."""
from sqlalchemy import select

from . import live_lab, live_practical, live_storage, practical_coach
from .database import lock_owner
from .models import LiveLabEvent, LiveLabRun, LivePractical, StoragePracticeLink


def view(db, owner, run_id, event_id):
    run = live_lab.owned(db, owner, run_id)
    source = db.get(LivePractical, run_id)
    if (source is None or not source.result or source.result["event_id"] != event_id
            or not any(f["id"] == "volume" and not f["passed"] for f in source.result["requirements"])):
        raise live_lab.LiveLabError(404, "storage_miss_not_found", "This result has no saved storage miss.")

    latest, _, resolutions = practical_coach.graded_evidence(db, owner, run, source)
    resolving = resolutions.get("volume")
    link = db.get(StoragePracticeLink, event_id)
    storage_run_id = link.storage_run_id if link else None
    replacement = cleanup = None
    state = "available"
    if link:
        storage = live_lab.owned(db, owner, storage_run_id)
        verified = dict(db.execute(select(LiveLabEvent.stage, LiveLabEvent.id)
                                   .where(LiveLabEvent.run_id == storage_run_id, LiveLabEvent.status == "verified",
                                          LiveLabEvent.stage.in_(("replace", "cleanup")))).all())
        replacement, cleanup = verified.get("replace"), verified.get("cleanup")
        if storage.status == "active":
            state = "cleanup" if storage.next_stage == "cleanup" else "resume"
        else:
            state = "complete" if storage.status == "passed" and replacement and cleanup else "abandoned"
    if resolving:
        state = "resolved"
    elif latest.run_id != run_id:
        state = "superseded"
    return dict(source=live_practical.evidence_ref(source), latest_result=live_practical.evidence_ref(latest),
                state=state, storage_run_id=storage_run_id, replacement_event_id=replacement, cleanup_event_id=cleanup,
                resolving_result=resolving, unfinished=practical_coach.unfinished_work(db, owner))


def accept(db, owner, run_id, event_id, expected_storage_run_id):
    lock_owner(db, owner)
    current = view(db, owner, run_id, event_id)
    if current["state"] != "available":
        return current
    latest = db.scalar(select(LiveLabRun).where(LiveLabRun.owner_id == owner, LiveLabRun.lab_type == live_storage.TYPE)
                       .order_by(LiveLabRun.number.desc()).limit(1))
    active_id = latest.id if latest and latest.status == "active" else None
    if active_id != expected_storage_run_id:
        raise live_lab.LiveLabError(409, "storage_practice_changed", "The available storage run changed. Reopen the practice choice.")
    storage = live_lab.start(db, owner, latest.id if latest else None, live_storage.TYPE)
    db.add(StoragePracticeLink(source_event_id=event_id, storage_run_id=storage.id))
    db.flush()
    return view(db, owner, run_id, event_id)
