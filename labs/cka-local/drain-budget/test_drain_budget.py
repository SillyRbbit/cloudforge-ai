import subprocess
import sys
import unittest
from pathlib import Path

from exercise import grade, load_case

CLI = Path(__file__).with_name("exercise.py").resolve()
TICKET = "The worker is cordoned for maintenance, but drain cannot evict the inventory API Pod."


def cli(*answers):
    run = subprocess.run([sys.executable, "-I", "-B", str(CLI)], cwd=CLI.parent.parent,
                         input="\n".join(answers) + "\n", capture_output=True, text=True,
                         check=True, timeout=5)
    return run.stdout


class FixtureTests(unittest.TestCase):
    def test_target_matches_budget_and_stays_healthy_on_cordoned_worker(self):
        for letter in ("a", "b"):
            case = load_case(letter)
            self.assertEqual((case["ticket"], case["revision"]), (TICKET, 1))
            self.assertEqual(case["eviction"]["pod"], case["targetPod"])
            self.assertEqual(case["eviction"]["code"], 429)
            self.assertEqual(case["eviction"]["at"], case["snapshots"][0]["at"])
            self.assertEqual([n["name"] for n in case["nodes"] if n["spec.unschedulable"]], ["worker-1"])
            times = [s["at"] for s in case["snapshots"]]
            self.assertEqual(times, sorted(set(times)))
            for snap in case["snapshots"]:
                target, = [p for p in snap["pods"] if p["name"] == case["targetPod"]]
                self.assertEqual((target["node"], target["Ready"]), ("worker-1", True))
                self.assertTrue(all(p["labels"] == case["selector"] for p in snap["pods"]))
                self.assertEqual(snap["replicas"], len({p["name"] for p in snap["pods"]}))
                self.assertEqual(snap["budgetStatus"]["observedGeneration"], case["generation"])
                self.assertEqual(snap["budgetStatus"]["expectedPods"], snap["replicas"])

    def test_readiness_leads_budget_update(self):
        case = load_case("a")
        self.assertEqual(case["minAvailable"], 2)
        for snap, row in zip(case["snapshots"], [(2, 2, 0), (3, 2, 0), (3, 3, 1)], strict=True):
            status = snap["budgetStatus"]
            self.assertEqual((sum(p["Ready"] for p in snap["pods"]), status["currentHealthy"],
                              status["disruptionsAllowed"]), row)
            self.assertEqual((snap["replicas"], status["desiredHealthy"]), (3, 2))
        recovering, = [p for p in case["snapshots"][0]["pods"] if not p["Ready"]]
        self.assertNotEqual(recovering["node"], "worker-1")
        for snap in case["snapshots"][1:]:
            self.assertTrue(next(p for p in snap["pods"] if p["name"] == recovering["name"])["Ready"])

    def test_fourth_replica_requires_four_healthy(self):
        case = load_case("b")
        self.assertEqual(case["minAvailable"], "100%")
        before, after = case["snapshots"]
        added, = set(p["name"] for p in after["pods"]) - set(p["name"] for p in before["pods"])
        self.assertNotEqual(next(p["node"] for p in after["pods"] if p["name"] == added), "worker-1")
        for snap, size in ((before, 3), (after, 4)):
            status = snap["budgetStatus"]
            self.assertEqual((snap["replicas"], sum(p["Ready"] for p in snap["pods"]),
                              status["desiredHealthy"], status["currentHealthy"],
                              status["disruptionsAllowed"]), (size, size, size, size, 0))


class DecisionTests(unittest.TestCase):
    def flags(self, letter, index, prediction, evidence, action):
        case = load_case(letter)
        rows = grade(case, case["snapshots"][index], prediction, evidence, action)
        return [correct for _, correct, _ in rows]

    def test_both_paths(self):
        stages = [("a", 0, "block", "minimum", "watch"), ("a", 1, "block", "lag", "watch"),
                  ("a", 2, "allow", "headroom", "retry"), ("b", 0, "block", "all", "defer"),
                  ("b", 1, "block", "all", "defer")]
        for args in stages:
            with self.subTest(args=args):
                self.assertEqual(self.flags(*args), [True, True, True])

    def test_early_retry_and_pod_readiness_alone(self):
        self.assertEqual(self.flags("a", 1, "allow", "lag", "retry"), [False, True, False])
        self.assertEqual(self.flags("a", 1, "block", "ready", "watch"), [True, False, True])

    def test_percentage_scale_trap(self):
        self.assertEqual(self.flags("b", 1, "allow", "headroom", "scale-retry"), [False, False, False])

    def test_direct_deletion(self):
        for letter, answer in (("a", "minimum"), ("b", "all")):
            self.assertEqual(self.flags(letter, 0, "block", answer, "delete"), [True, True, False])


class TerminalTests(unittest.TestCase):
    def test_recovery_cards_retry_and_scope(self):
        output = cli("a", "eviction", "budget", "pods", "replicas", "nodes", "budget", "answer",
                     "block", "minimum", "watch", "next", "pods", "answer", "allow", "ready", "delete",
                     "retry", "budget", "answer", "block", "lag", "watch", "next", "eviction", "budget",
                     "answer", "allow", "headroom", "retry")
        self.assertEqual(output.count("| correct |"), 9)
        self.assertEqual(output.count("| revisit |"), 3)
        self.assertIn("Direct deletion bypasses", output)
        self.assertIn("before another eviction response or a completed drain", output)
        self.assertIn("Its existing API Pod keeps running", output)
        self.assertEqual(output.count('"code": 429'), 2)

    def test_scale_preview_return_and_deferral(self):
        output = cli("b", "scale", "budget", "answer", "block", "all", "defer", "next", "budget",
                     "answer", "allow", "headroom", "scale-retry", "retry", "pods", "eviction", "answer",
                     "block", "all", "defer")
        preview, initial = output.split("Return to the initial decision.")
        self.assertIn('"desiredHealthy": 4', preview)
        self.assertIn('"desiredHealthy": 3', initial)
        self.assertEqual(output.count("| correct |"), 6)
        self.assertEqual(output.count("| revisit |"), 3)
        self.assertIn("At four replicas the required healthy count becomes four", output)
        self.assertIn("request an approved plan", output)

    def test_decline_follow_up(self):
        output = cli("b", "answer", "block", "all", "defer", "end")
        self.assertNotIn("09:05:00Z", output)


if __name__ == "__main__":
    unittest.main()
