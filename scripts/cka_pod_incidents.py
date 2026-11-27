"""Revision 1 of the bounded readiness, container restart and Pod replacement lab."""
import json
import re
from hashlib import sha256
from pathlib import Path

import yaml

from cka_lab_common import Blocked, contains, observe, ready, require, uid
from cka_rollout_lab import CLIENT, DEPLOYMENT, SERVICE, RolloutExercise, observed, saved

TYPE = "workloads-04"
FIXTURE = Path(__file__).resolve().parents[1] / "labs/cka-local/pod-incidents/v1/resources.yaml"
DIGEST = "5f0f8e026f0410183918415f7f9c442331432c63bf18448e7ce4f40d4108084e"
FINALIZER = "cloudforge.ai/pod-incident"
DELETED_UID = "cloudforge.ai/deleted-pod-uid"
# The shell receives the pinned UID and startup count as positional arguments.
# All executable text and paths come from the installed fixture.
ENTER = 'set -eu; test "$POD_UID" = "$1"; cd /probe-state; '
SAME_START = 'test "$(cat starts)" = "$2"; '
MARK = {
    "unready": SAME_START + "test ! -d rejoined; mkdir -p unready",
    "rejoin": SAME_START + "if test -d unready; then mv unready rejoined; else test -d rejoined; fi",
    "restart": ("if test ! -d armed; then " + SAME_START + "test -d rejoined; mkdir armed; fi"),
}
VERIFY_MARK = {
    "unready": "test -d unready",
    "rejoin": "test -d rejoined && test ! -d unready",
    "restart": "test -d armed && test -d liveness-failed && test -d restarted",
}


def fixture():
    data = FIXTURE.read_bytes()
    require(sha256(data).hexdigest() == DIGEST, "prerequisites", "The Pod incident fixture differs from revision 1.")
    return {d["kind"] + "/" + d["metadata"]["name"]: d for d in yaml.safe_load_all(data)}


def api_restarts(pod):
    status = [c for c in pod["status"].get("containerStatuses", []) if c["name"] == "api"]
    require(len(status) == 1 and type(status[0].get("restartCount")) is int and status[0]["restartCount"] >= 0)
    return status[0]["restartCount"]


