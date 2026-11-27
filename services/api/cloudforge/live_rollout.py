"""Revision 1 of the guided Deployment rollback lab, checked against this run's saved observations."""
TYPE = "workloads-01"
DEPLOYMENT = "Deployment/report-api"
RESOURCE_KEYS = frozenset((DEPLOYMENT, "Service/report-api", "Pod/client"))
CHOICES = {"rollback_previous", "wait_longer", "restart_pods"}
STEADY = {"deployment_uid", "revision", "replicaset_uid", "template_digest", "ready_replicas", "client_response"}
STAGE_FIELDS = {
    "preflight": {"context", "api_endpoint", "cluster_uid", "namespace_uid", "server_version", "nodes_ready",
                  "image_preloaded", "policy_enforcing", "dns_ready", "namespace_empty", "evidence_origin"},
    "deploy": {"namespace_uid", "resource_count"},
    "baseline": STEADY,
    "fault": {"deployment_uid", "revision", "replicaset_uid", "template_digest", "original_replicaset_uid",
              "original_revision", "available_old_replicas", "new_ready_replicas", "unready_new_pods",
              "old_ready_pods", "new_unready_pods", "available_condition", "progressing_condition",
              "progressing_reason", "client_response"},
    "repair": {"deployment_uid", "restored_from_revision", "template_digest"},
    "recovery": STEADY,
    "cleanup": {"namespace_uid", "owned_objects_remaining", "namespace_retained"},
}


def satisfied(stage, observed, row, verified):
    if stage == "deploy":
        return (observed["namespace_uid"] == row.namespace_uid and row.resource_uids.keys() == RESOURCE_KEYS
                and observed["resource_count"] == len(RESOURCE_KEYS))

    if observed["deployment_uid"] != row.resource_uids.get(DEPLOYMENT):
        return False
    if stage == "baseline":
        return (observed["replicaset_uid"] != observed["deployment_uid"]
                and observed["ready_replicas"] == 2 and observed["client_response"] == "summary")

    original = verified.get("baseline")
    if not original:
        return False
    if stage == "fault":
        return (observed["revision"] > original["revision"] == observed["original_revision"]
                and original["replicaset_uid"] == observed["original_replicaset_uid"]
                and observed["replicaset_uid"] not in (original["replicaset_uid"], observed["deployment_uid"])
                and observed["template_digest"] != original["template_digest"]
                and observed["available_old_replicas"] == len(observed["old_ready_pods"]) == 2
                and observed["new_ready_replicas"] == 0
                and observed["unready_new_pods"] == len(observed["new_unready_pods"]) == 1
                and set(observed["old_ready_pods"]).isdisjoint(observed["new_unready_pods"])
                and observed["available_condition"] == "True" and observed["progressing_condition"] == "False"
                and observed["progressing_reason"] == "ProgressDeadlineExceeded"
                and observed["client_response"] == "summary")

    if observed["template_digest"] != original["template_digest"] or "fault" not in verified:
        return False
    if stage == "repair":
        return observed["restored_from_revision"] == original["revision"]
    return (stage == "recovery" and observed["revision"] > verified["fault"]["revision"]
            and observed["replicaset_uid"] == original["replicaset_uid"]
            and observed["ready_replicas"] == 2 and observed["client_response"] == "summary")
