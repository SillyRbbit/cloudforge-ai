import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from exercise import calculate, grade, load_case


CLI = Path(__file__).resolve().with_name("exercise.py")


def run_cli(*answers, case=None):
    cmd = [sys.executable, "-B", str(CLI)]
    if case:
        cmd.extend(["--case", case])
    run = subprocess.run(cmd, input="\n".join(answers) + "\n", text=True,
                         capture_output=True, check=True, timeout=5)
    return run.stdout


class FixtureReview(unittest.TestCase):
    def test_ticket_identity_and_snapshots(self):
        for letter in ("a", "b"):
            case = load_case(letter)
            self.assertEqual(case["ticket"], "The inventory API is busy, but the Deployment is still at three replicas.")
            self.assertEqual((case["id"], case["revision"]), (f"inventory-{letter}", 1))
            first, later = case["initial"], case["followUp"]
            first_time, later_time = [datetime.fromisoformat(s["sampleEnd"].replace("Z", "+00:00")) for s in (first, later)]
            self.assertGreater(later_time - first_time, timedelta(minutes=5))
            first_names, later_names = [{p["name"] for p in s["pods"]} for s in (first, later)]
            if letter == "a":
                self.assertEqual(first_names, later_names)
            else:
                self.assertTrue(first_names.isdisjoint(later_names))
            for phase, snapshot in (("initial", first), ("followUp", later)):
                with self.subTest(letter=letter, phase=phase):
                    pods = {p["name"]: p for p in snapshot["pods"]}
                    spec = snapshot["hpaSpec"]
                    deployment = snapshot["deployment"]
                    metric, = spec["metrics"]
                    self.assertEqual(metric, {"type": "Resource", "resource": {"name": "cpu", "target":
                                     {"type": "Utilization", "averageUtilization": 50}}})
                    self.assertEqual(spec["scaleTargetRef"]["name"], deployment["name"])
                    self.assertEqual(len(pods), 3)
                    self.assertEqual(len(snapshot["samples"]), 3)
                    self.assertEqual(set(pods), {row["name"] for row in snapshot["samples"]})
                    self.assertEqual(deployment["status"]["readyReplicas"], 3)
                    self.assertEqual(snapshot["hpaStatus"]["currentReplicas"], 3)
                    self.assertEqual(deployment["spec"]["replicas"], snapshot["hpaStatus"]["desiredReplicas"])
                    for row in snapshot["samples"]:
                        self.assertEqual(row["timestamp"], snapshot["sampleEnd"])
                        self.assertEqual(row["window"], "30s")
                        self.assertEqual(row["containers"], [{"name": "api", "usage": {"cpu": "200m"}}])
                        pod = pods[row["name"]]
                        self.assertEqual(pod["Ready"], "True")
                        self.assertEqual(pod["spec"], deployment["spec"]["template"]["spec"])
                        container, = pod["spec"]["containers"]
                        self.assertEqual(container["name"], "api")
                        expected = {} if letter == "b" and phase == "initial" else {"cpu": "250m"}
                        self.assertEqual(container["resources"], {"requests": expected})

    def test_recorded_decisions_and_repairs(self):
        for letter, ceilings in (("a", (3, 5)), ("b", (6, 6))):
            case = load_case(letter)
            for idx, phase in enumerate(("initial", "followUp")):
                snapshot = case[phase]
                status = snapshot["hpaStatus"]
                self.assertEqual(snapshot["hpaSpec"]["maxReplicas"], ceilings[idx])
                self.assertEqual(status["desiredReplicas"], 3 if idx == 0 else 5)
                conditions = {c["type"]: (c["status"], c["reason"]) for c in status["conditions"]}
                if letter == "b" and idx == 0:
                    self.assertEqual(calculate(snapshot), (None, None))
                    self.assertEqual(conditions["ScalingActive"], ("False", "FailedGetResourceMetric"))
                    self.assertNotIn("currentMetrics", status)
                else:
                    self.assertEqual(calculate(snapshot), (80, 5))
                    self.assertEqual(status["currentMetrics"][0]["resource"]["current"]["averageUtilization"], 80)
                    self.assertEqual(conditions["ScalingActive"], ("True", "ValidMetricFound"))
                    self.assertEqual(conditions["ScalingLimited"], ("True", "TooManyReplicas") if idx == 0
                                     else ("False", "DesiredWithinRange"))


class Decisions(unittest.TestCase):
    def flags(self, letter, math, evidence, change):
        return [passed for _, passed, _ in grade(load_case(letter)["initial"], math, evidence, change)]

    def test_correct_paths(self):
        self.assertEqual(self.flags("a", (80, 5, 3), "ceiling", "maximum"), [True] * 3)
        self.assertEqual(self.flags("b", (None, None, 3), "request", "request"), [True] * 3)

    def test_swapped_repairs(self):
        self.assertEqual(self.flags("a", (80, 5, 3), "ceiling", "request"), [True, True, False])
        self.assertEqual(self.flags("b", (None, None, 3), "request", "maximum"), [True, True, False])

    def test_blame_metrics_despite_samples(self):
        self.assertEqual(self.flags("b", (None, None, 3), "metrics", "metrics"), [True, False, False])

    def test_unknown_is_not_zero(self):
        self.assertEqual(self.flags("b", (0, 0, 3), "idle", "request"), [False, False, True])

    def test_round_up_and_bound_separately(self):
        for wrong in ((80, 4, 3), (80, 5, 5), (200, 5, 3)):
            self.assertEqual(self.flags("a", wrong, "ceiling", "maximum"), [False, True, True])


class LearnerFlow(unittest.TestCase):
    def test_menu_then_ceiling_with_repeated_cards(self):
        output = run_cli("a", "samples", "status", "spec", "status", "pods", "deployment", "predict",
                         "80", "5", "3", "ceiling", "maximum", "status", "end")
        self.assertEqual(output.count("snapshot exercise | HPA status |"), 3)
        self.assertEqual(output.count("| correct |"), 3)
        self.assertIn("raw recommendation 5 | HPA desired 5 | Deployment desired 5 | observed ready 3", output)

    def test_wrong_path_retry_and_replacement_evidence(self):
        output = run_cli("pods", "samples", "predict", "0", "0", "3", "metrics", "maximum", "retry",
                         "status", "predict", "?", "?", "3", "request", "request", "pods", "samples", "end", case="b")
        self.assertEqual(output.count("| revisit |"), 3)
        self.assertEqual(output.count("| correct |"), 3)
        self.assertEqual(output.count("| synthetic follow-up |"), 1)
        follow = output.split("| synthetic follow-up |")[1]
        self.assertIn("inventory-api-86c5df7c9-4mc2t", follow)
        self.assertIn("10:30:00Z", follow)

    def test_follow_up_requires_effective_change(self):
        for letter, answers in (("a", ("80", "5", "3", "ceiling", "request")),
                                ("b", ("?", "?", "3", "request", "maximum"))):
            output = run_cli("predict", *answers, "end", case=letter)
            self.assertNotIn("synthetic follow-up", output)
            self.assertNotIn("10:30:00Z", output)
            self.assertIn("Change | revisit", output)


if __name__ == "__main__":
    unittest.main()
