"""Observed live stages and timed requirement findings grouped by objective."""
from collections import defaultdict
from datetime import datetime
import re

from sqlalchemy import select

from . import practical_coach
from .evidence_item import item, link, route
from .live_lab import canonical_uid
from .timed_reference import bounded_int
from .models import LiveLabEvent, LiveLabRun, LivePractical, ServicePracticeLink, StoragePracticeLink


REQUIREMENTS = {"storage-03": "volume", "troubleshooting-05": "service", "networking-02": "policy"}
ROUTES = {"service": "live-lab", "storage-03": "storage-lab", "practical": "live-practical"}
NAMES = {"service": "Service repair lab", "storage-03": "Storage persistence lab", "practical": "Timed practical"}
TITLES = {"service": "Service access", "policy": "Worker isolation", "volume": "Persistent volume readback"}


def guided_detail(lab, event, key):
    f = event.fields
    if lab == "storage-03":
        if event.stage == "write":
            return "Marker written", "The writer stored and read the synthetic marker on the bound claim."
        if event.stage == "replace":
            return "Replacement readback verified", "A different Pod UID read the exact marker from the original claim and bound volume."
    elif lab == "service":
        if event.stage in ("baseline", "recovery"):
            if key == "policy":
                return "Worker denied", "The worker resolved the Service and its TCP connection was denied."
            return "Client reached the Service", f"The Service had {f['ready_endpoints']} ready API targets, and the intended client received the report."
        if key == "service" and event.stage == "fault":
            return "Fault observed", "After the supplied selector fault, the Service had no ready endpoints and the client could not connect."
        if key == "service" and event.stage == "repair":
            return "Selector change verified", "The guided verifier observed the repaired Service selector."
    return None


def requirement_observation(key, fields):
    """Only portable observations for this requirement. Unknown measurements stay unknown."""
    fields = fields if isinstance(fields, dict) else {}

    def flag(name):
        value = fields.get(name)
        return value if type(value) is bool else None

    if key == "volume":
        return dict(marker_recovered=flag("marker_recovered"), marker_present=flag("marker_present"),
                    replacement_mount="emptyDir" if fields.get("replacement_mount") == "emptyDir" else None)
    if key == "service":
        return dict(ready_endpoints=bounded_int(fields.get("ready_endpoints"), 0, 100),
                    api_targets_only=flag("api_targets_only"), client_access=flag("client_access"))
    return dict(api_listeners_verified=bounded_int(fields.get("api_listeners_verified"), 0, 2),
                worker_denied_count=bounded_int(fields.get("worker_denied_count"), 0, 2),
                worker_denied=flag("worker_denied"))


def _checked_time(event, result):
    if event:
        return event.created_at
    saved = result.get("checked_at")
    if isinstance(saved, str):
        try:
            date = datetime.fromisoformat(saved)
            if date.tzinfo is not None:
                return date.timestamp()
        except (ValueError, OverflowError):
            pass
    return None


def _timed_detail(key, passed, variant, event, result, attempt):
    fields = requirement_observation(key, event.fields if event else None)
    recorded = fields["marker_recovered"] is not None if key == "volume" else None not in fields.values()
    if recorded and passed:
        observation = practical_coach.PASS_OBSERVATIONS[key] + "."
    elif recorded:
        observation = practical_coach.miss_reason(key, variant, fields).partition(" because ")[2]
    else:
        outcome = "met" if passed else "missed"
        observation = f"The saved grade marks this requirement as {outcome}. Detailed observations are unavailable."
    detail = observation[:1].upper() + observation[1:]
    labels = {"first_unassisted": "First unassisted pass", "assisted_pass": "Assisted pass",
              "retry_pass": "Retry pass", "repeat_pass": "Repeat pass", "miss": "Miss"}
    saved_outcome = result.get("outcome")
    label = labels.get(saved_outcome, "Outcome unrecorded") if isinstance(saved_outcome, str) else "Outcome unrecorded"
    score = bounded_int(result.get("score"), 0, 3)
    total = bounded_int(result.get("total"), 1, 3)
    if score is not None and total is not None and score <= total:
        detail += f" Overall attempt {attempt}: {score}/{total} ({label})."
    else:
        detail += f" Overall score unrecorded ({label})."
    return detail


def requirement_status(result, key):
    """Only one recorded, strictly boolean finding establishes a requirement grade."""
    checks = result.get("requirements") if isinstance(result, dict) else None
    if isinstance(checks, list):
        flags = [r.get("passed") for r in checks if isinstance(r, dict) and r.get("id") == key]
        if len(flags) == 1 and type(flags[0]) is bool:
            return flags[0]
    return None


