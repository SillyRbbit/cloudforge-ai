import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from exercise import FIXTURES, grade, instant, recovered


def packet(name):
    return json.loads((FIXTURES / f"{name}-v1.json").read_text())


def play(*answers):
    with tempfile.TemporaryDirectory() as root:
        run = subprocess.run([sys.executable, "-IB", str(Path(__file__).with_name("exercise.py").resolve())],
                             input="\n".join(answers) + "\n", cwd=root, text=True,
                             capture_output=True, timeout=4, check=True)
    return run.stdout


class PacketReview(unittest.TestCase):
    def test_shared_ticket_clocks_and_scope(self):
        a, b = packet("a"), packet("b")
        self.assertEqual(a["ticket"], b["ticket"])
        self.assertEqual(a["ticket"], "The inventory worker shows NotReady. What failed, and how will I know it recovered?")
        for case in (a, b):
            self.assertEqual(case["revision"], 1)
            self.assertEqual(case["summary"]["displayStatus"], "NotReady")
            self.assertEqual(case["graceSeconds"], 50)
            self.assertEqual(case["kubelet"]["configuredCRI"], case["runtime"]["endpoint"])
            observation = case["summary"]["observedAt"]
            self.assertEqual(case["kubelet"]["observedAt"], observation)
            self.assertEqual(case["runtime"]["observedAt"], observation)
            self.assertEqual(case["conditions"]["current"]["observedAt"], observation)
            self.assertEqual(case["leases"][-1]["observedAt"], observation)
            self.assertTrue(observation.endswith("Z"))
            self.assertTrue(recovered(case))

    def test_incident_clocks_and_witnesses(self):
        for name in ("a", "b"):
            case = packet(name)
            first, last = case["leases"]
            self.assertLess(first["observedAt"], last["observedAt"])
            renewals = [instant(item["lease"]["spec"]["renewTime"]) for item in (first,last)]
            age = (instant(last["observedAt"]) - renewals[-1]).total_seconds()
            status = case["conditions"]["current"]["condition"]["status"]
            if name == "a":
                self.assertEqual(status, "False")
                self.assertLess(renewals[0], renewals[1])
                self.assertLess(age, case["graceSeconds"])
                self.assertEqual(case["kubelet"]["state"], "active")
                self.assertIn("connection refused", case["kubelet"]["journal"]["message"])
                self.assertIn(case["runtime"]["endpoint"], case["kubelet"]["journal"]["message"])
                self.assertEqual(case["runtime"]["state"], "inactive (stopped)")
            else:
                self.assertEqual(status, "Unknown")
                self.assertEqual(renewals[0], renewals[1])
                transition = instant(case["conditions"]["current"]["condition"]["lastTransitionTime"])
                self.assertGreater((transition - renewals[-1]).total_seconds(), case["graceSeconds"])
                self.assertGreater(age, case["graceSeconds"])
                self.assertEqual(case["kubelet"]["state"], "inactive (stopped)")
                self.assertEqual(case["runtime"]["criStatus"], "RuntimeReady=true")

    def test_followup_needs_new_condition_and_continued_same_node_renewals(self):
        case = packet("b")
        first = case["followUp"][0]
        for field, value in [
            (("nodeUID",), "new-worker"), (("lease", "ownerNodeUID"), "other-node"),
            (("lease", "spec", "renewTime"), first["lease"]["spec"]["renewTime"]),
            (("ready",), case["conditions"]["archived"]["condition"]),
            (("ready", "status"), "False"), (("observedAt",), first["observedAt"]),
        ]:
            with self.subTest(field=field):
                changed = copy.deepcopy(case)
                target = changed["followUp"][1]
                for key in field[:-1]:
                    target = target[key]
                target[field[-1]] = value
                self.assertFalse(recovered(changed))
        case["followUp"].pop()
        self.assertFalse(recovered(case))

    def test_host_evidence_must_match_incident(self):
        for name, card, field in [("b", "kubelet", "observedAt"), ("b", "kubelet", "host"),
                                  ("a", "runtime", "endpoint")]:
            with self.subTest(field=field):
                case = packet(name)
                case[card][field] = "unrelated"
                grades, grounded = grade(case, {card}, "silent", card, card)
                self.assertFalse(grounded)
                self.assertFalse(grades[1][1])


class LearnerJourney(unittest.TestCase):
    def test_runtime_path_and_revisiting_cards(self):
        out = play("a", "runtime", "summary", "conditions", "kubelet", "leases", "runtime", "assess",
                   "reported", "runtime", "runtime", "pair")
        self.assertEqual(out.count("[snapshot exercise] Host-local runtime service and CRI status"), 2)
        self.assertIn("Node recovery verified", out)
        self.assertIn("Application recovery needs a separate request", out)

    def test_unknown_then_kubelet_recovery(self):
        out = play("b", "leases", "conditions", "assess", "silent", "unknown", "inspect",
                   "runtime", "kubelet", "assess", "silent", "kubelet", "kubelet", "pair")
        self.assertEqual(out.count("Cited observation — correct"), 2)
        self.assertEqual(out.count("Next action — correct"), 2)
        self.assertEqual(out.count("Node recovery verified"), 1)

    def test_stale_lease_alone_cannot_identify_stopped_kubelet(self):
        for citation in ("lease", "kubelet"):
            out = play("b", "conditions", "leases", "assess", "silent", citation, "kubelet", "q")
            self.assertIn("Control-plane conclusion — correct", out)
            self.assertIn("Cited observation — revisit", out)
            self.assertIn("Next action — revisit", out)
            self.assertNotIn("Later observations after", out)

    def test_swapping_repairs(self):
        for name, state, stopped, other in [("a","reported","runtime","kubelet"),("b","silent","kubelet","runtime")]:
            out = play(name, "conditions", "leases", stopped, "assess", state, stopped, other, "q")
            self.assertIn("Cited observation — correct", out)
            self.assertIn("Next action — revisit", out)
            self.assertNotIn("Later observations after", out)

    def test_lease_alone_does_not_establish_readiness(self):
        out = play("a", "leases", "conditions", "runtime", "assess", "healthy", "runtime", "runtime", "q")
        self.assertIn("Control-plane conclusion — revisit", out)
        self.assertIn("Next action — correct", out)
        self.assertNotIn("Later observations after", out)

    def test_followup_requires_supported_prediction(self):
        for weak in ["archive", "lease"]:
            out = play("b", "conditions", "kubelet", "leases", "assess", "silent", "kubelet", "kubelet", weak, "q")
            self.assertIn("Revisit the proof", out)
            self.assertNotIn("Later observations after", out)
            self.assertNotIn("Node recovery verified", out)


if __name__ == "__main__":
    unittest.main()
