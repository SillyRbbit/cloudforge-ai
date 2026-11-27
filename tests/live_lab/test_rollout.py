"""Exercise bounded rollout observations and wire mutations with disposable synthetic API objects."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from test_terminal import lab, RUN
from cloudforge import live_lab
from cloudforge.database import initialize, make_engine, write_session
from cloudforge.models import User
from live_lab_profile import TARGET_ENV

rollout = lab.rollout


def event(stage, fields, status="verified"):
    return {"stage": stage, "status": status, "fields": fields}


def owned_metadata(name, parent_kind=None, parent=None):
    meta = {"name": name, "uid": str(uuid4()), "resourceVersion": "7"}
    if parent_kind:
        meta["ownerReferences"] = [{"kind": parent_kind, "uid": parent, "controller": True}]
    return meta


class RolloutTests(unittest.TestCase):
    def setUp(self):
        self.target = target = object.__new__(lab.RolloutTarget)
        target.run_id = RUN
        target.namespace = lab.managed_namespace(RUN)
        target.fixture = rollout.fixture()
        self.op = SimpleNamespace(run={"events": []}, create_tokens={k: str(uuid4()) for k in rollout.ROOTS})
        self.roots = {k: target.desired(k, self.op.create_tokens[k]) for k in rollout.ROOTS}
        for obj in self.roots.values():
            obj["metadata"].update(owned_metadata(obj["metadata"]["name"]))
        self.dep = self.roots[rollout.DEPLOYMENT]
        self.op.resource_uids = {k: lab.uid(v) for k, v in self.roots.items()}
        self.svc = self.roots[rollout.SERVICE]
        self.svc["spec"].update(type="ClusterIP", clusterIP="10.0.0.1")
        self.baseline_template = deepcopy(self.dep["spec"]["template"])
        self.old = self.replica_set("report-api-old", 1, self.baseline_template, 2)
        self.sets = [self.old]
        self.pods = [self.pod(self.old, i, True) for i in (1, 2)]
        self.dep["metadata"].update(generation=1)
        self.dep["metadata"].setdefault("annotations", {})[rollout.REVISION_ANNOTATION] = "1"
        self.dep["status"] = {"observedGeneration": 1, "updatedReplicas": 2, "availableReplicas": 2,
                              "conditions": [{"type": "Available", "status": "True"}]}
        self.get = target.get = Mock(side_effect=self.read)
        target.request = Mock()
        target.before_write = Mock()
        target.cli = Mock(side_effect=self.mutate)

    def read(self, kind, name=None, *, ns=None, selector=None):
        self.assertEqual(ns, self.target.namespace)
        if kind == "replicasets.apps":
            return {"items": self.sets}
        if kind == "pods":
            return {"items": self.pods}
        if kind == "endpointslices.discovery.k8s.io":
            meta = owned_metadata("slice", "Service", lab.uid(self.svc))
            endpoints = [{"conditions": {"ready": True}, "targetRef": {"kind": "Pod", "name": p["metadata"]["name"],
                          "namespace": ns, "uid": lab.uid(p)}} for p in self.pods if lab.ready(p)]
            return {"items": [{"metadata": meta, "ports": [{"protocol": "TCP", "port": 8080}], "endpoints": endpoints}]}
        return self.roots.get(kind.capitalize() + "/" + name)

    def replica_set(self, name, rev, template, count):
        template = deepcopy(template)
        template["metadata"]["labels"]["pod-template-hash"] = name
        meta = owned_metadata(name, "Deployment", lab.uid(self.dep))
        meta["annotations"] = {rollout.REVISION_ANNOTATION: str(rev)}
        return {"metadata": meta, "spec": {"replicas": count, "template": template},
                "status": {"availableReplicas": count, "readyReplicas": count}}

    def pod(self, rs, index, is_ready):
        meta = owned_metadata(rs["metadata"]["name"] + "-" + str(index), "ReplicaSet", lab.uid(rs))
        return {"metadata": meta, "status": {"phase": "Running", "containerStatuses": [
            {"name": "api", "ready": is_ready, "state": {"running": {}}}],
            "conditions": [{"type": "Ready", "status": "True" if is_ready else "False"}]}}

    def mutate(self, *args, ns):
        self.assertEqual(ns, self.target.namespace)
        self.assertEqual(args[:5], ("patch", "deployment", "report-api", "--type=json", "-p"))
        guards, change = json.loads(args[5])[:-1], json.loads(args[5])[-1]
        self.assertEqual(guards, [{"op": "test", "path": "/metadata/uid", "value": lab.uid(self.dep)},
                                  {"op": "test", "path": "/metadata/resourceVersion", "value": "7"},
                                  {"op": "test", "path": rollout.PATH_KEY, "value": self.dep["spec"]["template"][
                                      "spec"]["containers"][0]["readinessProbe"]["httpGet"]["path"]}])
        self.assertEqual((change["op"], change["path"]), ("replace", rollout.PATH_KEY))
        template = rollout.with_path(self.dep["spec"]["template"], change["value"])
        self.dep["spec"]["template"] = template
        if change["value"] == rollout.FAILED_PATH:
            self.new = self.replica_set("report-api-new", 2, template, 1)
            self.new["status"] = {"readyReplicas": 0}
            self.sets.append(self.new)
            self.pods.append(self.pod(self.new, 1, False))
            self.dep["status"]["conditions"].append({"type": "Progressing", "status": "False", "reason": "ProgressDeadlineExceeded"})
            ver = 2
        else:
            self.assertEqual(change["value"], "/")
            self.new["spec"]["replicas"] = 0
            self.pods.pop()
            ver = 3
            self.old["metadata"]["annotations"][rollout.REVISION_ANNOTATION] = str(ver)
        self.dep["metadata"]["annotations"][rollout.REVISION_ANNOTATION] = str(ver)
        self.dep["metadata"]["generation"] = self.dep["status"]["observedGeneration"] = ver

    def test_serving_stalled_and_recovered_with_interruption_and_failed_response(self):
        t, op = self.target, self.op
        baseline = t.healthy(op, False)
        op.run["events"].append(event("baseline", baseline))
        t.patch_probe(op, False)
        t.patch_probe(op, False)  # idempotent recovery after patch but before receipt
        t.cli.assert_called_once()
        stalled = t.stalled(op)
        self.assertEqual((stalled["available_condition"], stalled["progressing_condition"]), ("True", "False"))
        self.assertEqual(stalled["original_replicaset_uid"], baseline["replicaset_uid"])
        self.assertEqual(stalled["old_ready_pods"], ["report-api-old-1", "report-api-old-2"])
        self.assertEqual(stalled["new_unready_pods"], ["report-api-new-1"])
        op.run["events"].append(event("fault", stalled))
        with patch.dict(self.dep["metadata"]["annotations"], {rollout.REVISION_ANNOTATION: "99"}), self.assertRaisesRegex(lab.Blocked, "revision differs"):
            t.patch_probe(op, True)
        with patch.dict(self.old["metadata"], {"uid": str(uuid4())}), self.assertRaisesRegex(lab.Blocked, "history has changed"):
            t.patch_probe(op, True)
        t.cli.assert_called_once()
        t.patch_probe(op, True)
        t.patch_probe(op, True)
        self.assertEqual(t.cli.call_count, 2)
        t.request.side_effect = lab.Blocked("observation", {"client_response": "unexpected"})
        with self.assertRaises(lab.Blocked) as failed:
            t.healthy(op, True)
        self.assertEqual(failed.exception.fields["client_response"], "unexpected")
        self.assertEqual(failed.exception.fields["ready_replicas"], 2)
        t.request.side_effect = None
        recovery = t.healthy(op, True)
        self.assertEqual((recovery["revision"], recovery["client_response"]), (3, "summary"))
        for field in ("template_digest", "replicaset_uid", "deployment_uid"):
            self.assertEqual(recovery[field], baseline[field])

    def test_replaced_or_unowned_pods_and_template_drift_block(self):
        self.op.run["events"].append(event("baseline", self.target.healthy(self.op, False)))
        self.pods[0]["metadata"]["ownerReferences"][0]["uid"] = str(uuid4())
        with self.assertRaisesRegex(lab.Blocked, "ownership"):
            self.target.healthy(self.op, False)
        self.dep["spec"]["template"]["spec"]["containers"][0]["image"] = "unrelated"
        with self.assertRaisesRegex(lab.Blocked, "outside this exercise"):
            self.target.patch_probe(self.op, False)
        self.target.cli.assert_not_called()

    def test_waiting_for_deadline_retains_observed_conditions_and_descendants(self):
        self.op.run["events"].append(event("baseline", self.target.healthy(self.op, False)))
        self.target.patch_probe(self.op, False)
        cond = self.dep["status"]["conditions"][-1]
        cond.update(status="True", reason="ReplicaSetUpdated")
        with self.assertRaisesRegex(lab.Blocked, "progress deadline") as waiting:
            self.target.stalled(self.op)
        self.assertEqual(waiting.exception.fields["progressing_condition"], "True")
        self.assertEqual(waiting.exception.fields["progressing_reason"], "ReplicaSetUpdated")
        self.assertEqual(waiting.exception.fields["new_ready_replicas"], 0)
        self.assertEqual(waiting.exception.fields["old_ready_pods"], ["report-api-old-1", "report-api-old-2"])
        cond.update(status="False", reason="ProgressDeadlineExceeded")
        self.dep["status"]["conditions"][0]["status"] = "Unknown"
        with self.assertRaises(lab.Blocked) as unavailable:
            self.target.stalled(self.op)
        self.assertEqual(unavailable.exception.fields["available_condition"], "Unknown")

    def test_unknown_resource_kind_in_rollout_namespace_blocks_inventory(self):
        t = self.target
        t.preparation = {"descendant_uids": []}
        t.listable_resources = lambda: ["pods", "deployments.apps", "services", "jobs.batch"]
        t.names = lambda resource: ["someone-elses-job"] if resource == "jobs.batch" else []
        # Empty the three run roots. An unexpected object alone must prevent all writes.
        t.get = lambda kind, name=None, **kw: None if name else {"items": []}
        with self.assertRaisesRegex(lab.Blocked, "Unfamiliar jobs.batch/someone-elses-job"):
            t.inventory(self.op)
        t.cli.assert_not_called()

    def test_only_owned_three_roots_eligible_for_cleanup(self):
        t = self.target
        t.namespace_uid = str(uuid4())
        self.op.begin_cleanup = Mock()
        t.identity = Mock()
        t.get = lambda kind, name=None, **kw: self.roots.get(kind + "/" + name) if name else {"items": []}
        t.cli = Mock(return_value=SimpleNamespace(stdout=""))
        deletes = {}
        def delete(key, obj):
            deletes[key] = lab.uid(obj)
            self.roots.pop(key)
        t.delete_owned = delete
        result = t.cleanup(self.op)
        self.assertEqual(deletes, self.op.resource_uids)
        self.assertTrue(result["namespace_retained"])
        self.assertEqual(result["owned_objects_remaining"], 0)
        self.op.begin_cleanup.assert_called_once()

    def test_foreign_root_blocks_cleanup_before_any_write(self):
        self.svc["metadata"]["uid"] = str(uuid4())
        self.op.begin_cleanup = Mock()
        with self.assertRaisesRegex(lab.Blocked, "ownership"):
            self.target.cleanup(self.op)
        self.op.begin_cleanup.assert_not_called()
        self.target.before_write.assert_not_called()
        self.target.cli.assert_not_called()


class RolloutGateTests(unittest.TestCase):
    def test_plan_and_unapproved_prepare_through_actual_cli_leave_namespace_unreserved(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        db = root / "synthetic.sqlite3"
        kubeconfig = root / "disposable-config"
        kubeconfig.touch()
        setup = dict(context="k3d-cloudforge-cka", api_endpoint="https://127.0.0.1:16443", cluster_uid=str(uuid4()),
                     witness_namespace="synthetic-witness", kubeconfig=str(kubeconfig), sqlite_database=str(db))
        profile = root / ".data/live-lab-operator.json"
        profile.parent.mkdir()
        profile.write_text(json.dumps(setup))
        profile.chmod(0o600)
        env = {var: setup[key] for key, var in TARGET_ENV.items()}
        env["CLOUDFORGE_DATABASE_URL"] = "sqlite:///" + str(db)
        engine = make_engine(env["CLOUDFORGE_DATABASE_URL"])
        self.addCleanup(engine.dispose)
        initialize(engine)
        with write_session(engine) as session:
            owner = str(uuid4())
            session.add(User(id=owner, email="demo@example.test", display_name="Rollout", password_hash="unusable"))
            session.flush()
            run_id = live_lab.start(session, owner, None, rollout.TYPE).id
        with patch.object(lab, "ROOT", root), patch.dict(os.environ, env, clear=True), patch.object(lab.Target, "invoke") as wire:
            for action, code in (("plan", 0), ("prepare", 1)):
                out = StringIO()
                with patch.object(lab.sys, "argv", ["cka-live-lab.py", run_id, action]), redirect_stdout(out), redirect_stderr(out):
                    self.assertEqual(lab.main(), code, out.getvalue())
                if action == "plan":
                    for value in ("k3d-cloudforge-cka", setup["api_endpoint"], lab.managed_namespace(run_id),
                                  "busybox:1.36.1", "Cleanup deletes only", run_id):
                        self.assertIn(value, out.getvalue())
                else:
                    self.assertIn("grant approval", out.getvalue())
                wire.assert_not_called()
        with live_lab.operator_preparation(engine, run_id) as op:
            self.assertIsNone(op.token)
            self.assertIsNone(op.namespace_uid)
            self.assertEqual(op.run["next_stage"], "preflight")
            self.assertEqual(op.run["events"], [])

    def test_grant_and_independent_target_pins_checked_before_each_write(self):
        run = {"id": RUN, "lab_type": rollout.TYPE, "fixture_revision": 1, "events": []}
        settings = dict(LAB_CONTEXT="k3d-cloudforge-cka", LAB_API_ENDPOINT="https://127.0.0.1:6443",
                        LAB_CLUSTER_UID=str(uuid4()), LAB_WITNESS_NAMESPACE="witness", KUBECONFIG="/disposable")
        with patch.dict(os.environ, settings, clear=True), patch.object(rollout, "read_operator_profile", return_value=settings), \
             patch.object(lab.Target, "cli") as wire:
            self.assertEqual(rollout.pinned_target(None, run, require_grant=False), settings)
            t = object.__new__(lab.RolloutTarget)
            t.saved_run, t.grant_root = run, None
            for cmd in ("create", "patch", "delete"):
                with self.subTest(cmd=cmd), self.assertRaisesRegex(lab.Blocked, "grant approval"):
                    t.cli(cmd)
            with patch.dict(os.environ, {"LAB_APPROVED_ROLLOUT_RUN": str(uuid4())}), self.assertRaises(lab.Blocked):
                t.cli("create")
            with patch.dict(os.environ, {"LAB_APPROVED_ROLLOUT_RUN": RUN, "LAB_CONTEXT": "wrong"}), self.assertRaises(lab.Blocked):
                t.cli("patch")
            with patch.dict(run, {"fixture_revision": 2}), self.assertRaises(lab.Blocked):
                t.cli("delete")
            wire.assert_not_called()
            with patch.dict(os.environ, {"LAB_APPROVED_ROLLOUT_RUN": RUN}):
                t.cli("create")
            wire.assert_called_once_with("create")

    def test_fixture_is_offline_and_fault_changes_only_probe(self):
        fixture = rollout.fixture()
        self.assertEqual(fixture.keys(), rollout.ROOTS.keys())
        pod = fixture[rollout.DEPLOYMENT]["spec"]["template"]
        for spec in (pod["spec"], fixture[rollout.CLIENT]["spec"]):
            self.assertEqual([(c["image"], c["imagePullPolicy"]) for c in spec["containers"]], [("busybox:1.36.1", "Never")])
        self.assertEqual(rollout.with_path(rollout.with_path(pod, rollout.FAILED_PATH), "/"), pod)
