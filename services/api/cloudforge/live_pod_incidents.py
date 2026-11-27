"""Revision 1 of the workloads-04 lab. Compare each observation with the run's frozen identities."""
from . import live_rollout as rollout

TYPE = "workloads-04"
STAGES = ("preflight", "deploy", "baseline", "expect_ready", "unready", "rejoin",
          "expect_live", "restart", "expect_pod", "replace", "cleanup")
PREDICTIONS = {"expect_ready": "unready", "expect_live": "restart", "expect_pod": "replace"}
SNAPSHOT = {"deployment_uid", "replicaset_uid", "pod_name", "pod_uid", "restart_count", "pod_ready",
            "peer_name", "peer_uid", "peer_restart_count", "peer_ready", "ready_targets", "client_response"}
STAGE_FIELDS = {
    **{stage: rollout.STAGE_FIELDS[stage] for stage in ("preflight", "deploy", "cleanup")},
    **{stage: SNAPSHOT for stage in ("baseline", "unready", "rejoin", "restart", "replace")},
}


def satisfied(stage, observed, row, verified):
    if stage == "deploy":
        return rollout.satisfied(stage, observed, row, verified)

    # The terminal separately verifies Pod ownerReferences and EndpointSlice targetRef UIDs.
    # Reject contradictory identities or endpoint observations at the ledger boundary.
    children = {observed[field] for field in ("replicaset_uid", "pod_uid", "peer_uid")}
    roots = set(row.resource_uids.values())
    endpoints = {observed["peer_name"]} if stage == "unready" else {observed["pod_name"], observed["peer_name"]}
    if (observed["deployment_uid"] != row.resource_uids.get(rollout.DEPLOYMENT) or len(children) != 3 or children & roots
            or observed["pod_name"] == observed["peer_name"] or not observed["peer_ready"]
            or observed["pod_ready"] != (stage != "unready")
            or set(observed["ready_targets"]) != endpoints or observed["client_response"] != "summary"):
        return False
    if stage == "baseline":
        return True

    original = verified["baseline"]
    stable = ("deployment_uid", "replicaset_uid", "peer_uid", "peer_name", "peer_restart_count")
    if any(observed[key] != original[key] for key in stable):
        return False
    if stage == "replace":
        return observed["pod_uid"] != original["pod_uid"] and observed["restart_count"] == 0
    return (observed["pod_uid"] == original["pod_uid"] and observed["pod_name"] == original["pod_name"]
            and observed["restart_count"] == original["restart_count"] + (1 if stage == "restart" else 0))
