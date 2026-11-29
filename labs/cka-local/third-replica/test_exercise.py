import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from exercise import FIXTURES, confirms_recovery, grade, incident, owned_pods


def packet(key):
    return json.loads((FIXTURES / f"{key}-v1.json").read_text())


SUBMIT = {
    "a": ["assess", "reconcile", "manager", "manager", "creation"],
    "b": ["assess", "bind", "scheduler", "scheduler", "assignment"],
}


def play(*steps):
    script = Path(__file__).resolve().with_name("exercise.py")
    with tempfile.TemporaryDirectory() as work:
        result = subprocess.run([sys.executable, "-IB", str(script)], cwd=work, timeout=5,
                                input="\n".join(steps) + "\n", text=True, capture_output=True, check=True)
    return result.stdout


class PacketReview(unittest.TestCase):
    def test_shared_ticket_and_scale_only(self):
        self.assertEqual(packet("a")["ticket"], packet("b")["ticket"])
        for key in SUBMIT:
            case = packet(key)
            before = case["scale"]["before"]
            update, readback = case["scale"]["update"], case["scale"]["readback"]
            self.assertEqual(case["revision"], 1)
            self.assertEqual(before["desiredReplicas"], 2)
            self.assertEqual((update["httpStatus"], readback["replicas"]), (200, 3))
            self.assertLess(before["at"], update["at"])
            self.assertLess(update["at"], readback["at"])
            _, rs, pods = incident(case)
            self.assertEqual(before["ownedReplicaSetUID"], rs["uid"])
            self.assertEqual(case["deployment"]["record"]["uid"], readback["deploymentUID"])
            self.assertEqual(before["uid"], readback["deploymentUID"])
            self.assertEqual({before["templateRevision"], readback["templateRevision"], rs["templateRevision"]}, {"b7f4"})
            self.assertEqual({p["uid"] for p in pods if p["ready"]}, set(before["readyPodUIDs"]))
            self.assertEqual(len(case["replicas"]["records"]), 1)
            self.assertEqual(len({case[c]["at"] for c in ("deployment","replicas","pods","scheduling","host")}), 1)
            self.assertLess(readback["at"], case["host"]["at"])
            self.assertTrue(confirms_recovery(case))

    def test_cases_have_one_fault_and_different_breakpoints(self):
        for key, expected, stopped, count in [("a","reconcile","kube-controller-manager",2),
                                              ("b","bind","kube-scheduler",3)]:
            case = packet(key)
            stage, rs, pods = incident(case)
            self.assertEqual((stage,rs["desiredReplicas"],len(pods)), (expected,count,count))
            self.assertEqual(case["deployment"]["record"]["observedGeneration"], 7 if key == "a" else 8)
            host = case["host"]
            self.assertEqual(host["node"], "cp-1")
            self.assertEqual(len(host["records"]), 2)
            off, = [r for r in host["records"] if r["state"] == "stopped"]
            self.assertEqual(off["component"], stopped)
            self.assertLess(off["since"], case["scale"]["update"]["at"])
            self.assertEqual(len([r for r in host["records"] if r["health"] == "healthy"]), 1)
            self.assertEqual(sum(not p["nodeName"] for p in pods), count-2)
            scheduling = case["scheduling"]
            self.assertLess(scheduling["archivedEvent"]["at"], case["scale"]["update"]["at"])
            self.assertNotIn(scheduling["archivedEvent"]["regardingUID"], {p["uid"] for p in pods})
            node = scheduling["node"]
            self.assertTrue(node["ready"] and not node["unschedulable"] and not node["taints"])
            self.assertGreater(int(node["uncommittedCPU"][:-1]), int(scheduling["podRequest"]["cpu"][:-1]))
            self.assertGreater(int(node["uncommittedMemory"][:-2]), int(scheduling["podRequest"]["memory"][:-2]))
            self.assertGreater(node["remainingPodSlots"], 0)

    def test_recovery_chain_requires_both_owners_and_three_ready(self):
        for key in SUBMIT:
            for change in ("wrong deployment", "wrong rs", "decoy", "duplicate", "not ready", "template"):
                with self.subTest(key=key,change=change):
                    case = packet(key)
                    after = case["followUp"]
                    third = after["pods"][-1]
                    if change == "wrong deployment":
                        after["replicaSet"]["ownerUID"] = "another-deployment"
                    elif change == "wrong rs":
                        third["ownerUID"] = "another-replicaset"
                    elif change == "decoy":
                        after["pods"].pop()
                        self.assertEqual(len([p for p in after["pods"] if p["ready"]]), 3)
                    elif change == "duplicate":
                        third["uid"] = after["pods"][0]["uid"]
                    elif change == "template":
                        after["deployment"]["templateRevision"] = "different"
                    else:
                        third["ready"] = False
                    self.assertFalse(confirms_recovery(case))

    def test_creation_needs_scale_and_creation_in_order(self):
        for field in ("time", "scale", "owner", "pod"):
            case = packet("a")
            scale, create = case["followUp"]["timeline"]
            if field == "time":
                create["at"] = case["scale"]["before"]["at"]
            elif field == "scale":
                scale["desired"] = 2
            elif field == "owner":
                create["replicaSetUID"] = "foreign"
            else:
                create["podUID"] = "foreign"
            self.assertFalse(confirms_recovery(case))

    def test_assignment_needs_original_pending_uid_and_matching_binding(self):
        case = packet("b")
        pending = next(p for p in incident(case)[2] if not p["nodeName"])
        later = case["followUp"]
        third = next(p for p in owned_pods(later["pods"],later["replicaSet"]) if p["uid"] == pending["uid"])
        self.assertEqual(third["createdAt"], pending["createdAt"])
        self.assertEqual(third["nodeName"], later["timeline"][0]["nodeName"])
        for field in ("uid", "nodeName"):
            changed = copy.deepcopy(case)
            changed["followUp"]["pods"][-1][field] = "replacement"
            self.assertFalse(confirms_recovery(changed))


