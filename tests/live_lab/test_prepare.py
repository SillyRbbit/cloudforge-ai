"""Exercise the prepare command's Kubernetes boundary without using a real cluster."""
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from test_terminal import lab, RUN


def new_uid():
    return str(uuid4())


class ManagedPreparationTests(unittest.TestCase):
    def setUp(self):
        self.ns = lab.managed_namespace(RUN)
        self.cluster = new_uid()
        self.witness = new_uid()
        self.namespace = None
        self.resources = {"configmaps": ["kube-root-ca.crt"], "serviceaccounts": ["default"], "pods": []}
        self.objects = {}
        self.events = []
        self.writes = []
        self.target_env = {
            "CLOUDFORGE_KUBECTL": lab.local_kubectl(),
            "LAB_CONTEXT": "local-disposable", "LAB_API_ENDPOINT": "https://127.0.0.1:16443",
            "LAB_WITNESS_NAMESPACE": "witness", "LAB_CLUSTER_UID": self.cluster,
            "KUBECONFIG": self.enterContext(tempfile.NamedTemporaryFile()).name,
        }
        self.enterContext(patch.dict(os.environ, self.target_env, clear=True))
        self.op = SimpleNamespace(run={"next_stage": "preflight"}, namespace_uid=None, resource_uids={},
                                  create_tokens={}, preparation={"token": None, "descendant_uids": []})
        self.op.reserve = self.reserve
        self.op.bind = self.bind

    def reserve(self, context, server, cluster_uid, witness_uid):
        self.assertEqual((cluster_uid, witness_uid), (self.cluster, self.witness))
        token = self.op.preparation["token"] or new_uid()
        self.op.preparation.update(context=context, api_endpoint=server, cluster_uid=cluster_uid,
                                   witness_uid=witness_uid, token=token)
        return token

    def bind(self, ns_uid):
        self.assertIsNone(self.op.namespace_uid)
        self.op.namespace_uid = self.op.preparation["namespace_uid"] = ns_uid

    def target(self):
        target = lab.Target(RUN, namespace=self.ns, preparation=self.op.preparation)
        target.invoke = Mock(return_value=SimpleNamespace(stdout=target.context + "\n" + target.server + "\n\n"))
        target.get = self.get
        target.cli = self.cli
        target.prerequisites = Mock(return_value=1)
        target.listable_resources = lambda: list(self.resources)
        target.names = lambda resource: self.resources[resource][:]
        return target

    def get(self, kind, name=None, ns=None, **kwargs):
        if kind == "namespace":
            if name == "kube-system":
                return {"metadata": {"uid": self.cluster}}
            if name == "witness":
                return {"metadata": {"uid": self.witness}, "status": {"phase": "Active"}}
            self.assertEqual(name, self.ns)
            return self.namespace
        self.assertEqual(ns, self.ns)
        if name is None:
            return {"items": []}
        return self.objects.get((kind, name))

    def cli(self, *args, ns=None, data=None):
        if args[0] == "create":
            self.assertIsNone(ns)
            self.assertIsNone(self.namespace)
            manifest = json.loads(data)
            self.assertEqual(manifest["kind"], "Namespace")
            self.assertEqual(manifest["metadata"]["name"], self.ns)
            self.namespace = {**manifest, "status": {"phase": "Active"}}
            self.namespace["metadata"]["uid"] = new_uid()
            self.writes.append(self.namespace["metadata"]["uid"])
            return SimpleNamespace(stdout=json.dumps(self.namespace))
        self.assertEqual(args[:2], ("get", "events"))
        self.assertEqual(ns, self.ns)
        return SimpleNamespace(stdout="\n".join(self.events))

    def test_repeat_preparation_recovers_interrupted_create_without_replacement(self):
        with patch.object(self.op, "bind", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            self.target().prepare(self.op)
        self.assertIsNone(self.op.namespace_uid)
        self.assertEqual(self.target().prepare(self.op), "preflight")
        self.assertEqual(self.target().prepare(self.op), "preflight")
        self.assertEqual(self.writes, [self.op.namespace_uid])
        target = self.target()
        self.assertTrue(all(target.desired(key, new_uid())["metadata"]["namespace"] == self.ns for key in lab.ROOTS))

    def test_no_adoption_of_a_colliding_namespace(self):
        self.namespace = {"metadata": {"name": self.ns, "uid": new_uid()}, "status": {"phase": "Active"}}
        with self.assertRaisesRegex(lab.Blocked, "without a saved creation intent"):
            self.target().prepare(self.op)
        self.assertIsNone(self.op.preparation["token"])
        self.assertEqual(self.writes, [])

    def test_bound_missing_namespace_refuses_to_recreate(self):
        self.target().prepare(self.op)
        self.namespace = None
        with self.assertRaisesRegex(lab.Blocked, "previously bound.*missing"):
            self.target().prepare(self.op)
        self.assertEqual(self.writes, [self.op.namespace_uid])

    def test_empty_preflight_refuses_and_preserves_unfamiliar_resource(self):
        self.target().prepare(self.op)
        self.resources["secrets"] = ["unrelated"]
        with self.assertRaisesRegex(lab.Blocked, "Unfamiliar secrets/unrelated"):
            self.target().prepare(self.op)
        self.assertEqual(self.resources["secrets"], ["unrelated"])
        self.assertEqual(self.writes, [self.op.namespace_uid])

    def test_changed_marker_or_namespace_uid_refuses(self):
        self.target().prepare(self.op)
        annotations = self.namespace["metadata"]["annotations"]
        with patch.dict(annotations, {lab.PREPARATION: new_uid()}):
            with self.assertRaisesRegex(lab.Blocked, "private creation marker"):
                self.target().prepare(self.op)
        with patch.dict(self.namespace["metadata"], {"uid": new_uid()}):
            with self.assertRaisesRegex(lab.Blocked, "namespace UID differs"):
                self.target().prepare(self.op)
        self.assertEqual(self.writes, [self.op.namespace_uid])

    def test_resumed_run_inventory_checks_known_roots_and_event_subjects(self):
        self.target().prepare(self.op)
        target = self.target()
        self.op.run["next_stage"] = "baseline"
        key = "ConfigMap/report"
        token = self.op.create_tokens[key] = new_uid()
        obj = self.objects[("ConfigMap", "report")] = target.desired(key, token)
        owned_uid = self.op.resource_uids[key] = obj["metadata"]["uid"] = new_uid()
        self.resources["configmaps"].append("report")
        self.resources["events"] = ["report-event"]
        self.events.append(f"report-event {owned_uid}")
        self.assertEqual(target.prepare(self.op), "baseline")
        self.events[0] = "report-event " + new_uid()
        with self.assertRaisesRegex(lab.Blocked, "Unfamiliar events/report-event"):
            target.prepare(self.op)
        self.events.clear()
        obj["metadata"]["uid"] = new_uid()
        with self.assertRaisesRegex(lab.Blocked, "Unfamiliar configmaps/report"):
            target.prepare(self.op)
        self.assertEqual(self.writes, [self.op.namespace_uid])

    def test_cleanup_handles_a_recorded_root_which_disappears_between_list_and_get(self):
        target = self.target()
        self.op.run["next_stage"] = "cleanup"
        token = self.op.create_tokens["Pod/client"] = new_uid()
        self.op.resource_uids["Pod/client"] = new_uid()
        self.resources["pods"] = ["client"]
        self.assertEqual(target.inventory(self.op), set())

        # A same-name object present at GET must still match the recorded UID.
        other = self.objects[("Pod", "client")] = target.desired("Pod/client", token)
        other["metadata"]["uid"] = new_uid()
        with self.assertRaisesRegex(lab.Blocked, "Unfamiliar pods/client"):
            target.inventory(self.op)
        self.assertEqual(self.writes, [])

    def test_approved_cluster_and_saved_witness_are_required(self):
        self.target().prepare(self.op)
        for key, value in (("LAB_CLUSTER_UID", new_uid()), ("LAB_CONTEXT", "other"),
                           ("LAB_API_ENDPOINT", "https://127.0.0.1:23456")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), patch.object(lab.Target, "invoke") as invoke:
                with self.assertRaisesRegex(lab.Blocked, "approved cluster target differs"):
                    self.target()
                invoke.assert_not_called()
        self.witness = new_uid()
        with self.assertRaisesRegex(lab.Blocked, "witness namespace UID changed"):
            self.target().prepare(self.op)
        self.assertEqual(self.writes, [self.op.namespace_uid])

    def test_managed_stage_requires_prepare(self):
        with self.assertRaisesRegex(lab.Blocked, "Prepare this run"):
            self.target().stage(self.op, "preflight")
        self.assertEqual(self.writes, [])

    def test_measurement_refuses_a_preflight_from_another_cluster_before_access(self):
        self.target().prepare(self.op)
        target = self.target()
        self.op.run["events"] = [{"stage": "preflight", "status": "verified", "fields": {
            "context": target.context, "api_endpoint": target.server, "cluster_uid": new_uid(),
            "namespace_uid": self.op.namespace_uid
        }}]
        with patch.object(target, "get") as read, self.assertRaisesRegex(lab.Blocked, "preflight identities differ"):
            target.stage(self.op, "baseline")
        read.assert_not_called()

    def test_successful_measurement_is_withheld_if_a_foreign_resource_appeared(self):
        self.target().prepare(self.op)
        target = self.target()
        self.resources["configmaps"].append("unfamiliar")
        with patch.object(target, "run_prepared_stage", return_value={"selector": "app=report-api"}):
            with self.assertRaisesRegex(lab.Blocked, "Unfamiliar configmaps/unfamiliar"):
                target.stage(self.op, "repair")

    def test_legacy_endpoints_requires_owned_service_and_both_controller_labels(self):
        self.target().prepare(self.op)
        target = self.target()
        key = "Service/report-api"
        token = self.op.create_tokens[key] = new_uid()
        svc = self.objects[("Service", "report-api")] = target.desired(key, token)
        self.op.resource_uids[key] = svc["metadata"]["uid"] = new_uid()
        labels = {"endpoints.kubernetes.io/managed-by": "endpoint-controller"}
        ep_uid = new_uid()
        self.objects[("endpoints", "report-api")] = {"metadata": {"uid": ep_uid, "labels": labels}}
        self.resources["services"] = ["report-api"]
        self.resources["endpoints"] = ["report-api"]
        with self.assertRaisesRegex(lab.Blocked, "Unfamiliar endpoints/report-api"):
            target.inventory(self.op)
        labels[lab.OWNER] = RUN
        self.assertEqual(target.inventory(self.op), {ep_uid})
        del labels["endpoints.kubernetes.io/managed-by"]
        with self.assertRaisesRegex(lab.Blocked, "Unfamiliar endpoints/report-api"):
            target.inventory(self.op)
