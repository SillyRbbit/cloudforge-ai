import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from exercise import FIXTURES, confirmed, grade


def packet(key):
    return json.loads((FIXTURES / f"{key}-v1.json").read_text())


# These transcripts are independent of each fixture's scoring key.
PATHS = {
    "a": ["pod", "events", "runtime", "kubelet", "assess", "dial", "cri", "K1 R1", "sandbox"],
    "b": ["network", "events", "runtime", "assess", "allocate", "cni", "E2 R1 N1", "address"],
    "c": ["registration", "storage", "events", "assess", "mount", "csi", "E2 V2 D1", "mounted"],
}


def play(key, *steps):
    script = Path(__file__).with_name("exercise.py").resolve()
    with tempfile.TemporaryDirectory() as work:
        run = subprocess.run([sys.executable, "-IB", str(script)], cwd=work, timeout=5, check=True,
                             text=True, capture_output=True, input="\n".join([key, *steps]) + "\n")
    return run.stdout


class PacketReview(unittest.TestCase):
    def test_ticket_identity_and_timeline(self):
        for k in PATHS:
            case = packet(k)
            self.assertEqual(case["ticket"], "The inventory Pod was assigned to worker-1, but its application container has not started.")
            self.assertEqual(case["revision"], 1)
            cards = case["cards"]
            pod, = cards["pod"]
            stale, scheduled, error = cards["events"]
            self.assertEqual(pod["nodeName"], "worker-1")
            self.assertFalse(pod["started"])
            self.assertEqual(scheduled["reason"], "Scheduled")
            self.assertEqual(stale["name"], pod["name"])
            self.assertNotEqual(stale["podUID"], pod["uid"])
            self.assertLess(stale["at"], scheduled["at"])
            self.assertLess(scheduled["at"], error["at"])
            self.assertEqual(scheduled["podUID"], pod["uid"])
            self.assertEqual(error["node"], pod["nodeName"])
            self.assertEqual(case["scope"]["podUID"], pod["uid"])
            for group in cards.values():
                for record in group:
                    self.assertTrue(record["at"].endswith("Z"))
                    if "attempt" in record:
                        self.assertEqual({key: record[key] for key in case["scope"]}, case["scope"])
            ids = [r["id"] for rows in cards.values() for r in rows]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertTrue(confirmed(case))

    def test_cri_dial_precedes_delivery(self):
        cards = packet("a")["cards"]
        dial, = cards["kubelet"]
        service, trace = cards["runtime"]
        self.assertEqual(dial["configuredEndpoint"], service["serves"])
        self.assertEqual(service["node"], dial["node"])
        self.assertEqual(service["state"], "stopped")
        self.assertLess(service["since"], dial["at"])
        self.assertIn("before RPC delivery", dial["result"])
        self.assertEqual(trace["successfulSandboxCreations"], 0)
        self.assertEqual(cards["network"][0]["addCallsRecorded"], 0)

    def test_cni_nested_failure_correlates_in_time(self):
        cards = packet("b")["cards"]
        accepted, = cards["runtime"]
        allocation, = cards["network"]
        outer = cards["events"][-1]
        self.assertEqual(accepted["result"], "accepted")
        self.assertEqual(accepted["sandboxID"], allocation["sandboxID"])
        self.assertIn(allocation["sandboxID"], outer["message"])
        self.assertEqual(allocation["allocatableAddressesFree"], 0)
        self.assertLess(accepted["at"], allocation["at"])
        self.assertLess(allocation["at"], outer["at"])
        self.assertEqual(cards["kubelet"][0]["sandboxID"], allocation["sandboxID"])

    def test_csi_mount_requires_assigned_node_driver(self):
        cards = packet("c")["cards"]
        claim, pv = cards["storage"]
        self.assertEqual(claim["phase"], "Bound")
        self.assertEqual(claim["volumeName"], pv["volume"])
        self.assertEqual(claim["uid"], pv["claimRefUID"])
        self.assertIn(pv["volume"], cards["events"][-1]["message"])
        self.assertEqual(cards["events"][-1]["reason"], "FailedMount")
        target, other = cards["registration"]
        self.assertEqual(target["node"], cards["pod"][0]["nodeName"])
        self.assertNotIn(pv["driver"], target["drivers"])
        self.assertEqual(other["node"], "worker-2")
        self.assertIn(pv["driver"], other["drivers"])

    def test_retry_checks_identity_time_and_operation(self):
        for key, fields in {"a":{"endpoint":"other","sandboxID":"old"},
                            "b":{"pool":"192.0.2.0/28","podIP":"192.0.2.3","sandboxID":"old"},
                            "c":{"driver":"other","volumeHandle":"other","target":"staging"}}.items():
            case = packet(key)
            for field, value in {**fields, "podUID":"previous", "node":"worker-2", "operation":"Other",
                                 "attempt":case["scope"]["attempt"], "at":case["cards"]["pod"][0]["at"],
                                 "result":"failed"}.items():
                with self.subTest(key=key,field=field):
                    changed = copy.deepcopy(case)
                    changed["followUp"][0][field] = value
                    self.assertFalse(confirmed(changed))
            for field, value in {"podUID":"previous", "attempt":"unrelated", "container":"sidecar",
                                 "at":case["followUp"][0]["at"], "result":"pending"}.items():
                changed = copy.deepcopy(case)
                changed["followUp"][1][field] = value
                self.assertFalse(confirmed(changed))
            case["followUp"].pop()
            self.assertFalse(confirmed(case))


