"""Link an exact timed Service miss to learner-chosen guided practice."""
from sqlalchemy import select

from . import live_lab, practical_coach
from .database import lock_owner
from .models import LiveLabEvent, ServicePracticeLink
from .timed_reference import historical_reference
from .objective_live import checked_miss, first_resolving_submission, requirement_observation


def observation(fields):
    observed = requirement_observation("service", fields)
    count = observed["ready_endpoints"]
    parts = []
    if count is not None:
        parts.append(f"the Service had {count} ready endpoint{'s' if count != 1 else ''}")
    if observed["api_targets_only"] is not None:
        parts.append("the target set matched the intended API pair" if observed["api_targets_only"]
                     else "the target set differed from the intended API pair")
    if observed["client_access"] is not None:
        parts.append("intended client access " + ("succeeded" if observed["client_access"] else "failed"))
    if not parts:
        return "The saved grade records a Service routing miss. Detailed observations are unavailable."
    return ". ".join(part[0].upper() + part[1:] for part in parts) + "."


def view(db, owner, run_id, event_id):
    row = checked_miss(db, owner, run_id, event_id, "service")
    if row is None:
        raise live_lab.LiveLabError(404, "service_miss_not_found", "This timed Service routing miss could not be found.")
    exam, number, fields = row
    resolution = first_resolving_submission(db, owner, number, "service")
    link = db.get(ServicePracticeLink, event_id)
    state, events = "available", []
    if link:
        run = live_lab.owned(db, owner, link.service_run_id)
        if run.lab_type != "service":
            raise live_lab.LiveLabError(409, "service_practice_changed", "The linked Service run could not be opened.")
        if run.status == "active":
            state = "cleanup" if run.next_stage == "cleanup" else "resume"
        else:
            state = "complete" if run.status == "passed" else "abandoned"
        events = db.execute(select(LiveLabEvent.id.label("event_id"), LiveLabEvent.stage, LiveLabEvent.status)
                            .where(LiveLabEvent.run_id == run.id).order_by(LiveLabEvent.ordinal)).mappings().all()
    return dict(source=historical_reference(exam), observation=observation(fields),
                state=state, service_run_id=link.service_run_id if link else None, observations=events,
                resolving_result=historical_reference(resolution) if resolution else None,
                unfinished=practical_coach.unfinished_work(db, owner))


def accept(db, owner, run_id, event_id, choice):
    lock_owner(db, owner)
    current = view(db, owner, run_id, event_id)
    if current["service_run_id"]:
        return current
    work = current["unfinished"]
    active = next((item["id"] for item in work if item["kind"] == "service-lab"), None)
    other = {item["id"] for item in work if item["kind"] != "service-lab"}
    if active != choice.expected_service_run_id or other != set(choice.confirmed_switch_ids):
        raise live_lab.LiveLabError(409, "service_practice_changed",
                                    "Review your unfinished work and confirm which activity to open.")
    latest = live_lab.runs(db, owner, "service").first()
    run = live_lab.start(db, owner, latest.id if latest else None, "service")
    db.add(ServicePracticeLink(source_event_id=event_id, service_run_id=run.id))
    db.flush()
    return view(db, owner, run_id, event_id)
