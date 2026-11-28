import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import exercise


def case(name):
    return json.loads((exercise.FIXTURES / f"{name}.json").read_text())


def eligible(snapshot):
    return [n["name"] for n in snapshot["nodes"] if not exercise.blockers(snapshot["pod"], n)]


class FixtureTests(unittest.TestCase):
    def test_harbor_node_filters_and_cpu_boundary(self):
        harbor = case("harbor")
        pod = harbor["pod"]
        quay, jetty = harbor["nodes"]
        self.assertEqual(exercise.blockers(pod, quay), ("cpu",))
        self.assertEqual(exercise.free_cpu(quay), 500)
        self.assertEqual(exercise.blockers(pod, jetty), ("affinity",))
        after = exercise.simulate(harbor, harbor["changes"][1])
        quay = after["nodes"][0]
        self.assertEqual(exercise.free_cpu(quay), 750)
        self.assertEqual(exercise.blockers(pod, quay), ())
        self.assertEqual(exercise.blockers(dict(pod, request_m=751), quay), ("cpu",))

    def test_both_failures_can_coexist(self):
        harbor = case("harbor")
        self.assertEqual(exercise.blockers(dict(harbor["pod"], request_m=1401), harbor["nodes"][1]),
                         ("cpu", "affinity"))

    def test_orchard_both_nodes_have_capacity_but_wrong_labels(self):
        orchard = case("orchard")
        for node in orchard["nodes"]:
            self.assertGreaterEqual(exercise.free_cpu(node), orchard["pod"]["request_m"])
            self.assertEqual(exercise.blockers(orchard["pod"], node), ("affinity",))
        self.assertEqual(exercise.blockers(orchard["pod"], dict(node, labels={})), ("affinity",))

    def test_every_proposal_recomputed_in_isolation(self):
        for name, outcomes in [("harbor", [[], ["quay"], []]), ("orchard", [[], ["grove", "ridge"], ["ridge"]])]:
            original = case(name)
            self.assertEqual(eligible(original), [])
            self.assertEqual([eligible(exercise.simulate(original, c)) for c in original["changes"]], outcomes)
            self.assertEqual(original, case(name))

    def test_lower_measured_usage_preserves_reservations(self):
        harbor = case("harbor")
        updated = exercise.simulate(harbor, harbor["changes"][0])["nodes"][0]
        self.assertEqual(updated["usage_m"], 80)
        self.assertEqual(updated["assigned_m"], harbor["nodes"][0]["assigned_m"])
        self.assertEqual(exercise.blockers(harbor["pod"], updated), ("cpu",))


class LearnerTests(unittest.TestCase):
    def journey(self, answers):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-B", exercise.__file__], cwd=directory,
                env={"PATH": "", "PYTHONIOENCODING": "utf-8"},
                input="\n".join(answers.split()) + "\n", capture_output=True, text=True, check=True, timeout=5,
            )
            self.assertEqual(list(Path(directory).iterdir()), [])
        return result.stdout

    def test_harbor_exact_fit(self):
        out = self.journey("1 2 1 3 2 2")
        self.assertIn(exercise.TICKET, out)
        self.assertIn("Scheduler-event snapshot", out)
        self.assertEqual(out.count("Diagnosis — Correct"), 2)
        self.assertEqual(out.count("Evidence — Correct"), 2)
        self.assertIn("Before: Insufficient CPU", out)
        self.assertIn("After:  Eligible · 2000m allocatable minus 1250m assigned leaves 750m", out)
        self.assertIn("Effective. Eligible nodes: quay.", out)

    def test_orchard_all_eligible_nodes(self):
        out = self.journey("2 3 2 3 2 2")
        self.assertIn(exercise.TICKET, out)
        self.assertIn("snapshot exercise", out)
        self.assertEqual(out.count("Diagnosis — Correct"), 2)
        self.assertEqual(out.count("Evidence — Correct"), 2)
        self.assertEqual(out.count("After:  Eligible"), 2)
        self.assertIn("Effective. Eligible nodes: grove, ridge.", out)

    def test_diagnosis_and_evidence_independent_with_ineffective_change(self):
        out = self.journey("1 2 3 2 2 1")
        self.assertIn("quay · Diagnosis — Correct", out)
        self.assertIn("Evidence — Revisit. 2000m allocatable minus 1500m assigned leaves 500m", out)
        self.assertIn("jetty · Diagnosis — Revisit", out)
        self.assertIn("Evidence — Correct. disk=hdd", out)
        self.assertIn("Ineffective. The Pod remains Pending", out)

    def test_invalid_input_and_quit(self):
        out = self.journey("invalid 1 q")
        self.assertIn("Enter 1–2", out)
        self.assertIn("Exercise closed.", out)
        self.assertNotIn("Snapshot exercise feedback", out)