def checked_timed_query(owner, *columns):
    """Account-enrollment scoped graded events, in the original run order."""
    return (select(*columns).select_from(LiveLabRun)
            .join(LivePractical, LivePractical.run_id == LiveLabRun.id)
            .join(LiveLabEvent, LiveLabEvent.run_id == LiveLabRun.id)
            .where(LiveLabRun.enrollment_id == owner, LiveLabRun.lab_type == "practical",
                   LivePractical.expired_at.is_(None), LiveLabEvent.stage == "submit", LiveLabEvent.status == "checked")
            .order_by(LiveLabRun.number, LiveLabEvent.ordinal))


def original_resolutions(ordered_findings):
    """The first later checked pass resolves every outstanding miss for this requirement."""
    pending = []
    resolutions = {}
    for submission, passed in ordered_findings:
        if passed is False:
            pending.append(submission)
        elif passed is True:
            resolutions.update((miss, submission) for miss in pending)
            pending.clear()
    return resolutions


def checked_miss(db, owner, run_id, event_id, requirement):
    if not canonical_uid(run_id) or not canonical_uid(event_id):
        return None
    row = db.execute(checked_timed_query(owner, LivePractical, LiveLabRun.number, LiveLabEvent.fields)
                     .where(LiveLabRun.id == run_id, LiveLabEvent.id == event_id)).one_or_none()
    if row is None:
        return None
    result = row[0].result
    return row if requirement_status(result, requirement) is False and result.get("event_id") == event_id else None


def first_resolving_submission(db, owner, source_number, requirement):
    """The first later checked pass, the same pairing used by the portable evidence projection."""
    rows = db.execute(checked_timed_query(owner, LivePractical, LiveLabEvent.id).where(LiveLabRun.number > source_number))
    for exam, event_id in rows:
        if requirement_status(exam.result, requirement) is True and exam.result.get("event_id") == event_id:
            return exam
    return None


