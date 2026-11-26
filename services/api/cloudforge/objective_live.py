"""Observed live stages and timed requirement findings grouped by objective."""
from collections import defaultdict

from sqlalchemy import select

from . import practical_coach
from .evidence_item import item, link, route
from .models import LiveLabEvent, LiveLabRun, LivePractical, StoragePracticeLink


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
    if key == "volume":
        for source_id, guided_id, timed_id in db.execute(select(StoragePracticeLink.source_event_id,
                StoragePracticeLink.storage_run_id, LiveLabEvent.run_id)
                .join(LiveLabEvent, LiveLabEvent.id == StoragePracticeLink.source_event_id)
                .join(LiveLabRun, LiveLabRun.id == LiveLabEvent.run_id)
                .where(LiveLabRun.owner_id == owner,
                       StoragePracticeLink.storage_run_id.in_(select(LiveLabRun.id).where(
                           LiveLabRun.owner_id == owner, LiveLabRun.lab_type == "storage-03")))):
            guided_links[source_id] = guided_id
            sources[guided_id].append(link("Source timed storage miss", route("live-practical", timed_id, source_id)))
    timed_misses = []
    rows = []
    resumes = []
    for run, exam in records:
        path = ROUTES[run.lab_type]
        run_events = events[run.id]
        versions = [f"Fixture v{run.fixture_revision}"]
        preflight = next((e for e in run_events if e.stage == "preflight" and e.status == "verified"), None)
        if preflight and preflight.fields.get("server_version"):
            versions.append("Kubernetes " + preflight.fields["server_version"])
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
        title = f"{exam.variant.title()} · {TITLES[key]}"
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
        event_id = result["event_id"]
        ev = next((e for e in run_events if e.id == event_id and e.status == "checked" and e.stage == "submit"), None)
        finding = next((f for f in result["requirements"] if f["id"] == key), None)
        if finding is None:
            continue
        passed = finding["passed"]
        if passed:
            observation = practical_coach.PASS_OBSERVATIONS[key] + "."
        elif ev:
            observation = practical_coach.miss_reason(key, exam.variant.title(), ev.fields).partition(" because ")[2]
        else:
            observation = "The required observation was missed."
        detail = observation[:1].upper() + observation[1:]
        outcome = "Requirement met" if passed else "Requirement missed"
        timed_label = {"first_unassisted": "First unassisted pass", "assisted_pass": "Assisted pass",
                       "retry_pass": "Retry pass", "repeat_pass": "Repeat pass", "miss": "Miss"}[result["outcome"]]
        detail += f" Overall attempt {exam.attempt_number}: {result['score']}/{result['total']} ({timed_label})."
        href = route(path, run.id, event_id) if ev else None
        related = []
        if event_id in guided_links:
            guided_id = guided_links[event_id]
            related.append(link("Linked guided storage run", route("storage-lab", guided_id)))
            for guided in events[guided_id]:
                if guided.status == "verified" and guided.stage in ("replace", "cleanup"):
                    label = "Guided readback" if guided.stage == "replace" else "Guided cleanup"
                    related.append(link(label, route("storage-lab", guided_id, guided.id)))
        entry = item("timed:" + event_id + ":" + key, "timed_live", title, outcome, detail,
                     at=result["checked_at"], href=href, exposure=exposure, assistance=assistance,
                     versions=versions, related=related, finding="met" if passed else "miss")
        if passed and href:
            for miss in timed_misses:
                miss["resolved_by"] = link("Resolving timed submission", href)
            timed_misses.clear()
        elif not passed:
            timed_misses.append(entry)
        rows.append(entry)
    return rows, min(resumes)[2] if resumes else None
