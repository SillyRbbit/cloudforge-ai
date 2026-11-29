import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from exercise import FIXTURES, aligned, findings, millicores


def packet(key):
    return json.loads((FIXTURES / f"{key}-v1.json").read_text())


COMPLETE = ["assess", "api", "400m", ".4 core", "worker", "W1 W2", "measure"]
PARTIAL = ["assess", "unknown", "0.4", "unknown", "unknown", "W1 missing", "measure"]


def play(*choices):
    script = Path(__file__).resolve().with_name("exercise.py")
    with tempfile.TemporaryDirectory() as scratch:
        result = subprocess.run([sys.executable, "-IB", str(script)], cwd=scratch, text=True,
                                input="\n".join(choices) + "\n", capture_output=True, check=True, timeout=5)
    return result.stdout


class EvidenceReview(unittest.TestCase):
    def test_cpu_units(self):
        for value in ("400m", "400 millicores", ".4 core", "0.400 cores", "0.4"):
            self.assertEqual(millicores(value), 400)
        for value in ("NaN", "400Mi", "0.4s", "400%", "inf"):
            with self.assertRaises(ValueError):
                millicores(value)

    def test_both_fixture_contracts(self):
        for key in "ab":
            case = packet(key)
            self.assertEqual(case["revision"], 1)
            self.assertEqual(case["ticket"], packet("a")["ticket"])
            self.assertEqual(len(case["placement"]), 2)
            self.assertEqual(len({p["uid"] for p in case["placement"].values()}), 2)
            rows = list(case["containers"])
            if key == "b":
                self.assertEqual(findings(case, rows), (400, None, "unknown", "unknown", ("W1", "missing")))
                stale = next(r for r in rows if r["id"] == "W0")
                self.assertLess(stale["timestamp"], case["nodes"][0]["timestamp"])
                rows.append(case["requestedObservation"])
            self.assertEqual(findings(case, rows), (400, 400, "api", "worker", ("W1", "W2")))
            for sample, usage, worker in zip(case["nodes"], (900, 1300), (100, 500)):
                self.assertEqual(sample["window"], "60s")
                self.assertTrue(sample["timestamp"].endswith("Z"))
                self.assertEqual(millicores(sample["usage"]), usage)
                values = [millicores(aligned(case, rows, role, sample)["usage"]) for role in ("api", "worker")]
                self.assertEqual(values, [600, worker])
                self.assertEqual(usage - sum(values), 200)

    def test_followup_must_match_identity_scope_and_window(self):
        case = packet("b")
        for field in ("uid", "pod", "node", "namespace", "container", "timestamp", "window"):
            with self.subTest(field=field):
                different = dict(case["requestedObservation"], **{field: "other"})
                self.assertEqual(findings(case, case["containers"] + [different])[1:4],
                                 (None, "unknown", "unknown"))


class LearnerJourney(unittest.TestCase):
    def test_aligned_success_arbitrary_card_order(self):
        out = play("a", "limits", "cpu", "node", "pods", "cpu", *COMPLETE)
        self.assertEqual(out.count("[snapshot exercise] Per-container CPU samples"), 2)
        self.assertIn("Ticket complete.", out)
        self.assertIn("200m then 200m", out)
        self.assertNotIn("Requested synthetic follow-up observation", out)

    def test_stale_then_aligned_success(self):
        out = play("b", "cpu", *PARTIAL, "latest", "aligned", *COMPLETE)
        self.assertIn("Request the worker container's usage for the original Pod UID", out)
        self.assertIn("Ticket complete.", out)
        self.assertRegex(out, r"Submission 1 · Initial packet: .*Workload attribution: unknown \(correct\)")
        self.assertRegex(out, r"Submission 2 · Follow-up: .*Workload attribution: worker \(correct\)")

    def test_followup_retry_preserves_initial_and_missed_decisions(self):
        wrong = COMPLETE.copy()
        wrong[4] = "api"
        out = play("b", *PARTIAL, "aligned", *wrong, *COMPLETE)
        self.assertRegex(out, r"Submission 1 · Initial packet: .*Workload attribution: unknown \(correct\)")
        self.assertRegex(out, r"Submission 2 · Follow-up: .*Workload attribution: api \(revisit\)")
        self.assertRegex(out, r"Submission 3 · Follow-up: .*Workload attribution: worker \(correct\)")

    def test_no_followup_without_explicit_request(self):
        out = play("b", *PARTIAL, "q")
        self.assertNotIn("Requested synthetic follow-up observation", out)
        self.assertNotIn("W2", out)

    def test_largest_is_not_the_contributor(self):
        attempt = COMPLETE.copy()
        attempt[4] = "api"
        out = play("a", *attempt, "q")
        self.assertIn("Arithmetic — correct", out)
        self.assertIn("Largest consumer — correct", out)
        self.assertIn("Workload attribution — revisit", out)
        self.assertIn("Cited evidence — correct", out)

    def test_missing_is_not_zero_or_an_older_reading(self):
        for value in ["0m", "-100m", "250m"]:
            attempt = PARTIAL.copy()
            attempt[3] = value
            attempt[5] = "W1 W0"
            out = play("b", *attempt, "q")
            self.assertIn("Arithmetic — revisit", out)
            self.assertIn("Cited evidence — revisit", out)
            self.assertIn("Workload attribution — correct", out)
            self.assertNotIn("Requested synthetic follow-up observation", out)

    def test_reversed_citation_and_wrong_delta(self):
        attempt = COMPLETE.copy()
        attempt[2] = "400"
        attempt[5] = "W2 W1"
        out = play("a", *attempt, "q")
        self.assertIn("Arithmetic — revisit", out)
        self.assertIn("Cited evidence — revisit", out)
        self.assertIn("Largest consumer — correct", out)

    def test_request_exceedance_and_latency(self):
        for conclusion in ("throttling", "latency"):
            out = play("a", *COMPLETE[:-1], conclusion, "q")
            self.assertIn("Application impact — revisit", out)
            self.assertIn("throttled-period counters", out)
            self.assertIn("latency trace", out)
            self.assertNotIn("Ticket complete.", out)


if __name__ == "__main__":
    unittest.main()
