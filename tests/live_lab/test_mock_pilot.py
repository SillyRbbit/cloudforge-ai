"""Offline checks of the mock's evidence and terminal grants."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from cka_lab_common import Blocked
from cka_mock_fixture import archive_mount, available, fixtures
from cka_mock_terminal import Pilot


class MockPilotTests(unittest.TestCase):
    def setUp(self):
        self.docs = {doc["kind"] + "/" + doc["metadata"]["name"]: doc for doc in fixtures("ns-test", "approved")}
        self.pilot = object.__new__(Pilot)
        self.pilot.log = {}
        self.pilot.fixture = self.docs

    def test_learner_writes_only_named_task_resources(self):
        role = self.docs["Role/desk-operator"]
        writes = [r for r in role["rules"] if set(r["verbs"]) - {"get", "list", "watch"}]
        self.assertEqual([(r["resources"], r["resourceNames"]) for r in writes], [
            (["deployments/scale"], ["mixing-desk"]), (["deployments"], ["take-reader"]),
            (["pods"], ["cue-receiver"]), (["configmaps"], ["meter-settings"])])
        self.assertEqual(self.docs["RoleBinding/desk-operator"]["subjects"][0]["namespace"], "ns-test")
        for r in role["rules"]:
            self.assertFalse({"secrets", "roles", "rolebindings", "pods/exec", "*"} & set(r["resources"]))

    def test_archive_must_be_mounted_by_reader_without_subpath(self):
        spec = deepcopy(self.docs["Deployment/take-reader"]["spec"]["template"]["spec"])
        self.assertFalse(archive_mount(spec))
        spec["volumes"] = [{"name": "archive", "persistentVolumeClaim": {"claimName": "marker-claim"}}]
        self.assertTrue(archive_mount(spec))
        spec["containers"][0]["volumeMounts"][0]["subPath"] = "other"
        self.assertFalse(archive_mount(spec))

    def test_scale_requires_current_generation_and_available_replicas(self):
        deploy = {"metadata": {"generation": 2}, "spec": {"replicas": 2},
                  "status": {"observedGeneration": 1, "replicas": 2, "updatedReplicas": 2, "availableReplicas": 2}}
        self.assertFalse(available(deploy, 2))
        deploy["status"]["observedGeneration"] = 2
        self.assertTrue(available(deploy, 2))
        deploy["status"]["availableReplicas"] = 1
        self.assertFalse(available(deploy, 2))

    def test_replacement_is_preserved_on_cleanup(self):
        key = "ConfigMap/meter-settings"
        self.pilot.namespace = "ns-test"
        self.pilot.log = {"roots": {key: str(uuid4())}}
        self.pilot.identity = Mock()
        self.pilot.get = Mock(return_value={"metadata": {"uid": str(uuid4())}})
        self.pilot.delete_owned = Mock()
        with self.assertRaises(Blocked):
            self.pilot.remove(key)
        self.pilot.delete_owned.assert_not_called()

    def test_interrupted_observation_never_finishes(self):
        self.pilot.identity = Mock()
        self.pilot.save = Mock()
        self.pilot.remove = Mock()
        self.pilot.observations = Mock(side_effect=Blocked("unavailable"))
        with self.assertRaisesRegex(Blocked, "unavailable"):
            self.pilot.submit()
        self.pilot.save.assert_called_once_with(sealed=True)

    def test_routing_requires_owned_endpoint_and_the_real_http_body(self):
        from types import SimpleNamespace
        pilot = self.pilot
        pilot.identity = Mock()
        pilot.backing = Mock()
        pilot.namespace = "test"
        roots = self.docs
        for doc in roots.values():
            doc["metadata"].update(uid=str(uuid4()), generation=1)
        receiver = roots["Pod/cue-receiver"]
        receiver["metadata"]["labels"]["cue"] = "on-air"
        condition = {"conditions": [{"type": "Ready", "status": "True"}]}
        receiver["status"] = condition
        roots["Pod/archive-binder"]["status"] = condition
        cue = roots["Service/cue"]
        cue["spec"].update(type="ClusterIP", clusterIP="10.0.0.8")
        cue["spec"]["ports"][0]["protocol"] = "TCP"
        slice_ = {"metadata": {"ownerReferences": [{"kind": "Service", "uid": cue["metadata"]["uid"], "controller": True}]},
                  "ports": [{"port": 8080, "protocol": "TCP"}], "endpoints": [{"conditions": {"ready": True},
                  "targetRef": {"uid": receiver["metadata"]["uid"]}}]}
        pilot.bound = roots.get
        pilot.get = lambda resource, **kwargs: {"items": [slice_] if resource.startswith("endpointslices") else []}
        pilot.cli = Mock(return_value=SimpleNamespace(returncode=0, stdout=b"cue accepted\n", stderr=b""))
        self.assertTrue(pilot.observations()["route"][0])
        pilot.cli.return_value.stdout = b"other\n"
        self.assertFalse(pilot.observations()["route"][0])
        pilot.cli.return_value = SimpleNamespace(returncode=1, stdout=b"", stderr=b"API unavailable")
        with self.assertRaisesRegex(Blocked, "unavailable"):
            pilot.observations()
        del receiver["metadata"]["labels"]
        pilot.cli.reset_mock()
        self.assertFalse(pilot.observations()["route"][0])
        pilot.cli.assert_not_called()
