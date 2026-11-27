"""Timed live evidence rubric revision 1. Only normalized observations reach the grading boundary."""
from datetime import datetime, timezone
import time

from . import live_storage as storage
from .schemas import GradedPracticalResult

TYPE = "practical"
DURATION = 20 * 60
STAGES = ("preflight", "setup", "submit", "cleanup")
SERVICE_KEYS = frozenset(("ConfigMap/report", "Deployment/report-api", "Service/report-api", "Pod/client", "Pod/worker",
                          "NetworkPolicy/reporting-ingress"))
SETUP_KEYS = SERVICE_KEYS | {storage.CLAIM, storage.WRITER}
REPLACEMENTS = frozenset((storage.READER, "Pod/marker-scratch"))
SUBMIT = frozenset(("ready_endpoints", "api_targets_only", "client_access", "worker_denied", "marker_recovered",
                    "api_listeners_verified", "worker_denied_count"))
SCRATCH_FIELDS = frozenset(("replacement_uid", "replacement_mount", "marker_present", "writer_removed"))
FIELDS = {
    "preflight": storage.STAGE_FIELDS["preflight"] | {"policy_enforcing", "dns_ready"},
    "setup": storage.WRITTEN | {"namespace_uid", "api_ready", "client_ready", "worker_ready"},
    "submit": SUBMIT | storage.STAGE_FIELDS["replace"] | SCRATCH_FIELDS,
    "cleanup": storage.STAGE_FIELDS["cleanup"],
}
TICKETS = {
    "harbor": "The harbor reporting client needs access to its API following a change. Restore its route, keep the worker isolated, and preserve the report marker across a consumer replacement.",
    "orchard": "The orchard reporting client cannot reach its API after a workload change. Restore its route, keep the worker isolated, and preserve the report marker across a consumer replacement.",
}
CRITERIA = (
    "The Service routes the intended client to both ready API Pods.",
    "The worker cannot reach either ready API endpoint on TCP 8080.",
    "A different consumer Pod reads the exact run marker from the original bound volume.",
)
HINT = "Inspect the current endpoint targets, compare the source identities, and record the mounted claim before choosing a change."


def now():
    return time.time()


def timestamp(value):
    if value is None:
        return None
    return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z")


def state(run, exam):
    if exam.result:
        return "submitted"
    if exam.expired_at is not None:
        return "expired"
    if run.next_stage == "cleanup" or run.status != "active":
        return "abandoned"
    return "running" if exam.started_at is not None else "preparing"


def evidence_ref(exam):
    result = exam.result
    return dict(run_id=exam.run_id, event_id=result["event_id"], variant=exam.variant,
                attempt_number=exam.attempt_number, assisted=exam.hint_at is not None,
                outcome=result["outcome"], score=result["score"], total=result["total"])


def view(run, exam):
    current = state(run, exam)
    saved = exam.result
    if saved is not None:
        # Project absent historical metadata without changing the saved grade or deriving a new one.
        saved = {**dict.fromkeys(("checked_at", "score", "total", "outcome")), **saved}
    return dict(variant=exam.variant, attempt_number=exam.attempt_number, ticket=TICKETS[exam.variant],
                success_criteria=list(CRITERIA), duration_seconds=DURATION, started_at=timestamp(exam.started_at),
                deadline_at=timestamp(exam.deadline), server_now=timestamp(now()) if current == "running" else None,
                state=current, hint=HINT if exam.hint_at is not None else None, assisted=exam.hint_at is not None,
                result=saved)


def satisfied(stage, fields, row, backing):
    if stage == "preflight":
        return storage.satisfied(stage, fields, row, backing) and fields["policy_enforcing"] and fields["dns_ready"]
    if stage == "setup":
        return (row.resource_uids.keys() == SETUP_KEYS and fields["namespace_uid"] == row.namespace_uid
                and fields["api_ready"] == 2 and fields["client_ready"] and fields["worker_ready"]
                and storage.satisfied("write", fields, row, backing))
    if stage == "submit":
        # A missing proof is a graded miss. An affirmative proof needs all of its original recorded identities.
        if fields["api_listeners_verified"] != 2 or fields["worker_denied"] != (fields["worker_denied_count"] == 2):
            return False
        if fields["marker_recovered"]:
            return storage.satisfied("replace", fields, row, backing)
        if "replacement_uid" in fields:
            return (fields["replacement_uid"] == row.resource_uids.get("Pod/marker-scratch")
                    and fields["replacement_uid"] != row.resource_uids.get(storage.WRITER)
                    and fields["writer_removed"] and not fields["marker_present"])
        return True
    return storage.satisfied(stage, fields, row, backing)


def result(exam, fields, event_id, at):
    service = fields["api_targets_only"] and fields["ready_endpoints"] == 2 and fields["client_access"]
    policy = fields["worker_denied"]
    volume = fields["marker_recovered"]
    checks = [
        ("service", service, "cka-service-selectors",
         "The intended client reached the Service and both ready targets belonged to the API." if service else
         f"The Service had {fields['ready_endpoints']} ready targets and intended client access was "
         f"{'observed' if fields['client_access'] else 'unsuccessful'}. Compare its selector with both intended Pod labels."),
        ("policy", policy, "cka-network-policy",
         "Both API endpoints denied the worker’s TCP 8080 probe." if policy else
         "The worker reached an API endpoint on TCP 8080. Restrict the allowed source to the intended client."),
        ("volume", volume, "cka-storage",
         "The replacement consumer read the original marker from the same PVC, PV and backing." if volume else
         "The replacement mounted an emptyDir and the marker was absent. Trace its mount to the original claim."
         if fields.get("replacement_mount") == "emptyDir" else
         "A replacement read of the original marker on the same backing was not established. Trace the replacement’s mount to the original claim."),
    ]
    # These examples enter the learner projection only through a saved submission.
    if exam.variant == "harbor":
        service_example = "For example, component=cargo-api selects both harbor API Pods."
        source_example = "A source selector of identity=dispatch admits the harbor client and excludes the loader."
    else:
        service_example = "For example, workload=harvest-api selects both orchard API Pods."
        source_example = "A source selector of caller=packing-desk admits the orchard client and excludes the picker."
    examples = {"service": service_example, "policy": source_example,
                "volume": "For this repair, mount marker-claim in the replacement of marker-writer and read the marker again."}
    score = sum(passed for _, passed, _, _ in checks)
    if score < len(checks):
        outcome = "miss"
    elif exam.hint_at is not None:
        outcome = "assisted_pass"
    elif exam.attempt_number == 1:
        outcome = "first_unassisted"
    elif exam.attempt_number == 2:
        outcome = "retry_pass"
    else:
        outcome = "repeat_pass"
    return GradedPracticalResult(
        event_id=event_id, checked_at=timestamp(at), score=score, total=3, outcome=outcome,
        requirements=[dict(id=key, passed=passed, feedback=f"{message} {examples[key]}", review_lesson_id=lesson)
                      for key, passed, lesson, message in checks],
    ).model_dump()
