"""Bounded terminal practical commands. Live outcomes are recorded separately."""
import argparse
from copy import deepcopy
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from test_terminal import lab, RUN
import cka_practical as practical
from cka_storage_lab import CLAIM, PVC, READER, WRITER


def pod(name, labels, ip):
    return {"metadata": {"name": name, "labels": labels, "uid": str(uuid4())},
            "status": {"conditions": [{"type": "Ready", "status": "True"}], "podIP": ip}}


class PracticalTerminalTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        config = Path(folder) / "config"
        config.touch()
        self.enterContext(patch.dict(os.environ, {"KUBECONFIG": str(config), "LAB_CONTEXT": "local",
            "LAB_API_ENDPOINT": "https://127.0.0.1:6443", "LAB_CLUSTER_UID": str(uuid4()),
            "LAB_WITNESS_NAMESPACE": "witness"}, clear=False))
        self.op = SimpleNamespace(run={"id": RUN, "namespace": lab.managed_namespace(RUN),
                                      "practical": {"variant": "harbor"}}, preparation={})
        self.target = lab.PracticalTargetV1(self.op)

    def test_distinct_initial_faults_and_equivalent_available_labels(self):
        harbor = self.target.fixture
        self.op.run["practical"]["variant"] = "orchard"
        orchard = lab.PracticalTargetV1(self.op).fixture
        def selected_by(service, pod_key, fixture):
            return lab.contains(fixture[pod_key]["metadata"]["labels"], service["spec"]["selector"])
        self.assertFalse(selected_by(harbor[practical.SERVICE], "Pod/worker", harbor))
        self.assertTrue(selected_by(orchard[practical.SERVICE], "Pod/worker", orchard))
        for variant in (harbor, orchard):
            self.assertGreaterEqual(len(variant[practical.DEPLOYMENT]["spec"]["selector"]["matchLabels"]), 2)
            self.assertGreaterEqual(len(variant["Pod/client"]["metadata"]["labels"]), 2)
        self.assertNotEqual(harbor[practical.POLICY]["spec"]["ingress"], orchard[practical.POLICY]["spec"]["ingress"])
        self.assertEqual(orchard[practical.POLICY]["spec"]["ingress"][0]["from"], [{"podSelector": {}}])
        self.assertEqual(self.target.witness_policy["ingress"][0]["from"][0]["podSelector"]["matchLabels"], {"role": "client"})

    def test_response_values_only_form_narrow_guarded_patches(self):
        for bad in ("tier=x,tier=y", "app!=backend", "field=x;kubectl", "reserved/key=value", "", "a=1,b=2,c=3,d=4,e=5"):
            with self.subTest(bad=bad), self.assertRaises(argparse.ArgumentTypeError):
                practical.selector(bad)
        fields = practical.selector("component=cargo-api,pool=berth")
        live = deepcopy(self.target.fixture[practical.SERVICE])
        live["metadata"].update(uid=RUN, resourceVersion="23")
        self.target.before_write = Mock()
        self.target.owned = Mock(return_value=live)
        self.target.cli = Mock()
        self.target.patch_selector(self.op, practical.SERVICE, fields)
        self.target.before_write.assert_called_once()
        args = self.target.cli.call_args.args
        self.assertEqual(args[:5], ("patch", "Service", "report-api", "--type=json", "-p"))
        changes = lab.json.loads(args[5])
        self.assertEqual([c["value"] for c in changes[:2]], [RUN, "23"])
        self.assertEqual(changes[3], {"op": "replace", "path": "/spec/selector", "value": fields})

    def test_expiry_prevents_patch_after_target_check(self):
        live = SimpleNamespace(stage="submit", assert_open=Mock(side_effect=RuntimeError("expired")))
        self.target.op = live
        self.target.cli = Mock()
        with patch.object(lab.Target, "before_write"), self.assertRaisesRegex(RuntimeError, "expired"):
            self.target.patch_selector(live, practical.SERVICE, {"a": "b"})
        self.target.cli.assert_not_called()

    def test_worker_probes_use_both_api_pod_ips_even_when_service_is_dead(self):
        t = self.target
        replicas = [pod("api-a", {"pool": "berth"}, "10.0.0.10"), pod("api-b", {"pool": "berth"}, "10.0.0.11")]
        objects = {practical.SERVICE: t.fixture[practical.SERVICE], practical.POLICY: t.fixture[practical.POLICY],
                   "Pod/client": pod("client", {"identity": "dispatch"}, "10.0.0.12"),
                   "Pod/worker": pod("worker", t.fixture["Pod/worker"]["metadata"]["labels"], "10.0.0.13")}
        t.owned = lambda op, key: objects[key]
        t.get = lambda *args, **kw: {"items": replicas + [objects["Pod/client"], objects["Pod/worker"]]}
        t.api_pods = lambda: replicas
        t.endpoints = lambda ns, service: {}
        t.check_service_dns = Mock()
        t.fetch = Mock(side_effect=lambda name, container, dest: name.startswith("api-") or name == "worker")
        evidence = t.connectivity(self.op)
        self.assertFalse(evidence["client_access"])
        self.assertEqual(evidence["ready_endpoints"], 0)
        self.assertEqual(evidence["api_listeners_verified"], 2)
        self.assertFalse(evidence["worker_denied"])
        self.assertEqual(evidence["worker_denied_count"], 0)
        for ip in ("10.0.0.10", "10.0.0.11"):
            t.fetch.assert_any_call("worker", "shell", "http://" + ip + ":8080/")
        # A correctly denied worker can earn independent credit even if the Service still has no endpoints.
        objects[practical.POLICY]["spec"]["ingress"][0]["from"][0]["podSelector"]["matchLabels"] = {"identity": "dispatch"}
        t.fetch.side_effect = lambda name, container, dest: name.startswith("api-") or (name == "client" and dest != "http://report-api/")
        repaired = t.connectivity(self.op)
        self.assertEqual(repaired["worker_denied_count"], 2)
        self.assertTrue(repaired["worker_denied"])
        self.assertFalse(repaired["client_access"])

    def test_transport_checks_own_image_and_exact_bytes(self):
        t = self.target
        t.cli = Mock(return_value=SimpleNamespace(returncode=0, stdout=b"summary\r\n"))
        with self.assertRaises(lab.Blocked):
            t.fetch("client", "shell", "http://report-api/")
        t.cli.return_value = SimpleNamespace(returncode=1, stdout=b"", stderr=b"exec lost")
        with self.assertRaisesRegex(lab.Blocked, "transport outcome"):
            t.fetch("client", "shell", "http://report-api/")
        t.cli.return_value = SimpleNamespace(returncode=0, stdout=b"summary\n")
        self.assertTrue(t.fetch("client", "shell", "http://report-api/"))

    def test_wrong_pod_or_unknown_mount_does_not_withdraw_any_resource(self):
        t = self.target
        t.binding = Mock(return_value={})
        writer = pod("marker-writer", {}, "10.0.0.5")
        t.owned = lambda op, key, **kw: writer if key == WRITER else None
        t.withdraw = Mock()
        t.ensure_created = Mock()
        for pod_name, mount in (("worker", CLAIM), ("marker-writer", "another-claim"), (None, None)):
            self.assertEqual(t.replacement(self.op, pod_name, mount), {"marker_recovered": False})
        t.withdraw.assert_not_called()
        t.ensure_created.assert_not_called()

    def test_emptydir_readback_records_observed_absence_and_actual_replacement_uid(self):
        t = self.target
        scratch = pod("marker-scratch", {}, "10.0.0.5")
        scratch["spec"] = deepcopy(t.fixture[practical.SCRATCH]["spec"])
        t.binding = Mock(return_value={})
        t.owned = lambda op, key, **kw: scratch if key == practical.SCRATCH else None
        t.ensure_created = Mock()
        root = "/var/lib/kubelet/pods/" + lab.uid(scratch) + "/volumes/kubernetes.io~empty-dir/exercise"
        def exec_result(*args, **kwargs):
            if args[-1] == "/proc/self/mountinfo":
                return SimpleNamespace(stdout=f"23 21 8:1 {root} /exercise ro,relatime - ext4 /dev/vda rw\n")
            return SimpleNamespace(returncode=0)
        t.cli = Mock(side_effect=exec_result)
        evidence = t.replacement(self.op, "marker-writer", "pod-local")
        self.assertEqual(evidence, {"marker_recovered": False, "writer_removed": True, "replacement_mount": "emptyDir",
                                    "replacement_uid": lab.uid(scratch), "marker_present": False})
        t.ensure_created.assert_called_once_with(self.op, practical.SCRATCH)
        self.assertEqual(t.cli.call_args.args[0:4], ("exec", "marker-scratch", "-c", "consumer"))

        root = "/var/lib/kubelet/pods/someone-else/volumes/kubernetes.io~empty-dir/exercise"
        with self.assertRaisesRegex(lab.Blocked, "own emptyDir"):
            t.replacement(self.op, "marker-writer", "pod-local")
