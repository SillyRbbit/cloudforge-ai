"""Offline fixtures for the three actual incident stages. No kubeconfig or cluster is used."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from test_terminal import lab, RUN
from test_rollout import event, owned_metadata
from cka_pod_incidents import DELETED_UID, FINALIZER, fixture


class SyntheticControlPlane:
    """Measure synthetic Kubernetes objects and execute the installed probe scripts in a temp directory."""

    def __init__(self, folder):
        self.folder = Path(folder)
        target = self.target = object.__new__(lab.IncidentTarget)
        target.namespace, target.run_id = lab.managed_namespace(RUN), RUN
        target.fixture = fixture()
        self.op = SimpleNamespace(run={"events": []}, create_tokens={k: str(uuid4()) for k in target.fixture})
        self.roots = {k: target.desired(k, self.op.create_tokens[k]) for k in target.fixture}
        for root in self.roots.values():
            root["metadata"].update(owned_metadata(root["metadata"]["name"]))
        target.context, target.server = "synthetic", "https://127.0.0.1:6443"
        target.cluster_uid, target.namespace_uid = str(uuid4()), str(uuid4())
        self.op.run["events"].append(event("preflight",dict(evidence_origin="live_cluster",context=target.context,
            api_endpoint=target.server,cluster_uid=target.cluster_uid,namespace_uid=target.namespace_uid)))
        self.op.resource_uids = {k: lab.uid(v) for k, v in self.roots.items()}
        self.dep = self.roots["Deployment/report-api"]
        self.svc = self.roots["Service/report-api"]
        self.svc["spec"].update(type="ClusterIP", clusterIP="10.0.0.1")
        self.dep["metadata"].update(generation=1)
        self.dep["metadata"]["annotations"][lab.rollout.REVISION_ANNOTATION] = "1"
        self.dep["status"] = {"observedGeneration": 1}
        self.rs = {"spec": {"template": deepcopy(self.dep["spec"]["template"])},
                   "metadata": owned_metadata("report-api-rs", "Deployment", lab.uid(self.dep))}
        self.rs["metadata"]["annotations"] = {lab.rollout.REVISION_ANNOTATION: "1"}
        self.rs["spec"]["template"]["metadata"]["labels"]["pod-template-hash"] = "a11"
        self.pods = [self.make_pod("report-api-a"), self.make_pod("report-api-b")]
        self.api = self.dep["spec"]["template"]["spec"]["containers"][0]
        self.boot()
        self.endpoint_override = None
        self.restart_events = self.deleted = 0
        self.pause_after = None
        self.replace_name = "report-api-new"
        target.get, target.cli = self.get, self.cli
        target.request, target.check_grant, target.before_write, target.audit = Mock(), Mock(), Mock(), Mock()

    def make_pod(self, name):
        meta = owned_metadata(name, "ReplicaSet", lab.uid(self.rs))
        meta["labels"] = {"cloudforge.ai/run": RUN}
        return {"metadata": meta, "status": {"conditions": [{"type": "Ready", "status": "True"}],
                "containerStatuses": [{"name": "api", "restartCount": 0}]}}

    def shell(self, code, *args):
        code = code.replace('/probe-state', '"'+str(self.folder)+'"')
        return subprocess.run(["/bin/sh", "-c", code, "incident", *args],
                              env={"POD_UID": lab.uid(self.pods[0]), "PATH": "/bin:/usr/bin"}, capture_output=True)

    def boot(self):
        command = self.api["command"][-1].replace("/tmp/index.html", "index.html").replace("exec httpd -f -p 8080 -h /tmp", ":")
        self.shell(command).check_returncode()

    def stop_after(self, step):
        if self.pause_after == step:
            self.pause_after = None
            raise lab.Blocked("unavailable", message="Injected lost acknowledgement")

    def get(self, kind, name=None, *, ns=None, selector=None):
        if ns != self.target.namespace:
            raise AssertionError("wrong namespace")
        if kind == "replicasets.apps":
            return {"items": [self.rs]}
        if kind == "pods":
            return {"items": self.pods}
        if kind.lower() == "pod" and name != "client":
            return next((p for p in self.pods if p["metadata"]["name"] == name), None)
        if kind == "endpointslices.discovery.k8s.io":
            refs = [{"conditions": {"ready": True}, "targetRef": {"kind": "Pod", "name": p["metadata"]["name"],
                     "namespace": ns, "uid": self.endpoint_override or lab.uid(p)}} for p in self.pods if lab.ready(p)]
            return {"items": [{"metadata": owned_metadata("slice", "Service", lab.uid(self.svc)),
                               "ports": [{"protocol": "TCP", "port": 8080}], "endpoints": refs}]}
        return self.roots.get(kind.capitalize()+"/"+name)

    def cli(self, *args, ns=None, check=True, data=None):
        if ns != self.target.namespace and args[0] != "delete":
            raise AssertionError("wrong namespace")
        if args[0] == "exec":
            if args[1] != self.pods[0]["metadata"]["name"] or args[2:7] != ("-c", "api", "--", "sh", "-c"):
                raise AssertionError("not the bounded target command")
            result = self.shell(args[7], *args[9:])
            self.pods[0]["status"]["conditions"][0]["status"] = "False" if (self.folder/"unready").is_dir() else "True"
            if (self.folder/"armed").is_dir() and not (self.folder/"restarted").exists():
                if not self.shell(self.api["livenessProbe"]["exec"]["command"][-1]).returncode:
                    raise AssertionError("expected real fixture probe failure")
                self.restart_events += 1
                self.pods[0]["status"]["containerStatuses"][0]["restartCount"] += 1
                self.boot()
            self.stop_after("exec")
            return result
        if args[0] == "delete":
            expected = f"/api/v1/namespaces/{self.target.namespace}/pods/{self.pods[0]['metadata']['name']}"
            if args != ("delete", "--raw", expected, "-f", "-"):
                raise AssertionError("unbounded DELETE")
            pod = self.pods[0]
            pre = json.loads(data)["preconditions"]
            assert pre == {"uid": lab.uid(pod), "resourceVersion": pod["metadata"]["resourceVersion"]}
            assert pod["metadata"]["finalizers"] == [FINALIZER]
            if "deletionTimestamp" not in pod["metadata"]:
                pod["metadata"]["deletionTimestamp"] = "2026-01-01T00:00:00Z"
                self.deleted += 1
            self.stop_after("delete")
            return
        if args[0] != "patch":
            raise AssertionError("unexpected command")
        obj = self.get(args[1], args[2], ns=ns)
        tests = json.loads(args[-1])
        assert tests[0]["value"] == lab.uid(obj) and tests[1]["value"] == obj["metadata"]["resourceVersion"]
        edit = tests[-1]
        if edit["path"] == "/metadata/finalizers":
            obj["metadata"]["finalizers"] = edit["value"]
            self.stop_after("hold")
        elif edit["path"] == "/metadata/annotations/cloudforge.ai~1deleted-pod-uid":
            obj["metadata"]["annotations"][DELETED_UID] = edit["value"]
            self.stop_after("receipt")
        elif edit["path"] == "/metadata/finalizers/0":
            assert obj["metadata"]["finalizers"] == [FINALIZER]
            obj["metadata"]["finalizers"] = []
            if "deletionTimestamp" in obj["metadata"]:
                self.pods[0] = self.make_pod(self.replace_name)
            self.stop_after("release")
        else:
            raise AssertionError("unexpected JSON patch")
        obj["metadata"]["resourceVersion"] = str(int(obj["metadata"]["resourceVersion"])+1)

    def stage(self, stage):
        # One observation per invocation keeps deliberately failing checks quick.
        with patch.object(lab.incidents, "observe", side_effect=lambda check, seconds: check()):
            result = self.target.run_prepared_stage(self.op, stage)
        self.op.run["events"].append(event(stage, result))
        return result


class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.fx = SyntheticControlPlane(self.enterContext(TemporaryDirectory()))
        self.base = self.fx.stage("baseline")

    def through_restart(self):
        for stage in ("unready", "rejoin", "restart"):
            self.fx.stage(stage)

    def test_one_of_each_incident_even_after_lost_exec_and_delete_acknowledgements(self):
        fx = self.fx
        for stage in ("unready", "rejoin", "restart"):
            fx.pause_after = "exec"
            with self.assertRaisesRegex(lab.Blocked, "acknowledgement"):
                fx.stage(stage)
            evidence = fx.stage(stage)
            self.assertEqual(evidence["pod_uid"], self.base["pod_uid"])
            self.assertEqual(evidence["restart_count"], int(stage == "restart"))
            self.assertEqual(len(evidence["ready_targets"]), 1 if stage == "unready" else 2)
            self.assertEqual(evidence["client_response"], "summary")
        for point in ("hold", "delete", "receipt", "release"):
            fx.pause_after = point
            with self.assertRaisesRegex(lab.Blocked, "acknowledgement"):
                fx.stage("replace")
        replacement = fx.stage("replace")
        self.assertNotEqual(replacement["pod_uid"], self.base["pod_uid"])
        self.assertEqual(replacement["restart_count"], 0)
        self.assertEqual(replacement["peer_uid"], self.base["peer_uid"])
        self.assertEqual(replacement["replicaset_uid"], self.base["replicaset_uid"])
        self.assertEqual((fx.deleted, fx.restart_events), (1, 1))

    def test_recreated_pod_with_same_name_is_compared_by_uid(self):
        self.through_restart()
        self.fx.replace_name = self.base["pod_name"]
        replacement = self.fx.stage("replace")
        self.assertEqual(replacement["pod_name"], self.base["pod_name"])
        self.assertNotEqual(replacement["pod_uid"], self.base["pod_uid"])

    def test_foreign_uid_in_endpoint_and_failed_response_stay_resumable(self):
        fx = self.fx
        fx.endpoint_override = str(uuid4())
        with self.assertRaisesRegex(lab.Blocked, "EndpointSlice"):
            fx.stage("unready")
        fx.endpoint_override = None
        fx.target.request.side_effect = lab.Blocked("observation", {"client_response":"unexpected"})
        with self.assertRaises(lab.Blocked) as miss:
            fx.stage("unready")
        self.assertFalse(miss.exception.fields["pod_ready"])
        self.assertEqual(miss.exception.fields["client_response"], "unexpected")
        fx.target.request.side_effect = None
        self.assertFalse(fx.stage("unready")["pod_ready"])

    def test_unrelated_target_restart_never_arms_a_second_fault(self):
        fx = self.fx
        fx.stage("unready")
        fx.stage("rejoin")
        fx.boot()  # A different restart, before the liveness command.
        fx.pods[0]["status"]["containerStatuses"][0]["restartCount"] += 1
        with self.assertRaises(lab.Blocked):
            fx.stage("restart")
        self.assertFalse((fx.folder/"armed").exists())
        self.assertEqual(fx.restart_events, 0)

    def test_foreign_replacement_cannot_earn_credit_or_be_deleted(self):
        self.through_restart()
        fx = self.fx
        fx.pods[0] = fx.make_pod("report-api-external")
        with self.assertRaisesRegex(lab.Blocked, "disappeared"):
            fx.stage("replace")
        self.assertEqual(fx.deleted, 0)

    def test_foreign_peer_blocks_new_fault(self):
        self.fx.pods[1] = self.fx.make_pod("report-api-peer2")
        with self.assertRaisesRegex(lab.Blocked, "peer"):
            self.fx.stage("unready")
        self.assertFalse((self.fx.folder/"unready").exists())

    def test_early_cleanup_releases_only_the_run_finalizer_then_uses_scoped_root_cleanup(self):
        fx = self.fx
        self.through_restart()
        fx.pause_after = "delete"
        with self.assertRaises(lab.Blocked):
            fx.stage("replace")
        fx.op.begin_cleanup = Mock()
        with patch.object(lab.Target, "cleanup", return_value={"owned_objects_remaining": 0}) as roots:
            self.assertEqual(fx.target.cleanup(fx.op), {"owned_objects_remaining": 0})
        fx.op.begin_cleanup.assert_called_once()
        roots.assert_called_once_with(fx.op)
        self.assertEqual(fx.deleted, 1)
        self.assertEqual(set(fx.target.cleanup_roots), {"Deployment/report-api", "Service/report-api", "Pod/client"})

    def test_foreign_finalizer_blocks_deletion(self):
        fx = self.fx
        self.through_restart()
        fx.pods[0]["metadata"]["finalizers"] = ["foreign.example/hold"]
        with self.assertRaisesRegex(lab.Blocked, "unfamiliar finalizer"):
            fx.stage("replace")
        self.assertEqual(fx.deleted, 0)

    def test_grant_and_scope_are_separate_from_rollout(self):
        run = {"id": RUN, "lab_type": "workloads-04", "fixture_revision": 1, "events":[]}
        settings = dict(LAB_CONTEXT="k3d-cloudforge-cka", LAB_API_ENDPOINT="https://127.0.0.1:6443",
                        LAB_CLUSTER_UID=str(uuid4()), LAB_WITNESS_NAMESPACE="witness", KUBECONFIG="/fake")
        with patch.dict(os.environ, {**settings, "LAB_APPROVED_ROLLOUT_RUN": RUN}, clear=True), \
             patch.object(lab.rollout, "read_operator_profile", return_value=settings), patch.object(lab.Target,"cli") as wire:
            target = object.__new__(lab.IncidentTarget)
            target.grant_root, target.saved_run = None, run
            with self.assertRaisesRegex(lab.Blocked,"grant approval"):
                target.cli("delete")
            with patch.dict(os.environ, {"LAB_APPROVED_PROBE_RUN": RUN}):
                target.cli("delete")
            wire.assert_called_once_with("delete")
        for key in ["Deployment/report-api", "Pod/client"]:
            spec = fixture()[key]["spec"]
            container = spec.get("template", {}).get("spec", spec)["containers"][0]
            self.assertEqual((container["image"],container["imagePullPolicy"]), ("busybox:1.36.1","Never"))