class LearnerFlow(unittest.TestCase):
    def test_three_valid_paths(self):
        for case, steps in PATHS.items():
            out = play(case,*steps)
            for label in ("Failed operation","Responsible interface","Cited records"):
                self.assertIn(f"[snapshot exercise] {label} — correct.", out)
            self.assertIn("Startup verified in the snapshot", out)
            self.assertIn("later Ready condition", out)
            self.assertIn("application request", out)

    def test_insufficient_evidence_then_choose_next_card(self):
        for case, steps in PATHS.items():
            out = play(case,"pod","assess","unknown","kubelet",*steps)
            self.assertLess(out.index("Diagnosis deferred"), out.index("[snapshot exercise] Kubelet operation records"))
            self.assertIn("Startup verified", out)

    def test_scheduler_and_runtime_wrapper_independent_scores(self):
        case = packet("b")
        seen = {"E2","R1","N1","K1"}
        for op, interface, refs, expected in [
                ("schedule","scheduler",["E2","R1","N1"],[False,False,True]),
                ("dial","cri",["E2"],[False,False,False]),
                ("allocate","cri",["E2","R1","N1"],[True,False,True]),
                ("allocate","cni",["K1","N1","R1"],[True,True,True])]:
            self.assertEqual([row[1] for row in grade(case,op,interface,refs,seen)],expected)

    def test_citations_must_be_seen_and_current(self):
        out = play("a","pod","assess","dial","cri","K1 R1","q")
        self.assertIn("Cited records — revisit. Open the records",out)
        out = play("a","events","assess","dial","cri","E0","q")
        self.assertIn("different UID",out)
        self.assertNotIn("Synthetic follow-up",out)

    def test_csi_binding_and_other_node_are_insufficient(self):
        for wrong in ("V1","E2 V2 D2"):
            out = play("c","storage","registration","events","assess","mount","csi",wrong,"q")
            self.assertIn("Cited records — revisit",out)
            self.assertNotIn("Synthetic follow-up",out)
        for proof in ("bound","other","running"):
            out = play("c",*PATHS["c"][:-1],proof,"q")
            self.assertIn("Revisit the proof",out)
            self.assertNotIn("Synthetic follow-up",out)

    def test_specific_proof_gates_each_followup(self):
        for key, steps in PATHS.items():
            out = play(key,*steps[:-1],"running",steps[-1])
            self.assertLess(out.index("Revisit the proof"),out.index("Synthetic follow-up"))
            self.assertIn("Startup verified",out)


if __name__ == "__main__":
    unittest.main()
