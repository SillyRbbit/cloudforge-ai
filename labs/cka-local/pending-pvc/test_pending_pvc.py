"""Fixture review, independent grading, and offline learner journeys."""

import importlib.util
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("pending_pvc_exercise", ROOT / "exercise.py")
lab = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lab)


def packet(name):
    return json.loads((ROOT / "fixtures" / "v1" / f"{name}.json").read_text())


class PacketReview(unittest.TestCase):
    def test_starting_evidence_and_workload_mount(self):
        for key in ("cove", "mesa"):
            with self.subTest(key=key):
                case = packet(key)
                claim = case["claim"]
                template = case["template"]["manifest"]
                self.assertEqual((case["id"], case["revision"]), (key, 1))
                self.assertEqual(claim["status"]["phase"], "Pending")
                self.assertNotIn("volumeName", claim["spec"])
                self.assertEqual(claim["spec"]["storageClassName"], case["storageClass"]["metadata"]["name"])
                self.assertEqual(case["storageClass"]["volumeBindingMode"], "WaitForFirstConsumer")
                self.assertEqual(template["metadata"]["namespace"], claim["metadata"]["namespace"])
                spec = template["spec"]
                self.assertEqual(spec["volumes"][0]["persistentVolumeClaim"]["claimName"], claim["metadata"]["name"])
                self.assertEqual(spec["volumes"][0]["name"], spec["containers"][0]["volumeMounts"][0]["name"])
                consumers = [pod for pod in case["pods"] if claim["metadata"]["name"] in pod["claims"]]
                self.assertEqual(case["events"][0]["reason"], "WaitForFirstConsumer")
                if key == "cove":
                    self.assertEqual(consumers, [])
                    self.assertNotIn("nodeName", spec)
                    self.assertIn("ready to launch", case["template"]["provenance"])
                else:
                    self.assertEqual([pod["name"] for pod in consumers], [template["metadata"]["name"]])
                    self.assertEqual(consumers[0]["nodeName"], spec["nodeName"])
                    self.assertIn("before admission", case["template"]["provenance"])
                    hosts = [node for node in case["nodes"] if node["name"] == spec["nodeName"] and node["ready"]]
                    self.assertEqual(len(hosts), 1)
                    hostname = hosts[0]["labels"]["kubernetes.io/hostname"]
                    self.assertNotEqual(hostname, spec["nodeName"])
                    after = case["followup"]
                    self.assertIn(f"kubernetes.io/hostname={hostname}", after["transition"])
                    self.assertEqual(after["pod"]["nodeName"], hosts[0]["name"])
                    self.assertNotEqual(after["pod"]["uid"], consumers[0]["uid"])

    def test_followup_and_retained_volume_have_distinct_claim_uids(self):
        for key in ("cove", "mesa"):
            case = packet(key)
            follow = case["followup"]
            identity = case["claim"]["metadata"]
            self.assertEqual(follow["claim"]["metadata"], identity)
            self.assertIn(identity["name"], follow["pod"]["claims"])
            self.assertEqual(len(follow["volumes"]), 2)
            current, stale = sorted(follow["volumes"], key=lambda pv: pv["status"]["phase"])
            self.assertEqual(current["spec"]["claimRef"], identity)
            self.assertEqual(current["metadata"]["name"], follow["claim"]["spec"]["volumeName"])
            self.assertEqual(stale["spec"]["persistentVolumeReclaimPolicy"], "Retain")
            old = stale["spec"]["claimRef"]
            self.assertEqual((old["namespace"], old["name"]), (identity["namespace"], identity["name"]))
            self.assertNotEqual(old["uid"], identity["uid"])
            self.assertEqual(stale["status"]["phase"], "Released")

    def test_all_diagnosis_evidence_action_combinations(self):
        for key, expected in (("cove", ("consumer", "missing", "launch")),
                              ("mesa", ("pin", "manifest", "selector"))):
            case = packet(key)
            for choices in itertools.product(lab.CAUSES, lab.EVIDENCE, lab.ACTIONS):
                with self.subTest(key=key, choices=choices):
                    result = lab.assess(case, *choices)
                    self.assertEqual([ok for _, ok, _ in result],
                                     [answer == correct for answer, correct in zip(choices, expected)])

    def test_each_binding_link_is_required(self):
        for broken in ("forward_name", "reverse_uid", "reverse_namespace", "followup_uid", "chosen_uid"):
            with self.subTest(broken=broken):
                case = packet("mesa")
                original = case["claim"]
                claim = case["followup"]["claim"]
                current, stale = case["followup"]["volumes"]
                old_uid = stale["spec"]["claimRef"]["uid"]
                uid = original["metadata"]["uid"]
                self.assertTrue(lab.check_binding(original, claim, current, uid)[0])
                if broken == "forward_name":
                    claim["spec"]["volumeName"] = stale["metadata"]["name"]
                elif broken == "reverse_uid":
                    current["spec"]["claimRef"]["uid"] = old_uid
                elif broken == "reverse_namespace":
                    current["spec"]["claimRef"]["namespace"] = "other"
                elif broken == "followup_uid":
                    claim["metadata"]["uid"] = old_uid
                else:
                    uid = old_uid
                self.assertFalse(lab.check_binding(original, claim, current, uid)[0])


