"""Control-plane fixtures only. No kubectl, kubeconfig or cluster access."""
from copy import deepcopy
from types import SimpleNamespace
import sys
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from cka_lab_common import Blocked
from cka_mock_fixture import fixtures
from cka_mock_terminal import FormBPilot
from cloudforge.mock_exam import B_TICKETS, FORM_B_REVISION, finish


def owner(obj):
    return [{"kind": obj["kind"], "uid": obj["metadata"]["uid"], "controller": True}]


def cluster():
    pilot = object.__new__(FormBPilot)
    pilot.identity = Mock()
    pilot.namespace = "disposable"
    docs = fixtures(pilot.namespace, "", FORM_B_REVISION)
    roots = {}
    sets, pods, slices = [], [], []
    for doc in docs:
        doc["metadata"].update(uid=str(uuid4()), generation=1)
        name = doc["metadata"]["name"]
        roots[doc["kind"] + "/" + name] = doc
        if doc["kind"] != "Deployment":
            continue
        rs = {"kind": "ReplicaSet", "metadata": {"uid": str(uuid4()), "ownerReferences": owner(doc)}}
        pod = {"kind": "Pod", "metadata": {"uid": str(uuid4()), "name": name, "ownerReferences": owner(rs)},
               "spec": deepcopy(doc["spec"]["template"]["spec"])}
        sets.append(rs)
        pods.append(pod)
        doc["status"] = {"observedGeneration": 1, "availableReplicas": 1, "replicas": 1, "updatedReplicas": 1}
        if name == "dispatch-worker":
            doc["status"]["availableReplicas"] = 0
            pod["status"] = {"conditions": [{"type": "PodScheduled", "status": "False", "reason": "Unschedulable"}]}
        else:
            pod["status"] = {"conditions": [{"type": "Ready", "status": "True"}]}
    lists = {"replicasets": sets, "pods": pods, "endpointslices.discovery.k8s.io": slices}
    pilot.get = lambda kind, **kwargs: {"items": lists[kind]}
    pilot.bound = roots.get
    return pilot, roots, {p["metadata"]["name"]: p for p in pods}, slices


def add_ready_talkback_endpoint(roots, pods, slices):
    pod = pods["talkback-server"]
    pod["spec"]["containers"][0]["ports"][0]["name"] = "talkback"
    slices.append({"metadata": {"ownerReferences": owner(roots["Service/talkback"])},
                   "ports": [{"port": 8080, "protocol": "TCP"}],
                   "endpoints": [{"conditions": {"ready": True}, "targetRef": {"uid": pod["metadata"]["uid"]}}]})