class LearnerFlow(unittest.TestCase):
    def test_both_paths_and_repeated_cards(self):
        for key, steps in SUBMIT.items():
            out = play(key, "scheduling","pods","replicas","host","scale","deployment","pods",*steps)
            self.assertEqual(out.count("[snapshot exercise] Pod identities,"), 2)
            self.assertIn("First missing change — correct", out)
            self.assertIn("Decisive observation — correct", out)
            self.assertIn("Smallest recovery — correct", out)
            self.assertIn("Counterfactual: a fresh FailedScheduling", out)
            self.assertIn("Workload recovery verified.", out)
            self.assertIn("Application success requires a request", out)

    def test_swapped_repairs_and_stages_score_independently(self):
        for key, other in [("a","b"),("b","a")]:
            _, stage, evidence, repair, _ = SUBMIT[key]
            for wrong_stage in [SUBMIT[other][1], "start"]:
                grades = grade(packet(key), {"host"}, wrong_stage, evidence, repair)
                self.assertEqual([g[1] for g in grades],[False, True, True])
            out = play(key, "host", "assess", stage, evidence, SUBMIT[other][3], "q")
            self.assertIn("First missing change — correct", out)
            self.assertIn("Smallest recovery — revisit", out)
            self.assertNotIn("Synthetic follow-up", out)

    def test_ambiguous_or_historical_evidence(self):
        for weak in ("accepted","count","empty","archived","manager"):
            out = play("b", "host","assess","bind",weak,"scheduler","q")
            self.assertIn("Decisive observation — revisit", out)
            self.assertIn("Smallest recovery — correct", out)
            self.assertNotIn("Synthetic follow-up", out)

    def test_inspect_host_and_retry(self):
        steps = SUBMIT["a"]
        out = play("a","scale",*steps[:-1],"host",*steps)
        self.assertIn("Open the host card",out)
        self.assertIn("Workload recovery verified",out)

    def test_reveal_requires_case_specific_proof(self):
        for key, other in [("a","b"),("b","a")]:
            for weak in ("event", "label", SUBMIT[other][-1]):
                out = play(key,"host",*SUBMIT[key][:-1],weak,"q")
                self.assertIn("Revisit the proof",out)
                self.assertNotIn("Synthetic follow-up",out)
                self.assertNotIn("Workload recovery verified",out)


if __name__ == "__main__":
    unittest.main()
