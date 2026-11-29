from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import unittest

from exercise import PREFIX, grade, load_case, matching_job, ready, reconciled

CLI = Path(__file__).resolve().with_name("exercise.py")
TICKET = "I changed the inventory Report from summary to detail, but the detail Job never appeared."


def run_cli(*answers):
    return subprocess.run([sys.executable, "-I", "-B", str(CLI)], cwd=CLI.parent.parent,
                          input="\n".join(answers) + "\n", capture_output=True, text=True,
                          check=True, timeout=5).stdout


class PacketReview(unittest.TestCase):
    def test_baseline_and_followup_proof(self):
        for letter in ("a", "b"):
            p = load_case(letter)
            self.assertEqual((p["id"], p["revision"], p["ticket"]), ("inventory-"+letter, 1, TICKET))
            self.assertEqual(p["crd"]["enum"], ["summary", "detail"])
            self.assertEqual(p["discovery"]["groupVersion"], p["crd"]["servedVersion"])
            before, now, follow = (p[key] for key in ("baseline", "incident", "followup"))
            self.assertLess(before["time"], p["update"]["time"])
            self.assertLess(p["update"]["time"], now["time"])
            self.assertLess(now["time"], follow["time"])
            baseline = before["report"]["metadata"]
            for snap in (before, now, follow):
                meta = snap["report"]["metadata"]
                self.assertEqual((meta["name"], meta["namespace"], meta["uid"]),
                                 ("inventory", "warehouse", baseline["uid"]))
                self.assertTrue(set(j["metadata"]["name"] for j in before["jobs"])
                                <= {j["metadata"]["name"] for j in snap["jobs"]})
            self.assertTrue(reconciled(before, "summary"))
            self.assertFalse(reconciled(now, "detail"))
            self.assertTrue(reconciled(follow, "detail"))
            self.assertEqual(follow["report"]["metadata"]["generation"], 2)
            self.assertEqual(sum(matching_job(follow["report"], j) for j in follow["jobs"]), 1)
            self.assertEqual(follow["deployment"]["status.availableReplicas"], 1)

    def test_rejected_update_leaves_ready_summary(self):
        p = load_case("a")
        self.assertEqual(p["update"]["request"]["body"]["spec"]["mode"], "details")
        self.assertEqual((p["update"]["response"]["http"], p["update"]["response"]["field"]), (422, "spec.mode"))
        self.assertEqual(p["baseline"]["report"], p["incident"]["report"])
        self.assertTrue(reconciled(p["incident"], "summary"))
        self.assertEqual(p["baseline"]["deployment"], p["incident"]["deployment"])
        self.assertEqual(p["incident"]["deployment"], p["followup"]["deployment"])

    def test_accepted_update_and_controller_only_repair(self):
        p = load_case("b")
        now, later = p["incident"], p["followup"]
        self.assertEqual(p["update"]["response"]["http"], 200)
        self.assertEqual(p["update"]["request"]["body"]["spec"], now["report"]["spec"])
        self.assertEqual(now["report"]["metadata"]["generation"], 2)
        self.assertEqual(now["report"]["status"]["conditions"][0]["observedGeneration"], 1)
        self.assertEqual((p["approvedControllerReplicas"], now["deployment"]["spec.replicas"],
                          later["deployment"]["spec.replicas"]), (1, 0, 1))
        self.assertEqual(now["report"]["spec"], later["report"]["spec"])
        self.assertEqual(now["report"]["metadata"], later["report"]["metadata"])

    def test_each_required_condition_and_job_field(self):
        snap = load_case("b")["followup"]
        report = snap["report"]
        correct, = [j for j in snap["jobs"] if matching_job(report, j)]
        other, = [j for j in snap["jobs"] if j["metadata"]["annotations"][PREFIX+"mode"] == "detail"
                  and not matching_job(report, j)]
        self.assertEqual(other["metadata"]["annotations"], correct["metadata"]["annotations"])
        self.assertNotEqual(other["metadata"]["ownerReferences"][0]["uid"], report["metadata"]["uid"])
        for field, value in (("type", "Available"), ("status", "False"), ("observedGeneration", 1)):
            edited = deepcopy(report)
            edited["status"]["conditions"][0][field] = value
            self.assertFalse(ready(edited))
        for field, value in (("mode", "summary"), ("generation", "1")):
            edited = deepcopy(correct)
            edited["metadata"]["annotations"][PREFIX+field] = value
            self.assertFalse(matching_job(report, edited))
        edited = deepcopy(correct)
        edited["metadata"]["ownerReferences"][0]["uid"] = other["metadata"]["ownerReferences"][0]["uid"]
        self.assertFalse(matching_job(report, edited))
        self.assertFalse(reconciled({**snap, "jobs":[other]}, "detail"))


class Grading(unittest.TestCase):
    def test_independent_grades_for_all_choices(self):
        for letter, stored, reason, repair, other_repair in (
                ("a", "no", "enum", "correct", "restore"), ("b", "yes", "lag", "restore", "correct")):
            p = load_case(letter)
            good = [stored, "no", reason, repair, "current", "owned"]
            self.assertTrue(all(ok for _, ok, _ in grade(p, *good)))
            for i, wrong in enumerate(["no" if stored == "yes" else "yes", "yes", "discovery",
                                       other_repair, "previous", "other"]):
                with self.subTest(letter=letter, field=i):
                    answers = good.copy()
                    answers[i] = wrong
                    self.assertEqual([ok for _, ok, _ in grade(p, *answers)], [n != i for n in range(6)])

    def test_http_success_and_discovery_do_not_establish_reconciliation(self):
        p = load_case("b")
        for evidence in ("http", "discovery"):
            results = grade(p, "yes", "yes", evidence, "restore", "current", "owned")
            self.assertEqual([ok for _, ok, _ in results], [True, False, False, True, True, True])


class Terminal(unittest.TestCase):
    def test_card_navigation_then_corrected_submission(self):
        output = run_cli("a", "jobs", "controller", "crd", "update", "report", "jobs", "answer",
                         "no", "no", "enum", "correct", "current", "owned")
        self.assertEqual(output.count("| Jobs in the Report namespace"), 2)
        self.assertEqual(output.count("| correct |"), 6)
        self.assertIn('"http": 422', output)
        proof = output.split("synthetic follow-up")[1]
        self.assertIn("corrected PATCH", proof)
        self.assertIn("report-run-m43", proof)
        self.assertEqual(proof.count("matches the recovered Report"), 1)

    def test_stale_condition_wrong_owner_then_retry(self):
        output = run_cli("b", "answer", "yes", "yes", "http", "correct", "previous", "other", "retry",
                         "report", "update", "answer", "yes", "no", "lag", "restore", "current", "owned")
        self.assertEqual(output.count("| revisit |"), 5)
        self.assertIn('"http": 200', output)
        self.assertIn("saved Report spec was untouched", output.split("synthetic follow-up")[1])

    def test_withhold_followup_until_proof(self):
        for extra in ((), ("current",), ("current", "other", "end")):
            output = run_cli("b", "answer", "yes", "no", "lag", "restore", *extra)
            self.assertNotIn("synthetic follow-up", output)
            self.assertNotIn("report-run-m43", output)


if __name__ == "__main__":
    unittest.main()
