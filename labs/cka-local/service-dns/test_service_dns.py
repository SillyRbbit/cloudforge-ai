"""Review the v1 packets, grade matrix, and the CLI's offline learner paths."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


LAB = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("service_dns_exercise", LAB / "exercise.py")
exercise = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(exercise)


def packet(name):
    return json.loads((LAB / "fixtures" / "v1" / f"{name}.json").read_text())


class FixtureReview(unittest.TestCase):
    def test_search_queries_are_consistent_with_each_pod_and_resolver(self):
        for name, policy, configured, app_key in (
            ("quay", "ClusterFirst", "10.96.0.10", "short"),
            ("ridge", "Default", "192.0.2.53", "qualified"),
        ):
            with self.subTest(name=name):
                case = packet(name)
                client = case["client"]
                service = case["service"]
                short, qualified, direct = (case["lookups"][key] for key in ("short", "qualified", "direct"))
                absolute = f"{service['name']}.{service['namespace']}.svc.{case['cluster_domain']}."
                self.assertEqual((case["id"], case["revision"]), (name, 1))
                self.assertFalse(client["hostNetwork"])
                self.assertEqual((client["dnsPolicy"], client["application_lookup"]), (policy, app_key))
                self.assertEqual(case["resolv_conf"][0], "nameserver " + configured)
                self.assertEqual(short["resolver"], qualified["resolver"])
                self.assertEqual(qualified["resolver"], configured)
                search = case["resolv_conf"][1].split()[1:]
                self.assertEqual(short["qnames"], [f"inventory.{suffix}." for suffix in search] + ["inventory."])
                self.assertNotIn(absolute, short["qnames"])
                self.assertEqual((short["rcode"], short["answers"]), ("NXDOMAIN", []))
                for row in (qualified, direct):
                    self.assertEqual((row["input"], row["qnames"]), (absolute, [absolute]))
                self.assertEqual(direct["resolver"], case["cluster_dns"])
                self.assertEqual((direct["rcode"], direct["answers"]), ("NOERROR", [service["clusterIP"]]))
                if name == "quay":
                    self.assertEqual(qualified, direct)
                else:
                    self.assertNotEqual(configured, direct["resolver"])
                    self.assertEqual((qualified["rcode"], qualified["answers"]), ("NXDOMAIN", []))

    def test_all_choices_are_graded_independently_in_both_packets(self):
        from itertools import product

        for name in ("quay", "ridge"):
            case = packet(name)
            valid_lookups = {"qualified", "direct"} if name == "quay" else {"direct"}
            finding = "name" if name == "quay" else "resolver"
            repair = "qualify" if name == "quay" else "policy"
            for choices in product(exercise.LOOKUPS, exercise.CAUSES, exercise.OBSERVATIONS, exercise.CHANGES):
                with self.subTest(case=name, choices=choices):
                    lookup, cause, observed, change = choices
                    results = exercise.assess(case, *choices)
                    self.assertEqual([ok for _, ok, _ in results],
                                     [lookup in valid_lookups, cause == finding, observed == finding, change == repair])
                    self.assertTrue(all(feedback.strip() for _, _, feedback in results))


# Run the actual CLI with network/process execution forbidden, even if tools exist on the host.
OFFLINE_MAIN = """
import runpy, sys
def offline(event, args):
    if event.startswith(('socket.', 'subprocess.', 'os.spawn', 'os.exec', 'os.posix_spawn')) or event == 'os.system':
        raise RuntimeError('External operation during snapshot exercise: ' + event)
sys.addaudithook(offline)
runpy.run_path(sys.argv[1], run_name='__main__')
"""


class LearnerJourney(unittest.TestCase):
    def run_cli(self, answers):
        with tempfile.TemporaryDirectory() as temp:
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-c", OFFLINE_MAIN, str(LAB / "exercise.py")],
                input="\n".join(answers) + "\n", cwd=temp, env={"PATH": "", "HOME": temp},
                capture_output=True, text=True, timeout=8,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(list(Path(temp).iterdir()), [])
            return proc.stdout

    def test_quay_inspect_all_cards_then_qualify(self):
        out = self.run_cli("1 1 2 3 4 5 6 2 7 2 1 1 1".split())
        for expected in (exercise.TICKET, "reports/reporting", "dnsPolicy: ClusterFirst",
                         "nameserver 10.96.0.10", "stock/inventory", "ClusterIP 10.96.42.17",
                         "A inventory.reports.svc.cluster.local. -> NXDOMAIN",
                         "A inventory.stock.svc.cluster.local. -> NOERROR 10.96.42.17",
                         "[snapshot exercise] 4/4 choices supported", "TCP/8080"):
            self.assertIn(expected, out)
        self.assertEqual(out.count("reports/reporting /etc/resolv.conf"), 2)

    def test_ridge_compare_resolvers_then_change_client_policy(self):
        out = self.run_cli("2 1 2 3 5 6 7 3 2 2 2".split())
        for expected in (exercise.TICKET, "dnsPolicy: Default", "nameserver 192.0.2.53",
                         "A inventory.stock.svc.cluster.local. -> NXDOMAIN",
                         "A inventory.stock.svc.cluster.local. -> NOERROR 10.96.42.17",
                         "With ClusterFirst, the replacement client", "[snapshot exercise] 4/4"):
            self.assertIn(expected, out)

    def test_each_repair_in_the_wrong_case(self):
        for answers, reason in (("1 7 2 1 1 2", "already uses ClusterFirst"),
                                ("2 7 3 2 2 1", "gives NXDOMAIN")):
            with self.subTest(answers=answers):
                out = self.run_cli(answers.split())
                self.assertIn("Smallest effective change — revisit", out)
                self.assertIn(reason, out)
                self.assertIn("[snapshot exercise] 3/4", out)

    def test_coredns_diagnosis_despite_successful_direct_query(self):
        out = self.run_cli("2 6 7 3 3 2 2".split())
        self.assertIn("Diagnosis — revisit", out)
        self.assertIn("Cluster DNS at 10.96.0.10 returned 10.96.42.17 to this Pod", out)
        self.assertIn("Decisive observation — supported", out)
        self.assertIn("[snapshot exercise] 3/4", out)

    def test_repeating_failure_and_citing_inventory_do_not_isolate_the_fault(self):
        out = self.run_cli("2 7 2 2 3 2".split())
        self.assertIn("Diagnostic lookup — revisit", out)
        self.assertIn("Decisive observation — revisit", out)
        self.assertIn("The inventory gives the expected address", out)
        self.assertIn("[snapshot exercise] 2/4", out)

    def test_invalid_input_and_quit_do_not_grade(self):
        out = self.run_cli(["?", "1", "q"])
        self.assertIn("Enter 1 through 2", out)
        self.assertIn("Closed snapshot exercise", out)
        self.assertNotIn("choices supported", out)


if __name__ == "__main__":
    unittest.main()
