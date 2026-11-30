"""Offline checks of the mock's evidence and terminal grants."""
import base64
import json
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from cka_lab_common import Blocked
from cka_mock_fixture import archive_mount, available, fixtures
from cka_mock_terminal import Pilot, token_for_deadline
from cloudforge.mock_exam import REVISION


class MockPilotTests(unittest.TestCase):
    def setUp(self):
        self.docs = {doc["kind"] + "/" + doc["metadata"]["name"]: doc for doc in fixtures("ns-test", "approved", REVISION)}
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
        roots["Pod/cue-probe"]["status"] = condition
        cue = roots["Service/cue"]
        cue["spec"].update(type="ClusterIP", clusterIP="10.0.0.8")
        cue["spec"]["ports"][0]["protocol"] = "TCP"
        slice_ = {"metadata": {"ownerReferences": [{"kind": "Service", "uid": cue["metadata"]["uid"], "controller": True}]},
                  "ports": [{"port": 8080, "protocol": "TCP"}], "endpoints": [{"conditions": {"ready": True},
                  "targetRef": {"uid": receiver["metadata"]["uid"]}}]}
        pilot.bound = roots.get
        pilot.get = lambda resource, **kwargs: {"items": [slice_] if resource.startswith("endpointslices") else []}
        pilot.cli = Mock(return_value=SimpleNamespace(returncode=0, stdout=b"cue accepted\n", stderr=b""))
        pilot.backing.side_effect = Blocked("unavailable")
        observations = pilot.observations()
        self.assertTrue(observations["route"][0])
        self.assertIsNone(observations["archive"][0])
        self.assertEqual(pilot.cli.call_args.args[:4], ("exec", "cue-probe", "-c", "probe"))
        self.assertNotIn("volumes", roots["Pod/cue-probe"]["spec"])
        self.assertNotIn("cue-probe", {doc["metadata"]["name"] for doc in fixtures("ns-test", "approved", 1)})
        pilot.cli.return_value.stdout = b"other\n"
        self.assertFalse(pilot.observations()["route"][0])
        pilot.cli.return_value = SimpleNamespace(returncode=1, stdout=b"", stderr=b"API unavailable")
        self.assertIsNone(pilot.observations()["route"][0])
        del receiver["metadata"]["labels"]
        pilot.cli.reset_mock()
        self.assertFalse(pilot.observations()["route"][0])
        pilot.cli.assert_not_called()


    def test_refuses_to_issue_a_new_credential_late_in_the_exam(self):
        self.pilot.identity = Mock()
        self.pilot.bound = self.docs.get
        self.pilot.context = "approved"
        self.pilot.invoke = Mock(return_value=SimpleNamespace(stdout="test-ca"))
        self.pilot.cli = Mock()
        with patch("cka_mock_terminal.time.time", return_value=1000):
            with self.assertRaisesRegex(Blocked, "Too little time"):
                self.pilot.access(None, deadline=1650)
        self.pilot.cli.assert_not_called()

    def test_issued_credential_must_expire_by_the_deadline_with_authentication_leeway(self):
        def token(issued, expires):
            payload = base64.urlsafe_b64encode(json.dumps({"iat": issued, "exp": expires}).encode()).decode().rstrip("=")
            return f"header.{payload}.signature"

        good = token(1000, 1737)
        self.assertEqual(token_for_deadline(good, 1000, 1002, 1800), good)
        for unfit in (token(1000, 1738), token(1000, 1800), token(998 - 1, 1737),
                      token(1000, 999), token(1000, "1730"), "malformed"):
            with self.subTest(unfit=unfit), self.assertRaises(Blocked):
                token_for_deadline(unfit, 1000, 1002, 1800)
