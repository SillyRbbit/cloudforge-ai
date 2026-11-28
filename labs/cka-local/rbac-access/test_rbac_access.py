import copy
import subprocess
import sys
import unittest
from pathlib import Path

from exercise import PROBES, apply_repair, decisions, grade, load_case, permits

CLI = Path(__file__).with_name("exercise.py").resolve()


def run_cli(*answers):
    # Run outside the lab directory to exercise fixture path resolution.
    return subprocess.run([sys.executable, "-I", "-B", str(CLI)], cwd=CLI.parent.parent,
                          input="\n".join(answers) + "\n", text=True, capture_output=True,
                          check=True, timeout=5).stdout


class PacketReview(unittest.TestCase):
    def test_ticket_identity_and_observed_decisions(self):
        for letter in ("a", "b"):
            packet = load_case(letter)
            self.assertEqual((packet["id"], packet["revision"]), (f"inventory-{letter}", 1))
            self.assertEqual(packet["ticket"], "The reporting job receives 403 Forbidden when it lists Pods in inventory.")
            self.assertEqual({a["metadata"]["namespace"] for a in packet["accounts"]}, {"reporting", "inventory"})
            self.assertTrue(all(a["metadata"]["name"] == "reader" for a in packet["accounts"]))
            self.assertEqual(len(packet["requests"]), 2)
            for row, probe in zip(packet["requests"], PROBES[:2]):
                self.assertEqual(row["username"], packet["identity"]["username"])
                self.assertEqual(row["username"], "system:serviceaccount:reporting:reader")
                self.assertEqual((row["method"], row["path"]), (probe.method, probe.path))
                self.assertEqual(row["code"], 200 if permits(packet, probe) else 403)
                if row["code"] == 403:
                    self.assertIn(f"cannot {probe.verb}", row["response"])

    def test_actual_rbac_references_and_namespace(self):
        packet = load_case("b")
        self.assertTrue(permits(packet, PROBES[1]))
        for field, value in (("name", "another-role"), ("kind", "ClusterRole")):
            with self.subTest(field=field):
                altered = copy.deepcopy(packet)
                altered["bindings"][0]["roleRef"][field] = value
                self.assertFalse(permits(altered, PROBES[1]))
        packet["roles"][0]["metadata"]["namespace"] = "reporting"
        self.assertFalse(permits(packet, PROBES[1]))


class RepairTests(unittest.TestCase):
    def test_all_proposals_against_both_packets(self):
        # Each set is the complete expected allow-list among the six probes.
        rows = {
            "a": ({3, 4}, {"replace": {1, 2}, "list": {3, 4},
                           "append": {1, 2, 3, 4}, "global": {1, 2, 3, 4, 6}}),
            "b": ({2}, {"replace": {2}, "list": {1, 2},
                        "append": {2}, "global": {1, 2, 6}}),
        }
        for letter, (before, proposals) in rows.items():
            packet = load_case(letter)
            original = copy.deepcopy(packet)
            self.assertEqual(decisions(packet), before)
            for repair, expected in proposals.items():
                with self.subTest(letter=letter, repair=repair):
                    after = decisions(apply_repair(packet, repair))
                    self.assertEqual(after, expected)
                    self.assertEqual(grade(packet, "subject", "namespaces", after)[2][1], expected == {1, 2})
                    self.assertEqual(packet, original)

    def test_named_get_does_not_authorize_collection_get(self):
        packet = load_case("b")
        self.assertEqual([p.method for p in PROBES[:2]], ["GET", "GET"])
        self.assertEqual([p.verb for p in PROBES[:2]], ["list", "get"])
        self.assertEqual([permits(packet, p) for p in PROBES[:2]], [False, True])

    def test_independent_grades(self):
        for letter, right, fields, repair in (("a", "subject", "namespaces", "replace"),
                                               ("b", "verb", "verbs", "list")):
            packet = load_case(letter)
            after = decisions(apply_repair(packet, repair))
            for diagnosis, evidence, expected in ((right, fields, [True, True, True]),
                                                  ("authn", fields, [False, True, True]),
                                                  (right, "http", [True, False, True])):
                self.assertEqual([g[1] for g in grade(packet, diagnosis, evidence, after)], expected)

    def test_repair_preserves_unrelated_fields(self):
        a = load_case("a")
        expected = copy.deepcopy(a)
        expected["bindings"][0]["subjects"][0]["namespace"] = "reporting"
        self.assertEqual(apply_repair(a, "replace"), expected)
        b = load_case("b")
        expected = copy.deepcopy(b)
        expected["roles"][0]["rules"][0]["verbs"].append("list")
        self.assertEqual(apply_repair(b, "list"), expected)


class LearnerFlow(unittest.TestCase):
    def test_cards_then_predict_and_remove_unintended_access(self):
        output = run_cli("a", "bindings", "requests", "identity", "accounts", "roles", "bindings",
                         "answer", "subject", "namespaces", "replace", "1,2", "end")
        self.assertEqual(output.count("snapshot exercise | RoleBinding"), 2)
        self.assertEqual(output.count("| correct |"), 3)
        self.assertEqual(output.count("prediction correct"), 6)
        self.assertEqual(output.count("allow -> deny"), 2)

    def test_cluster_wide_then_correct_retry_from_original_packet(self):
        output = run_cli("b", "answer", "verb", "http", "global", "1 2", "retry",
                         "answer", "verb", "verbs", "list", "1 2", "end")
        self.assertIn("Decisive fields | revisit", output)
        self.assertIn("Repair | revisit", output)
        self.assertIn("reporting/pods  (list) | deny -> allow | prediction revisit", output)
        self.assertIn("Repair | correct", output)
        self.assertIn("reporting/pods  (list) | deny -> deny | prediction correct", output)

    def test_follow_up_waits_for_valid_prediction(self):
        output = run_cli("a", "answer", "subject", "namespaces", "replace", "7")
        self.assertIn("Use the displayed request numbers", output)
        self.assertNotIn("simulated follow-up", output)
        self.assertNotIn("Repair | correct", output)
        output = run_cli("a", "answer", "subject", "namespaces", "replace", "none", "end")
        self.assertEqual(output.count("prediction revisit"), 2)


if __name__ == "__main__":
    unittest.main()