def live_items(db, owner, objective, now):
    key = REQUIREMENTS[objective]
    kinds = ["practical", "storage-03" if key == "volume" else "service"]
    records = db.execute(select(LiveLabRun, LivePractical).outerjoin(LivePractical, LivePractical.run_id == LiveLabRun.id)
                         .where(LiveLabRun.owner_id == owner, LiveLabRun.lab_type.in_(kinds))
                         .order_by(LiveLabRun.number)).all()
    if not records:
        return [], None
    events = defaultdict(list)
    for ev in db.scalars(select(LiveLabEvent).join(LiveLabRun, LiveLabRun.id == LiveLabEvent.run_id)
                         .where(LiveLabRun.owner_id == owner, LiveLabRun.lab_type.in_(kinds))
                         .order_by(LiveLabRun.number, LiveLabEvent.ordinal)):
        events[ev.run_id].append(ev)
    guided_links = {}
    sources = defaultdict(list)
    if key in ("volume", "service"):
        if key == "volume":
            relation, guided, name = StoragePracticeLink, StoragePracticeLink.storage_run_id, "storage"
        else:
            relation, guided, name = ServicePracticeLink, ServicePracticeLink.service_run_id, "Service"
        for source_id, guided_id, timed_id in db.execute(select(relation.source_event_id, guided, LiveLabEvent.run_id)
                .join(LiveLabEvent, LiveLabEvent.id == relation.source_event_id)
                .join(LiveLabRun, LiveLabRun.id == LiveLabEvent.run_id)
                .where(LiveLabRun.owner_id == owner, guided.in_(select(LiveLabRun.id).where(
                    LiveLabRun.owner_id == owner, LiveLabRun.lab_type == kinds[1])))):
            guided_links[source_id] = guided_id
            sources[guided_id].append(link(f"Source timed {name} miss", route("live-practical", timed_id, source_id)))
    checked = {}
    rows = []
    resumes = []
    for run, exam in records:
        path = ROUTES[run.lab_type]
        run_events = events[run.id]
        versions = [f"Fixture v{run.fixture_revision}"]
        preflight = next((e for e in run_events if e.stage == "preflight" and e.status == "verified"), None)
        version = preflight.fields.get("server_version") if preflight and isinstance(preflight.fields, dict) else None
        if isinstance(version, str) and len(version) <= 80 and re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+[A-Za-z0-9.+-]*", version):
            versions.append("Kubernetes " + version)
        if run.status == "active":
            expired = exam and not exam.result and exam.deadline is not None and exam.deadline <= now
            cleanup = run.next_stage == "cleanup" or expired
            resume = dict(label=("Open cleanup for " if cleanup else "Resume ") + NAMES[run.lab_type],
                          href=route(path, run.id), reason=(f"Run {run.number} has cleanup remaining."
                          if cleanup else f"Run {run.number} already exists and can be reopened at its saved step."))
            resumes.append((bool(cleanup), run.number, resume))
        for ev in run_events:
            href = route(path, run.id, ev.id)
            if ev.stage == "cleanup":
                verified = ev.status == "verified"
                outcome = "Cleanup verified" if verified else "Cleanup unfinished"
                detail = (f"{ev.fields['owned_objects_remaining']} run-owned objects remained in the retained namespace."
                          if verified else "The verifier did not establish cleanup for this run.")
                if verified and "pv_disposition" in ev.fields:
                    detail += f" The volume was {ev.fields['pv_disposition']} and its backing was {ev.fields['backing_disposition']}."
                rows.append(item("live:" + ev.id, "cleanup", NAMES[run.lab_type] + " cleanup", outcome, detail,
                                 at=ev.created_at, href=href, versions=versions, related=sources[run.id]))
            elif not exam and ev.status == "blocked":
                rows.append(item("live:" + ev.id, "guided_live", f"{NAMES[run.lab_type]} · {ev.stage}",
                                 "Verification blocked", "The verifier could not establish this stage’s prerequisites or observations.",
                                 at=ev.created_at, href=href, versions=versions, assistance="Guided workflow",
                                 related=sources[run.id], finding="ungraded"))
            elif not exam and ev.status == "verified":
                observation = guided_detail(run.lab_type, ev, key)
                if observation:
                    outcome, detail = observation
                    rows.append(item("live:" + ev.id, "guided_live", f"{NAMES[run.lab_type]} · {ev.stage}", outcome, detail,
                                     at=ev.created_at, href=href, assistance="Guided workflow", versions=versions,
                                     related=sources[run.id]))
        if not exam:
            continue
        exposure = {1: "First attempt", 2: "Retry variant"}.get(exam.attempt_number, "Repeat variant")
        assistance = "Hint requested" if exam.hint_at is not None else "No hint requested"
        variant = {"harbor": "Harbor", "orchard": "Orchard"}.get(exam.variant, "Timed practical")
        title = f"{variant} · {TITLES[key]}"
        if not exam.result:
            elapsed = exam.deadline is not None and run.next_stage == "submit" and exam.deadline <= now
            if exam.expired_at is not None or elapsed:
                expired = next((e for e in run_events if e.status == "expired"), None)
                href = route(path, run.id, expired.id) if expired else route(path, run.id)
                rows.append(item("expired:" + run.id, "timed_live", title, "Expired · ungraded",
                                 "The server deadline elapsed without a graded submission.", at=exam.deadline,
                                 href=href, exposure=exposure, assistance=assistance, versions=versions, finding="ungraded"))
            continue
        result = exam.result
        event_id = result.get("event_id") if isinstance(result, dict) else None
        if not canonical_uid(event_id):
            continue
        ev = next((e for e in run_events if e.id == event_id and e.status == "checked" and e.stage == "submit"), None)
        passed = requirement_status(result, key)
        if passed is None:
            continue
        detail = _timed_detail(key, passed, variant, ev, result, exam.attempt_number)
        outcome = "Requirement met" if passed else "Requirement missed"
        href = route(path, run.id, event_id) if ev else None
        related = []
        if event_id in guided_links:
            guided_id = guided_links[event_id]
            name, path, stage = ("storage", "storage-lab", "replace") if key == "volume" else ("Service", "live-lab", "recovery")
            related.append(link(f"Linked guided {name} run", route(path, guided_id)))
            for guided in events[guided_id]:
                if guided.status == "verified" and guided.stage in (stage, "cleanup"):
                    label = {"replace": "Guided readback", "recovery": "Guided Service recovery", "cleanup": "Guided cleanup"}[guided.stage]
                    related.append(link(label, route(path, guided_id, guided.id)))
        entry = item("timed:" + event_id + ":" + key, "timed_live", title, outcome, detail,
                     at=_checked_time(ev, result), href=href, exposure=exposure, assistance=assistance,
                     versions=versions, related=related, finding="met" if passed else "miss")
        if href or not passed:
            checked[event_id] = (entry, passed)
        rows.append(entry)
    for miss, resolution in original_resolutions((key, val[1]) for key, val in checked.items()).items():
        checked[miss][0]["resolved_by"] = link("Resolving timed submission", checked[resolution][0]["href"])
    return rows, min(resumes)[2] if resumes else None