class FormBTests(unittest.TestCase):
    def test_separate_roots_and_bounded_grants(self):
        pilot, roots, _, _ = cluster()
        pilot.baseline()
        assert all(passed is False for passed, _ in pilot.observations().values())
        writes = [r for r in roots["Role/desk-operator"]["rules"] if "patch" in r["verbs"]]
        assert {r["resourceNames"][0] for r in writes} == {"continuity", "handoff", "dispatch-worker", "talkback-server"}
        assert all(r["resources"] == ["deployments"] and r["verbs"] == ["get", "patch", "update"] for r in writes)
        assert roots["ResourceQuota/desk-limits"]["spec"]["hard"]["persistentvolumeclaims"] == "0"
        assert not any(key.startswith("PersistentVolumeClaim/") for key in roots)

    def test_talkback_points_require_template_pod_and_endpoint_agreement(self):
        pilot, roots, pods, slices = cluster()
        add_ready_talkback_endpoint(roots, pods, slices)
        template = roots["Deployment/talkback-server"]["spec"]["template"]["spec"]
        port = template["containers"][0]["ports"][0]

        def grade():
            attempt = SimpleNamespace(fixture_revision=FORM_B_REVISION, deadline_at=2800, journal={}, result=None)
            result = finish(attempt, pilot.observations(), 1000)
            finding = next(f for f in result["findings"] if f["task"] == "talkback")
            return finding["points"], finding["status"]

        self.assertEqual(port["name"], "legacy")
        self.assertEqual(grade(), (0, "unmet"))
        port["name"] = "talkback"
        self.assertEqual(grade(), (25, "passed"))
        slices[0]["metadata"]["ownerReferences"][0]["uid"] = str(uuid4())
        self.assertEqual(grade(), (0, "unavailable"))

    def test_each_ticket_requires_its_own_live_evidence(self):
        pilot, roots, pods, slices = cluster()
        continuity = roots["Deployment/continuity"]
        continuity["spec"]["strategy"] = {"type": "RollingUpdate", "rollingUpdate": {"maxUnavailable": 0, "maxSurge": 1}}
        roots["Deployment/talkback-server"]["spec"]["template"]["spec"]["containers"][0]["ports"][0]["name"] = "talkback"
        add_ready_talkback_endpoint(roots, pods, slices)
        handoff = roots["Deployment/handoff"]["spec"]["template"]["spec"]
        handoff["containers"][1]["volumeMounts"][0]["name"] = "writer-scratch"
        pods["handoff"]["spec"] = deepcopy(handoff)
        deploy = roots["Deployment/dispatch-worker"]
        del deploy["spec"]["template"]["spec"]["nodeSelector"]
        deploy["status"]["availableReplicas"] = 1
        pods["dispatch-worker"].update(spec={"nodeName": "disposable"},
                                       status={"conditions": [{"type": key, "status": "True"} for key in ("PodScheduled", "Ready")]})
        assert {key: passed for key, (passed, _) in pilot.observations().items()} == {t.id: True for t in B_TICKETS}

        pods["handoff"]["spec"]["containers"][1]["volumeMounts"][0]["readOnly"] = False
        slices[0]["metadata"]["ownerReferences"][0]["uid"] = str(uuid4())
        assert {key: passed for key, (passed, _) in pilot.observations().items()} == {
            "changeover": True, "talkback": None, "handoff": False, "dispatch": True}
        continuity["status"]["observedGeneration"] = 0
        assert not pilot.changeover()[0]
        deploy["spec"]["template"]["spec"]["nodeName"] = "disposable"
        assert not pilot.dispatch()[0]

    def test_cleanup_uses_only_journaled_roots_and_refuses_a_replacement(self):
        pilot, roots, _, _ = cluster()
        pilot.log = {"intents": dict.fromkeys(roots, "owned"), "roots": {k: v["metadata"]["uid"] for k, v in roots.items()}}
        pilot.run_id = str(uuid4())
        pilot.engine = Mock()
        pilot.check_cluster = Mock()
        pilot.bound = FormBPilot.bound.__get__(pilot)
        pilot.get = lambda kind, name, **kwargs: {"metadata": {"name": name}} if kind == "namespace" else roots.get(kind + "/" + name)
        removed = []
        def delete(key, found):
            removed.append(key)
            roots.pop(key)
        pilot.delete_owned = delete
        pilot.fixture = dict(roots)
        original = roots["Deployment/handoff"]["metadata"]["uid"]
        roots["Deployment/handoff"]["metadata"]["uid"] = str(uuid4())
        with self.assertRaises(Blocked):
            pilot.cleanup()
        assert "Deployment/handoff" not in removed
        roots["Deployment/handoff"]["metadata"]["uid"] = original
        unrelated = {"metadata": {"uid": str(uuid4())}}
        roots["ConfigMap/witness"] = unrelated
        row = SimpleNamespace(cleaned_at=None)
        with patch("cka_mock_terminal.write_session") as session:
            session.return_value.__enter__.return_value.get.return_value = row
            pilot.cleanup()
        assert row.cleaned_at and roots == {"ConfigMap/witness": unrelated}
        assert len(removed) == len(set(removed)) == len(pilot.fixture)
