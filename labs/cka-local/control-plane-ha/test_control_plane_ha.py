import subprocess
import sys
import unittest
from datetime import time
from pathlib import Path

from exercise import grade, load_case

CLI = Path(__file__).with_name("exercise.py").resolve()
TICKET = "After a control-plane outage, the operator cannot save a ConfigMap."


def play(*answers):
    return subprocess.run([sys.executable, "-I", "-B", str(CLI)], cwd=CLI.parent.parent,
                          input="\n".join(answers) + "\n", capture_output=True, text=True,
                          timeout=5, check=True).stdout


class FixtureReview(unittest.TestCase):
    def test_membership_placement_and_observation_order(self):
        for letter in ("a", "b"):
            packet = load_case(letter)
            self.assertEqual((packet["id"], packet["revision"], packet["ticket"]), ("shift-"+letter, 1, TICKET))
            voters = {n["node"]: n["voter"] for n in packet["nodes"]}
            self.assertEqual(voters, {"cp-1": "e1", "cp-2": "e2", "cp-3": "e3"})
            times = []
            for snap in (packet["before"], packet["after"]):
                online = set(snap["onlineNodes"])
                self.assertEqual(set(snap["tcp6443"]), set(voters))
                self.assertEqual({n for n, v in snap["tcp6443"].items() if v == "accept"}, online)
                members = {voters[n] for n in online}
                expected_pairs = sorted([a, b] for a in members for b in members if a < b)
                self.assertEqual(snap["reachablePeerPairs"], expected_pairs)
                for at in [snap["at"]] + [r["at"] for r in snap["requests"]]:
                    times.append(time.fromisoformat(at.removesuffix("Z")))
                for r in snap["requests"]:
                    if r["http"] is not None:
                        self.assertIn(r["backend"], online)
            self.assertEqual(times, sorted(set(times)))

    def test_direct_timeout_and_contemporaneous_shared_write(self):
        p = load_case("a")
        initial, after = p["before"], p["after"]
        failed, comparator = initial["requests"]
        self.assertEqual(initial["onlineNodes"], ["cp-2", "cp-3"])
        self.assertEqual(initial["reachablePeerPairs"], [["e2", "e3"]])
        self.assertIn("cp-1.", initial["clientEndpoint"])
        self.assertEqual((failed["endpoint"], failed["http"], failed["backend"]),
                         (initial["clientEndpoint"], None, None))
        self.assertEqual((comparator["endpoint"], comparator["http"]), (p["sharedEndpoint"], 200))
        self.assertEqual((comparator["method"], comparator["path"]), (failed["method"], failed["path"]))
        self.assertEqual(after["onlineNodes"], initial["onlineNodes"])
        self.assertNotEqual(initial["clientEndpoint"], after["clientEndpoint"])

    def test_shared_api_reached_with_one_voter_then_two(self):
        p = load_case("b")
        before, after = p["before"], p["after"]
        west = {n["node"] for n in p["nodes"] if n["failureDomain"] == "rack-west"}
        self.assertEqual(west, {"cp-1", "cp-2"})
        self.assertEqual(before["onlineNodes"], ["cp-3"])
        self.assertEqual(before["reachablePeerPairs"], [])
        failed, = before["requests"]
        self.assertEqual((failed["endpoint"], failed["backend"], failed["http"]), (p["sharedEndpoint"], "cp-3", 500))
        self.assertIn("not committed", failed["storageObservation"])
        self.assertEqual(after["clientEndpoint"], before["clientEndpoint"])
        self.assertEqual(after["reachablePeerPairs"], [["e2", "e3"]])
        self.assertEqual(after["onlineNodes"], ["cp-2", "cp-3"])

    def test_write_readback_same_object_path_and_fresh_value(self):
        for letter in ("a", "b"):
            p = load_case(letter)
            write, read = p["after"]["requests"]
            self.assertEqual((write["method"], read["method"]), ("PATCH", "GET"))
            for r in (write, read):
                self.assertEqual((r["http"], r["client"], r["endpoint"], r["path"]),
                                 (200, "operator", p["sharedEndpoint"], p["before"]["requests"][0]["path"]))
                self.assertEqual(r["returnedValue"], write["submittedValue"])
            self.assertEqual(write["resourceVersion"], read["resourceVersion"])
            self.assertNotIn(write["submittedValue"], [r.get("submittedValue") for r in p["before"]["requests"]])


class Grading(unittest.TestCase):
    def test_independent_dimensions_and_swapped_repairs(self):
        for letter, right, wrong in (("a", ["client", "paths", "endpoint"], ["storage", "commit", "peer"]),
                                     ("b", ["storage", "commit", "peer"], ["client", "paths", "endpoint"])):
            good = [(2, 3), *right, "write"]
            for i, incorrect in enumerate([(2, 2) if letter == "a" else (1, 1), *wrong, "tcp"]):
                with self.subTest(letter=letter, dimension=i):
                    answers = good.copy()
                    answers[i] = incorrect
                    self.assertEqual([ok for _, ok, _ in grade(load_case(letter), *answers)],
                                     [j != i for j in range(5)])

    def test_healthy_backend_is_insufficient(self):
        results = grade(load_case("b"), (2, 3), "storage", "tcp", "peer", "backend")
        self.assertEqual([ok for _, ok, _ in results], [True, True, False, True, False])


class Terminal(unittest.TestCase):
    def test_endpoint_recovery_and_revisiting_cards(self):
        out = play("a", "api", "lb", "nodes", "client", "peers", "api", "answer",
                   "2/3", "client", "paths", "endpoint", "write")
        self.assertEqual(out.count("correct |"), 5)
        self.assertEqual(out.count("HTTP=no response"), 2)
        self.assertIn("10:00:03Z  comparison client", out)
        self.assertIn("returned data.shift = shift-verified-a", out.split("synthetic follow-up")[1])

    def test_quorum_retry_and_follow_up(self):
        out = play("b", "answer", "1/1", "storage", "commit", "endpoint", "tcp", "retry",
                   "api", "peers", "answer", "2/3", "storage", "commit", "peer", "write")
        wrong, retry = out.split("Recovery evidence | revisit")
        self.assertIn("Smallest recovery | revisit", wrong)
        self.assertIn("Quorum | revisit", wrong)
        self.assertNotIn("shift-verified-b", wrong)
        follow = retry.split("synthetic follow-up")[1]
        self.assertIn("e2 <-> e3", follow)
        self.assertEqual(follow.count("returned data.shift = shift-verified-b"), 2)

    def test_no_reveal_before_proof_or_after_only_tcp_proof(self):
        start = ("a", "answer", "2/3", "client", "paths", "endpoint")
        for extra in ((), ("tcp", "end")):
            out = play(*start, *extra)
            self.assertIn("What evidence would establish", out)
            self.assertNotIn("synthetic follow-up", out)
            self.assertNotIn("shift-verified-a", out)


if __name__ == "__main__":
    unittest.main()