class IncidentExercise(RolloutExercise):
    lab_type = TYPE
    grant_env = "LAB_APPROVED_PROBE_RUN"
    load_fixture = staticmethod(fixture)

    def original_pod(self, baseline, *, missing_ok=False, replaced_ok=False):
        name = baseline["pod_name"]
        require(re.fullmatch(r"report-api-[a-z0-9-]{1,52}", name), "ownership")
        pod = self.get("pod", name, ns=self.namespace)
        if pod is None and missing_ok:
            return None
        require(pod and self.controlled(pod, "ReplicaSet", {baseline["replicaset_uid"]}) and
                pod["metadata"]["labels"].get("cloudforge.ai/run") == self.run_id, "ownership",
                "The selected Pod or its controller differs from the saved baseline.")
        if replaced_ok and uid(pod) != baseline["pod_uid"]:
            return None  # The controller can reuse a name; the UID identifies the deletion target.
        require(uid(pod) == baseline["pod_uid"], "ownership")
        return pod

    def pod_command(self, baseline, command, *, write):
        if write:
            self.before_write()
        self.original_pod(baseline)
        self.check_grant()
        res = self.cli("exec", baseline["pod_name"], "-c", "api", "--", "sh", "-c", ENTER + command, "incident",
                       baseline["pod_uid"], str(baseline["restart_count"] + 1), ns=self.namespace, check=False)
        require(res.returncode == 0, message="The selected container could not confirm its expected incident state. Retry this run.")

    def workload(self, op, baseline=None):
        dep, sets, rs, pods = self.deployment_state(op)
        template = self.desired(DEPLOYMENT, op.create_tokens[DEPLOYMENT])["spec"]["template"]
        require(len(sets) == 1 and contains(dep["spec"]["template"], template), "ownership",
                "The Deployment template or its ReplicaSets differ from the pinned fixture.")
        if baseline:
            require(uid(dep) == baseline["deployment_uid"] and uid(rs) == baseline["replicaset_uid"], "ownership")
        return dep, rs, pods

    def check_peer(self, pods, baseline):
        peer = next((p for p in pods if uid(p) == baseline["peer_uid"]), None)
        require(peer and peer["metadata"]["name"] == baseline["peer_name"], "ownership",
                "The second Pod differs from the original peer.")
        require(ready(peer) and api_restarts(peer) == baseline["peer_restart_count"], message=
                "The other replica must remain ready with its original restart count.")

    def capture(self, op, stage, baseline):
        dep, rs, pods = self.workload(op, baseline)
        require(len(pods) == 2, message="Waiting for two nonterminating Pods under the run-owned ReplicaSet.")
        pods.sort(key=lambda p: p["metadata"]["name"])
        if baseline and uid(pods[0]) == baseline["peer_uid"]:
            pods.reverse()
        target, peer = pods
        facts = dict(deployment_uid=uid(dep), replicaset_uid=uid(rs), pod_name=target["metadata"]["name"],
                     pod_uid=uid(target), restart_count=api_restarts(target), pod_ready=ready(target),
                     peer_name=peer["metadata"]["name"], peer_uid=uid(peer),
                     peer_restart_count=api_restarts(peer), peer_ready=ready(peer))
        if baseline:
            require(uid(peer) == baseline["peer_uid"] and facts["peer_name"] == baseline["peer_name"], "ownership")
            observed(facts["peer_restart_count"] == baseline["peer_restart_count"], facts, "The other container also restarted.")
            if stage == "replace":
                observed(uid(target) != baseline["pod_uid"] and facts["restart_count"] == 0 and
                         self.original_pod(baseline, missing_ok=True, replaced_ok=True) is None,
                         facts, "Waiting for the original UID to disappear and its replacement to be ready.")
            else:
                require(uid(target) == baseline["pod_uid"] and facts["pod_name"] == baseline["pod_name"], "ownership")
                expected = baseline["restart_count"] + int(stage == "restart")
                observed(facts["restart_count"] == expected, facts, "The selected container's restart count has not matched the incident.")
        expected_ready = stage != "unready"
        svc = self.owned(op, SERVICE)
        require(uid(self.service(self.namespace, "report-api")) == uid(svc), "ownership")
        endpoints = self.endpoints(self.namespace, svc)
        facts["ready_targets"] = sorted(endpoints)
        expected_endpoints = {facts["peer_name"]: uid(peer)}
        if expected_ready:
            expected_endpoints[facts["pod_name"]] = uid(target)
        observed(ready(target) == expected_ready and ready(peer) and endpoints == expected_endpoints, facts,
                 "Pod readiness and ready EndpointSlice target UIDs have not reached the expected state.")
        if stage in VERIFY_MARK:
            self.pod_command(baseline, VERIFY_MARK[stage], write=False)
        self.owned(op, CLIENT)
        try:
            self.request(self.namespace, "client", svc["spec"]["clusterIP"], True, record_failed_fetch=True)
        except Blocked as exc:
            raise Blocked(exc.code, {**facts, **exc.fields}, exc.message) from exc
        return {**facts, "client_response": "summary"}

    def patch_metadata(self, obj, kind, edits):
        # Every metadata mutation is compare-and-swap, including releasing our finalizer.
        self.before_write()
        meta = obj["metadata"]
        patch = [{"op": "test", "path": "/metadata/uid", "value": uid(obj)},
                 {"op": "test", "path": "/metadata/resourceVersion", "value": meta["resourceVersion"]}, *edits]
        self.cli("patch", kind, meta["name"], "--type=json", "-p", json.dumps(patch), ns=self.namespace)

    def release_finalizer(self, pod):
        finalizers = pod["metadata"].get("finalizers", [])
        if FINALIZER in finalizers:
            index = finalizers.index(FINALIZER)
            self.patch_metadata(pod, "pod", [{"op": "test", "path": f"/metadata/finalizers/{index}", "value": FINALIZER},
                                             {"op": "remove", "path": f"/metadata/finalizers/{index}"}])

    def replace(self, op, baseline):
        dep, _, pods = self.workload(op, baseline)
        self.check_peer(pods, baseline)
        marker = dep["metadata"]["annotations"].get(DELETED_UID)
        require(marker in (None, baseline["pod_uid"]), "ownership")
        pod = self.original_pod(baseline, missing_ok=True, replaced_ok=marker is not None)
        if marker is None:
            require(pod is not None, "ownership", "The original Pod disappeared before a deletion receipt was recorded.")
            meta = pod["metadata"]
            require(api_restarts(pod) == saved(op.run, "restart")["restart_count"], "observation",
                    "The selected container restarted again before replacement.")
            if FINALIZER not in meta.get("finalizers", []):
                require(not meta.get("deletionTimestamp") and not meta.get("finalizers"), "ownership",
                        "The selected Pod is already terminating or carries an unfamiliar finalizer.")
                self.patch_metadata(pod, "pod", [{"op": "add", "path": "/metadata/finalizers", "value": [FINALIZER]}])
                pod = self.original_pod(baseline)
            require(pod["metadata"].get("finalizers") == [FINALIZER], "ownership",
                    "Only the verifier’s finalizer may hold the selected Pod during deletion.")
            # An acknowledged DELETE while our finalizer holds this exact UID is the live receipt.
            # Replay of a lost acknowledgement addresses only the same terminating object.
            self.before_write()
            url = f"/api/v1/namespaces/{self.namespace}/pods/{baseline['pod_name']}"
            options = {"apiVersion": "v1", "kind": "DeleteOptions", "preconditions":
                       {"uid": uid(pod), "resourceVersion": pod["metadata"]["resourceVersion"]}}
            self.cli("delete", "--raw", url, "-f", "-", data=json.dumps(options))
            pod = self.original_pod(baseline)
            require(pod["metadata"].get("deletionTimestamp") and FINALIZER in pod["metadata"].get("finalizers", []))
            dep = self.owned(op, DEPLOYMENT)
            require(uid(dep) == baseline["deployment_uid"] and DELETED_UID not in dep["metadata"]["annotations"], "ownership")
            self.patch_metadata(dep, "deployment", [{"op": "add", "path": "/metadata/annotations/cloudforge.ai~1deleted-pod-uid",
                                                      "value": uid(pod)}])
        pod = self.original_pod(baseline, missing_ok=True, replaced_ok=True)
        if pod:
            require(pod["metadata"].get("deletionTimestamp"), "ownership")
            self.release_finalizer(pod)

    def cleanup(self, op):
        baseline = next((e["fields"] for e in op.run["events"] if e["stage"] == "baseline" and e["status"] == "verified"), None)
        if baseline:
            pod = self.original_pod(baseline, missing_ok=True, replaced_ok=True)
            if pod and FINALIZER in pod["metadata"].get("finalizers", []):
                self.before_write()
                op.begin_cleanup()  # Preserve early cleanup intent across a finalizer-release interruption.
                self.release_finalizer(pod)
        return super().cleanup(op)

    def run_prepared_stage(self, op, stage):
        if stage in ("deploy", "cleanup"):
            return super().run_prepared_stage(op, stage)
        proof = saved(op.run, "preflight")
        require(proof["evidence_origin"] == "live_cluster" and
                (proof["context"], proof["api_endpoint"], proof["cluster_uid"], proof["namespace_uid"]) ==
                (self.context, self.server, self.cluster_uid, self.namespace_uid), "identity")
        self.audit(op)
        baseline = None if stage == "baseline" else saved(op.run, "baseline")
        if stage in MARK:
            _, _, pods = self.workload(op, baseline)
            self.check_peer(pods, baseline)
            self.pod_command(baseline, MARK[stage], write=True)
        elif stage == "replace":
            self.replace(op, baseline)
        else:
            require(stage == "baseline", "prerequisites")
        return observe(lambda: self.capture(op, stage, baseline), seconds=120)
