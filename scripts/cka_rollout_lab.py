"""Bounded workloads-01 fixture and observations for one approved run namespace."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path

import yaml

from cka_lab_common import Blocked, contains, observe, ready, require, uid
from live_lab_profile import TARGET_ENV, read_operator_profile

TYPE = "workloads-01"
REVISION = 1
DEPLOYMENT = "Deployment/report-api"
SERVICE = "Service/report-api"
CLIENT = "Pod/client"
ROOTS = {DEPLOYMENT: ("/apis/apps/v1", "deployments"), SERVICE: ("/api/v1", "services"), CLIENT: ("/api/v1", "pods")}
REVISION_ANNOTATION = "deployment.kubernetes.io/revision"
FAILED_PATH = "/not-present-in-this-revision"
PATH_KEY = "/spec/template/spec/containers/0/readinessProbe/httpGet/path"
FIXTURE = Path(__file__).resolve().parents[1] / "labs/cka-local/rollout/v1/resources.yaml"
FIXTURE_SHA256 = "5165c1d3391a559b0481817596c6461c7f70de5e37f7df65e3e87722b92520bc"


def pinned_target(root, run, require_grant=True, *, lab_type=TYPE, grant_env="LAB_APPROVED_ROLLOUT_RUN"):
    require(run.get("lab_type") == lab_type and type(run.get("fixture_revision")) is int and run["fixture_revision"] == REVISION,
            "prerequisites", f"This terminal needs the saved {lab_type} fixture revision.")
    settings = read_operator_profile(root)
    require(settings and settings.get("LAB_CONTEXT") == "k3d-cloudforge-cka", "identity",
            "Select the private profile for the dedicated k3d-cloudforge-cka disposable cluster.")
    for field, name in TARGET_ENV.items():
        if field != "sqlite_database":
            require(os.getenv(name) == settings[name], "identity", f"The terminal {field} differs from the approved profile.")
    if require_grant:
        require(os.environ.get(grant_env) == run["id"], "prerequisites",
                "Run plan, review the target and cleanup scope, and grant approval for this exact run in the terminal.")
    return settings


def fixture():
    data = FIXTURE.read_bytes()
    require(sha256(data).hexdigest() == FIXTURE_SHA256, "prerequisites", "The rollout fixture differs from revision 1.")
    return {obj["kind"] + "/" + obj["metadata"]["name"]: obj for obj in yaml.safe_load_all(data)}


def digest(template):
    # The Deployment controller adds only this hash label to its ReplicaSet’s template.
    value = deepcopy(template)
    value["metadata"]["labels"].pop("pod-template-hash", None)
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def with_path(template, path):
    value = deepcopy(template)
    value["spec"]["containers"][0]["readinessProbe"]["httpGet"]["path"] = path
    return value


def revision(obj):
    value = obj["metadata"].get("annotations", {}).get(REVISION_ANNOTATION, "")
    require(value.isascii() and value.isdecimal() and 0 < int(value) <= 2**31 - 1)
    return int(value)


def observed(condition, facts, message):
    if not condition:
        raise Blocked("observation", dict(facts), message)


def saved(run, stage):
    return next(event["fields"] for event in run["events"] if event["stage"] == stage and event["status"] == "verified")


class RolloutExercise:
    resource_types = cleanup_roots = ROOTS
    lab_type = TYPE
    grant_env = "LAB_APPROVED_ROLLOUT_RUN"
    load_fixture = staticmethod(fixture)

    def __init__(self, op, root):
        self.grant_root = root
        self.saved_run = op.run
        self.check_grant()
        require(not any(e["fields"].get("evidence_origin") == "synthetic" for e in op.run["events"]),
                "identity", "A synthetic run cannot accept live observations.")
        super().__init__(op.run["id"], namespace=op.run["namespace"], preparation=op.preparation)
        require(self.managed, "identity")

    def check_grant(self):
        pinned_target(self.grant_root, self.saved_run, lab_type=self.lab_type, grant_env=self.grant_env)

    def cli(self, *args, **kwargs):
        if args[0] in ("create", "patch", "delete"):
            self.check_grant()
        return super().cli(*args, **kwargs)

    def read_fixture(self):
        # The witness remains the independent Service lab fixture, untouched by this run.
        self.witness_policy = super().read_fixture()["NetworkPolicy/reporting-ingress"]["spec"]
        return self.load_fixture()

    def network(self, ns):
        require(ns == self.witness, "identity")
        return super().network(ns, policy_spec=self.witness_policy)

    def preflight(self):
        return {**super().preflight(), "evidence_origin": "live_cluster"}

    def deploy(self, op):
        for key in self.resource_types:
            self.ensure_created(op, key)
        return {"namespace_uid": self.namespace_uid, "resource_count": len(self.resource_types)}

    def deployment_state(self, op):
        dep = self.owned(op, DEPLOYMENT)
        spec = dep["spec"]
        require(spec["replicas"] == 2 and spec["strategy"]["rollingUpdate"] == {"maxUnavailable": 0, "maxSurge": 1})
        require(dep["status"].get("observedGeneration") == dep["metadata"]["generation"])
        selector = "cloudforge.ai/run=" + self.run_id
        sets = self.get("replicasets.apps", ns=self.namespace, selector=selector)["items"]
        pods = self.get("pods", ns=self.namespace, selector="app=report-api," + selector)["items"]
        for rs in sets:
            require(self.controlled(rs, "Deployment", {uid(dep)}), "ownership")
        for pod in pods:
            require(self.controlled(pod, "ReplicaSet", {uid(rs) for rs in sets}), "ownership")
        active = [rs for rs in sets if revision(rs) == revision(dep) and digest(rs["spec"]["template"]) == digest(spec["template"])]
        require(len(active) == 1)
        return dep, sets, active[0], [pod for pod in pods if not pod["metadata"].get("deletionTimestamp")]

    def serving(self, op, dep, rs, pods, facts):
        selected = {p["metadata"]["name"]: uid(p) for p in pods if ready(p) and self.controlled(p, "ReplicaSet", {uid(rs)})}
        available = any(c["type"] == "Available" and c["status"] == "True" for c in dep["status"].get("conditions", []))
        observed(available and rs["spec"]["replicas"] == 2 and rs.get("status", {}).get("availableReplicas") == 2
                 and dep["status"].get("availableReplicas") == 2 and len(selected) == 2, facts,
                 "The Deployment and its original ReplicaSet must have two available replicas.")
        self.owned(op, SERVICE)
        svc = self.service(self.namespace, "report-api")
        observed(self.endpoints(self.namespace, svc) == selected, facts, "The ready Service endpoints differ from the two ready Pods.")
        self.owned(op, CLIENT)
        try:
            self.request(self.namespace, "client", svc["spec"]["clusterIP"], True, record_failed_fetch=True)
        except Blocked as exc:
            raise Blocked(exc.code, {**facts, **exc.fields}, exc.message) from exc
        return {**facts, "client_response": "summary"}

    def healthy(self, op, recovery):
        dep, sets, rs, pods = self.deployment_state(op)
        actual = dep["spec"]["template"]
        require(contains(actual, self.desired(DEPLOYMENT, op.create_tokens[DEPLOYMENT])["spec"]["template"]))
        fields = {"deployment_uid": uid(dep), "revision": revision(dep), "replicaset_uid": uid(rs), "template_digest": digest(actual)}
        fields["ready_replicas"] = sum(ready(p) and self.controlled(p, "ReplicaSet", {uid(rs)}) for p in pods)
        require(fields["ready_replicas"] <= 100)
        if recovery:
            original, fault = saved(op.run, "baseline"), saved(op.run, "fault")
            require(fields["revision"] > fault["revision"] and fields["replicaset_uid"] == original["replicaset_uid"]
                    and fields["template_digest"] == original["template_digest"] and uid(dep) == original["deployment_uid"])
            require(all(r["spec"]["replicas"] == 0 for r in sets if uid(r) != uid(rs)))
        observed(len(pods) == 2 and dep["status"].get("updatedReplicas") == 2, fields,
                 "The selected revision must own both updated Pods.")
        return self.serving(op, dep, rs, pods, fields)

    def stalled(self, op):
        base = saved(op.run, "baseline")
        dep, sets, rs, pods = self.deployment_state(op)
        actual = dep["spec"]["template"]
        require(digest(actual) != base["template_digest"] and digest(with_path(actual, "/")) == base["template_digest"])
        require(actual["spec"]["containers"][0]["readinessProbe"]["httpGet"]["path"] == FAILED_PATH)
        previous = [r for r in sets if uid(r) == base["replicaset_uid"] and digest(r["spec"]["template"]) == base["template_digest"]]
        require(len(previous) == 1 and revision(previous[0]) == base["revision"] and revision(rs) > base["revision"]
                and uid(rs) != base["replicaset_uid"] and uid(dep) == base["deployment_uid"])
        condition = next((c for c in dep["status"].get("conditions", []) if c["type"] == "Progressing"), {})
        new_pods = [p for p in pods if self.controlled(p, "ReplicaSet", {uid(rs)})]
        new_unready = sorted(p["metadata"]["name"] for p in new_pods if not ready(p))
        old_ready = sorted(p["metadata"]["name"] for p in pods if self.controlled(p, "ReplicaSet", {uid(previous[0])}) and ready(p))
        old_available = previous[0].get("status", {}).get("availableReplicas", 0)
        new_ready = rs.get("status", {}).get("readyReplicas", 0)
        require(max(len(old_ready), len(new_unready), old_available, new_ready) <= 100)
        reason = condition.get("reason")
        facts = {"deployment_uid": uid(dep), "revision": revision(dep), "replicaset_uid": uid(rs), "template_digest": digest(actual),
                 "original_replicaset_uid": uid(previous[0]), "original_revision": revision(previous[0]),
                 "available_old_replicas": old_available, "new_ready_replicas": new_ready, "unready_new_pods": len(new_unready),
                 "old_ready_pods": old_ready, "new_unready_pods": new_unready}
        available = next((c for c in dep["status"].get("conditions", []) if c["type"] == "Available"), {})
        for name, entry in (("available_condition", available), ("progressing_condition", condition)):
            if entry.get("status") in ("True", "False", "Unknown"):
                facts[name] = entry["status"]
        if reason:
            facts["progressing_reason"] = reason if reason in ("ProgressDeadlineExceeded", "ReplicaSetUpdated", "NewReplicaSetAvailable") else "other"
        observed(condition.get("status") == "False" and reason == "ProgressDeadlineExceeded", facts,
                 "The controller has not reported the stalled revision's progress deadline.")
        observed(len(new_pods) == len(new_unready) == 1 and new_pods[0].get("status", {}).get("phase") == "Running"
                 and rs["spec"]["replicas"] == 1 and new_ready == 0, facts,
                 "Expected one running, unready Pod on the new ReplicaSet.")
        api = next((container for container in new_pods[0]["status"].get("containerStatuses", [])
                    if container["name"] == "api"), {})
        observed("running" in api.get("state", {}) and api.get("ready") is False, facts,
                 "The new API container must be running with its readiness check failing.")
        return self.serving(op, dep, previous[0], pods, facts)

    def patch_probe(self, op, rollback):
        baseline = saved(op.run, "baseline")
        dep = self.owned(op, DEPLOYMENT)
        require(uid(dep) == baseline["deployment_uid"], "ownership")
        actual = dep["spec"]["template"]
        old, new = (FAILED_PATH, "/") if rollback else ("/", FAILED_PATH)
        path = actual["spec"]["containers"][0]["readinessProbe"]["httpGet"]["path"]
        require(path in (old, new) and digest(with_path(actual, "/")) == baseline["template_digest"], "ownership",
                "The live template has changes outside this exercise. Nothing was overwritten.")
        expected = saved(op.run, "fault") if rollback else baseline
        if rollback:
            require(digest(with_path(actual, FAILED_PATH)) == expected["template_digest"], "ownership")
        if path == new:
            return  # Mutation succeeded before a previous terminal interruption.
        require(revision(dep) == expected["revision"], "ownership", "The Deployment revision differs from the saved observation.")
        sets = self.get("replicasets.apps", ns=self.namespace, selector="cloudforge.ai/run=" + self.run_id)["items"]
        for receipt in ([baseline, expected] if rollback else [baseline]):
            require(any(uid(rs) == receipt["replicaset_uid"] and self.controlled(rs, "Deployment", {uid(dep)})
                        and revision(rs) == receipt["revision"] and digest(rs["spec"]["template"]) == receipt["template_digest"]
                        for rs in sets), "ownership", "A ReplicaSet from the saved rollout history has changed.")
        self.before_write()
        patch = [{"op": "test", "path": "/metadata/uid", "value": uid(dep)},
                 {"op": "test", "path": "/metadata/resourceVersion", "value": dep["metadata"]["resourceVersion"]},
                 {"op": "test", "path": PATH_KEY, "value": old}, {"op": "replace", "path": PATH_KEY, "value": new}]
        self.cli("patch", "deployment", "report-api", "--type=json", "-p", json.dumps(patch), ns=self.namespace)

    def run_prepared_stage(self, op, stage):
        if stage == "cleanup":
            # The run may have been prepared and interrupted before its first preflight.
            self.audit(op)
            return self.cleanup(op)
        proof = saved(op.run, "preflight")
        require(proof["evidence_origin"] == "live_cluster" and (proof["context"], proof["api_endpoint"], proof["cluster_uid"],
                proof["namespace_uid"]) == (self.context, self.server, self.cluster_uid, self.namespace_uid), "identity")
        self.audit(op)
        if stage == "deploy":
            return self.deploy(op)
        if stage in ("baseline", "recovery"):
            return observe(lambda: self.healthy(op, stage == "recovery"), seconds=120)
        if stage == "fault":
            self.patch_probe(op, False)
            return observe(lambda: self.stalled(op), seconds=150)
        require(stage == "repair" and any(e["stage"] == "diagnose" and e["status"] == "answered"
                and e["fields"].get("choice") == "rollback_previous" and e["fields"].get("correct") is True
                for e in op.run["events"]), "prerequisites", "Choose a recovery action from the saved observations first.")
        self.patch_probe(op, True)
        base = saved(op.run, "baseline")
        dep = self.owned(op, DEPLOYMENT)
        restored = digest(dep["spec"]["template"])
        require(restored == base["template_digest"])
        return {"deployment_uid": uid(dep), "restored_from_revision": base["revision"], "template_digest": restored}
