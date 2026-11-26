"""Read-only coaching from the owner's immutable timed practical submissions."""
from sqlalchemy import select

from . import coach, live_lab, live_practical
from .models import LiveLabEvent, LiveLabRun, LivePractical

# Present the Service target before interpreting ingress, then handle independent storage.
ACTIVITIES = {"service": "service-lab", "policy": "network-policy", "volume": "storage-lab"}
PASS_OBSERVATIONS = {
    "service": "the intended client reached the Service with both ready API targets",
    "policy": "both healthy API listeners denied the worker on TCP 8080",
    "volume": "the replacement Pod read the exact marker from the original claim and bound volume",
}


def evidence_ref(exam):
    result = exam.result
    return dict(run_id=exam.run_id, event_id=result["event_id"], variant=exam.variant,
                attempt_number=exam.attempt_number, assisted=exam.hint_at is not None,
                outcome=result["outcome"], score=result["score"], total=result["total"])


def miss_reason(requirement, variant, fields):
    if requirement == "service":
        count = fields["ready_endpoints"]
        targets = f"{count} ready target{'s' if count != 1 else ''}"
        if count and not fields["api_targets_only"]:
            targets += " in a target set that differed from the intended API pair"
        access = "succeeded" if fields["client_access"] else "failed"
        return f"Open the Service repair lab because the {variant} Service had {targets} and the intended client access check {access}."
    if requirement == "policy":
        allowed = fields["api_listeners_verified"] - fields["worker_denied_count"]
        return f"Open the NetworkPolicy exercise because the {variant} worker reached {allowed} of {fields['api_listeners_verified']} healthy API listeners on TCP 8080."
    if fields.get("replacement_mount") == "emptyDir":
        return f"Open the storage persistence lab because the {variant} replacement mounted an emptyDir and its marker was absent."
    return f"Open the storage persistence lab because the {variant} check did not establish marker readback from the original bound volume in a replacement Pod."


def unfinished_work(db, owner):
    # Reading coach sessions directly avoids adopting a legacy scope or refreshing a due date.
    sessions = coach.active_sessions(db, owner)
    sessions.sort(key=lambda session: (session.state.get("scope") != coach.DASHBOARD, session.id))
    work = [dict(kind="coach", id=session.id, scope=session.state.get("scope", coach.WORKLOADS)) for session in sessions]
    kinds = {"practical": "practical", "storage-03": "storage-lab", "service": "service-lab"}
    labs = db.execute(select(LiveLabRun.id, LiveLabRun.lab_type)
                      .where(LiveLabRun.owner_id == owner, LiveLabRun.status == "active")
                      .order_by(LiveLabRun.number))
    work.extend(dict(kind=kinds[kind], id=run_id, scope=None) for run_id, kind in labs)
    return work


def recommendation(db, owner, run_id):
    run = live_lab.owned(db, owner, run_id)
    if run.lab_type != live_practical.TYPE:
        raise live_lab.LiveLabError(404, "practical_not_found", "The timed practical was not found.")
    source = db.get(LivePractical, run_id)
    view = dict(state="ungraded", source=None, evidence=None, requirement=None, activity=None, resolutions=[],
                unfinished=unfinished_work(db, owner),
                reason="This attempt has no graded submission to use for coaching.")
    if not source.result:
        if source.expired_at is not None or (source.deadline is not None and run.next_stage == "submit"
                                            and live_practical.now() >= source.deadline):
            view["reason"] = "This attempt expired before a graded submission, so it contributes no evidence about any requirement."
        return view

    # A checked event and its result are recorded together. Blocked stages, hints, expiry and cleanup
    # cannot supersede a grade. The owner has at most one active timed run and run numbers are unique.
    graded = db.execute(select(LivePractical, LiveLabEvent)
                        .join(LiveLabRun, LivePractical.run_id == LiveLabRun.id)
                        .join(LiveLabEvent, LiveLabEvent.run_id == LiveLabRun.id)
                        .where(LiveLabRun.owner_id == owner, LiveLabRun.lab_type == live_practical.TYPE,
                               LiveLabRun.number >= run.number, LiveLabEvent.stage == "submit", LiveLabEvent.status == "checked")
                        .order_by(LiveLabRun.number)).all()
    source_misses = {r["id"] for r in source.result["requirements"] if not r["passed"]}
    # Keep the first pass of the current passing streak as the exact resolving result.
    resolved = {}
    for exam, _ in graded:
        for finding in exam.result["requirements"]:
            key = finding["id"]
            if key in source_misses:
                if finding["passed"]:
                    if key not in resolved:
                        resolved[key] = evidence_ref(exam)
                else:
                    resolved.pop(key, None)

    latest, event = graded[-1]
    latest_ref = evidence_ref(latest)
    view.update(source=evidence_ref(source), evidence=latest_ref,
                resolutions=[dict(requirement=key, evidence=resolved[key]) for key in ACTIVITIES if key in resolved])
    misses = {r["id"] for r in latest.result["requirements"] if not r["passed"]}
    for key, activity in ACTIVITIES.items():
        if key in misses:
            return dict(view, state="recommended", activity=activity, requirement=key,
                        reason=miss_reason(key, latest.variant.title(), event.fields))
    if view["resolutions"]:
        first = view["resolutions"][0]
        resolving = first["evidence"]
        return dict(view, state="resolved", evidence=resolving, requirement=first["requirement"],
                    reason=f"In {resolving['variant'].title()} attempt {resolving['attempt_number']}, {PASS_OBSERVATIONS[first['requirement']]}, resolving this earlier miss.")
    return dict(view, state="passed",
                reason=f"{latest.variant.title()} attempt {latest.attempt_number} met all three requirements, so there is no unresolved observation to practice.")
