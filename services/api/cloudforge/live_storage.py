"""Evidence rules for the run-specific local PVC replacement lab."""

TYPE = "storage-03"
STAGES = ("preflight", "write", "replace", "cleanup")
CLAIM = "PersistentVolumeClaim/marker-claim"
WRITER = "Pod/marker-writer"
READER = "Pod/marker-reader"
CREATES = {"write": frozenset((CLAIM, WRITER)), "replace": frozenset((READER,))}
RESOURCE_KEYS = frozenset((CLAIM, WRITER, READER))
BINDING = frozenset(("claim_uid", "pv_name", "pv_uid", "backing_id"))
BACKING_FIELDS = BINDING | {"reclaim_policy", "node", "node_uid"}
WRITTEN = BINDING | {"claim_name", "claim_phase", "backing_present", "writer_uid", "marker"}
CLEANUP = frozenset(("namespace_uid", "namespace_retained", "owned_objects_remaining", "claim_removed",
                     "pv_disposition", "backing_disposition"))
STAGE_FIELDS = {
    "preflight": {"context", "api_endpoint", "cluster_uid", "namespace_uid", "server_version", "nodes_ready",
                  "image_preloaded", "namespace_empty", "storage_class", "storage_class_uid", "provisioner",
                  "volume_binding_mode", "reclaim_policy"},
    "write": WRITTEN,
    "replace": WRITTEN | {"reader_uid", "writer_removed"},
    "cleanup": CLEANUP | BINDING | {"reclaim_policy"},
}
BLOCKED_FIELDS = {"storage_class_count", "storage_issue"}


def matches_binding(fields, backing):
    return bool(backing and all(fields.get(key) == backing[key] for key in BINDING))


def satisfied(stage, fields, row, backing):
    if stage == "preflight":
        return (fields["nodes_ready"] > 0 and fields["image_preloaded"] and fields["namespace_empty"]
                and fields["provisioner"] == "rancher.io/local-path")
    if stage in ("write", "replace"):
        writer = row.resource_uids.get(WRITER)
        valid = (matches_binding(fields, backing) and fields["claim_uid"] == row.resource_uids.get(CLAIM)
                 and fields["claim_phase"] == "Bound" and fields["writer_uid"] == writer
                 and fields["backing_present"] and fields["marker"] == "cloudforge-" + row.id)
        if stage == "write":
            return valid
        return (valid and fields["writer_removed"] and fields["reader_uid"] == row.resource_uids.get(READER)
                and writer != fields["reader_uid"])
    if not (fields["claim_removed"] and fields["namespace_uid"] == row.namespace_uid
            and fields["namespace_retained"] and fields["owned_objects_remaining"] == 0):
        return False
    if not backing:
        return (set(fields) == CLEANUP and fields["pv_disposition"] == "never_bound"
                and fields["backing_disposition"] == "never_bound")
    expected = ("deleted", "removed") if backing["reclaim_policy"] == "Delete" else ("released", "retained")
    return (matches_binding(fields, backing) and fields["reclaim_policy"] == backing["reclaim_policy"]
            and (fields["pv_disposition"], fields["backing_disposition"]) == expected)
