import copy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from exercise import asset_trace, disposition, load_case


CLI = Path(__file__).resolve().with_name("exercise.py")
# Case, assess, asset, lifecycle, initial disposition, predicted proof, request later, final disposition.
RETAIN = ["1", "7", "2", "2", "2", "1", "1", "2"]
DELETE = ["2", "7", "1", "1", "1", "2", "1", "3"]


def play(answers):
    with tempfile.TemporaryDirectory() as directory:
        run = subprocess.run([sys.executable, "-IB", str(CLI)], cwd=directory,
                             input="\n".join(answers) + "\n", text=True,
                             capture_output=True, timeout=5, check=True)
    return run.stdout


class FixtureEvidence(unittest.TestCase):
    def test_contract(self):
        a, b = (load_case(key) for key in "ab")
        self.assertEqual(a["ticket"], b["ticket"])
        for case in (a, b):
            original, historical = case["binding"], case["archive"]
            self.assertEqual(case["revision"], 1)
            for key in ("name", "namespace"):
                self.assertEqual(original["pvc"]["metadata"][key], historical["pvc"]["metadata"][key])
            self.assertNotEqual(original["pvc"]["metadata"]["uid"], historical["pvc"]["metadata"]["uid"])
            self.assertNotEqual(original["pv"]["spec"]["csi"]["volumeHandle"],
                                historical["pv"]["spec"]["csi"]["volumeHandle"])
            self.assertLess(original["at"], case["first"]["kubernetes"]["at"])
            self.assertLess(case["first"]["inventory"]["at"], case["later"]["inventory"]["at"])
            self.assertEqual(case["first"]["kubernetes"]["pvcLookup"]["result"], "NotFound")
        self.assertEqual(a["storageClass"]["reclaimPolicy"], "Delete")
        self.assertLess(a["history"][0]["at"], a["binding"]["at"])

    def test_binding_requires_both_links(self):
        for path in (("pvc", "spec", "volumeName"), ("pv", "spec", "claimRef", "uid")):
            binding = load_case("a")["binding"]
            node = binding
            for part in path[:-1]:
                node = node[part]
            node[path[-1]] = "someone-else"
            with self.assertRaises(ValueError):
                asset_trace(binding)

    def test_delete_requires_exact_evidence(self):
        case = load_case("b")
        self.assertEqual(disposition(case, case["first"]), "pending")
        self.assertEqual(disposition(case, case["later"]), "deleted")
        for path, value in [
            (("inventory", "authoritative"), False),
            (("inventory", "lookups", 1, "driver"), "other-driver"),
            (("inventory", "lookups", 1, "result"), "Timeout"),
            (("inventory", "lookups", 1, "volumeHandle"), "archived-handle"),
            (("kubernetes", "pvLookup", "result"), "Found"),
            (("kubernetes", "provisionerReceipt"), {}),
            (("kubernetes", "provisionerReceipt", "pvUID"), "stale-uid"),
        ]:
            with self.subTest(path=path):
                packet = copy.deepcopy(case["later"])
                node = packet
                for part in path[:-1]:
                    node = node[part]
                node[path[-1]] = value
                self.assertEqual(disposition(case, packet), "pending")

    def test_retained_requires_original_released_pv_and_present_asset(self):
        case = load_case("a")
        self.assertEqual(disposition(case, case["first"]), "retained")
        for key, value in [("uid", "old"), ("phase", "Bound"), ("deletionTimestamp", "09:03")]:
            packet = copy.deepcopy(case["later"])
            packet["kubernetes"]["pvLookup"][key] = value
            self.assertEqual(disposition(case, packet), "pending")
        case["later"]["inventory"]["lookups"].pop()
        self.assertEqual(disposition(case, case["later"]), "pending")


class LearnerFlow(unittest.TestCase):
    def test_retain_handoff(self):
        out = play(RETAIN)
        self.assertIn("[snapshot exercise] Close as retained for owner handoff", out)
        self.assertIn("neither data readability nor a usable backup", out)

    def test_delete_pending_then_verified(self):
        out = play(DELETE)
        self.assertIn("exact backing handle is still present", out)
        self.assertIn("[snapshot exercise] Close as deletion verified", out)
        self.assertLess(out.index("Evidence prediction — correct"), out.index('"operation": "DeleteVolume"'))

    def test_class_default_over_override(self):
        out = play(RETAIN[:3] + ["1", "2", "q"])
        self.assertIn("Predicted lifecycle — revisit", out)
        self.assertIn("Selected asset — correct", out)
        self.assertIn("First disposition — correct", out)

    def test_historical_claim_is_separately_graded(self):
        for path, wrong in [(RETAIN, "1"), (DELETE, "2")]:
            out = play(path[:2] + [wrong] + path[3:5] + ["q"])
            self.assertIn("Selected asset — revisit", out)
            self.assertIn("First disposition — correct", out)

    def test_cannot_close_pending(self):
        out = play(DELETE[:4] + ["3"] + DELETE[1:])
        self.assertIn("First disposition — revisit", out)
        self.assertEqual(out.count("Close as deletion verified for the original driver"), 1)

    def test_pvc_gone_or_archived_handle_absent_is_insufficient(self):
        for wrong in ["3", "4"]:
            out = play(DELETE[:5] + [wrong, "q"])
            self.assertIn("Evidence prediction — revisit", out)
            self.assertNotIn("Later synthetic Kubernetes observation", out)

    def test_follow_up_and_closure_require_explicit_choices(self):
        for path in (RETAIN, DELETE):
            out = play(path[:6] + ["q"])
            self.assertNotIn("Later synthetic Kubernetes observation", out)
            out = play(path[:7] + ["q"])
            self.assertIn("Later synthetic Kubernetes observation", out)
            self.assertNotIn("Later disposition — correct", out)

    def test_can_revisit_cards_in_arbitrary_order(self):
        out = play(DELETE[:1] + ["6", "2", "3", "1", "5", "4", "6"] + DELETE[1:])
        self.assertEqual(out.count("[snapshot exercise] First storage inventory"), 2)
        self.assertIn("[snapshot exercise] Close as deletion verified", out)

    def test_existence_does_not_verify_backup(self):
        out = play(RETAIN[:-1] + ["4", "2"])
        self.assertIn("Later disposition — revisit", out)
        self.assertIn("neither data readability nor a usable backup", out)


if __name__ == "__main__":
    unittest.main()