OFFLINE_LAUNCH = """
import runpy, sys
def offline(event, args):
    if event.startswith(('socket.', 'subprocess.', 'os.spawn', 'os.exec', 'os.posix_spawn')) or event == 'os.system':
        raise RuntimeError('Unexpected external operation: ' + event)
sys.addaudithook(offline)
runpy.run_path(sys.argv[1], run_name='__main__')
"""


class LearnerJourneys(unittest.TestCase):
    def run_case(self, answers):
        with tempfile.TemporaryDirectory() as directory:
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-c", OFFLINE_LAUNCH, str(ROOT / "exercise.py")],
                cwd=directory, env={"HOME": directory, "PATH": ""}, timeout=5,
                input="\n".join(answers.split()) + "\n", text=True, capture_output=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(list(Path(directory).iterdir()), [])
        return proc.stdout

    def test_both_correct_paths_with_reordered_and_repeated_cards(self):
        for answers, case in (("1 1 5 2 3 4 6 1 7 1 1 1 2 2", "cove"),
                              ("2 4 5 6 2 1 3 1 7 2 2 2 1 1", "mesa")):
            with self.subTest(case=case):
                out = self.run_case(answers)
                self.assertIn(lab.TICKET, out)
                for card in lab.CARDS.values():
                    self.assertIn(f"[snapshot exercise · synthetic] {card}", out)
                self.assertEqual(out.count(f"All Pods in {case}-stock at ticket time"), 2)
                self.assertIn("[snapshot exercise] 3/3 choices supported.", out)
                self.assertIn("[snapshot exercise · synthetic follow-up]", out)
                self.assertIn("[snapshot exercise] Binding identity — supported", out)

    def test_waiting_longer_and_dropping_required_placement(self):
        for action, reason in (("3", "Waiting alone"), ("5", "loses the required host placement")):
            out = self.run_case(f"2 7 2 2 {action}")
            self.assertIn(reason, out)
            self.assertIn("kubernetes.io/hostname=mesa-east", out)
            self.assertIn("[snapshot exercise] 2/3", out)
            self.assertNotIn("synthetic follow-up", out)
            self.assertNotIn("stock-disk-", out)

    def test_pending_alone_and_driver_blame_are_independent_of_action(self):
        out = self.run_case("2 7 3 4 2 1 1")
        self.assertIn("Diagnosis — revisit", out)
        self.assertIn("no evidence of a driver failure", out)
        self.assertIn("Decisive evidence — revisit", out)
        self.assertIn("Smallest effective action — supported", out)
        self.assertIn("[snapshot exercise] 1/3", out)
        self.assertIn("Binding identity — supported", out)

    def test_stale_pv_or_wrong_uid_cannot_verify_binding(self):
        for pv, uid in (("1", "1"), ("1", "2"), ("2", "1")):
            out = self.run_case(f"1 7 1 1 1 {pv} {uid}")
            self.assertIn("[snapshot exercise] 3/3", out)
            self.assertIn("Binding identity — revisit", out)
            self.assertIn("A claim name can be reused", out)

    def test_invalid_input_and_quit(self):
        out = self.run_case("? 1 q")
        self.assertIn("Enter a number from 1 to 2", out)
        self.assertIn("Closed snapshot exercise", out)
        self.assertNotIn("choices supported", out)


if __name__ == "__main__":
    unittest.main()
