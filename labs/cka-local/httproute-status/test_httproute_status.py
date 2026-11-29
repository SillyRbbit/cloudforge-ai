import importlib.util
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("httproute_exercise", ROOT / "exercise.py")
lab = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lab)


def packet(name):
    return json.loads((ROOT / "fixtures" / "v1" / (name + ".json")).read_text())


class PacketReview(unittest.TestCase):
    def test_objects_and_current_conditions_agree(self):
        for case_id in ("birch", "cedar"):
            case = packet(case_id)
            route = case["route"]
            listener = case["listener"]
            rule = route["spec"]["rules"][0]
            parent, = route["spec"]["parentRefs"]
            backend, = rule["backendRefs"]
            self.assertEqual((case["id"], case["revision"]), (case_id, 1))
            self.assertEqual(parent["sectionName"], listener["name"])
            self.assertEqual(f"{parent['namespace']}/{parent['name']}", case["assignment"]["gateway"])
            self.assertIn(listener["hostname"], route["spec"]["hostnames"])
            self.assertEqual(rule["matches"][0]["path"], {"type": "Exact", "value": "/inventory"})
            self.assertEqual(case["service"]["metadata"], {k: backend[k] for k in ("name", "namespace")})
            self.assertEqual(case["service"]["spec"]["ports"][0]["port"], backend["port"])
            admitted, permitted = lab.evaluate(case)
            self.assertEqual(admitted, {"ledger"} if case_id == "birch" else {"ledger", "reports"})
            self.assertEqual(permitted, case_id == "birch")
            for moment, row in case["status"].items():
                self.assertEqual(row["controllerName"], case["assignment"]["controller"])
                self.assertEqual(row["parentRef"], parent)
                self.assertEqual([c["type"] for c in row["conditions"]], ["Accepted", "ResolvedRefs"])
                for cond in row["conditions"]:
                    expected = route["metadata"]["generation"] - int(moment == "archive")
                    self.assertEqual(cond["observedGeneration"], expected)
                    fault = moment == "ticket" and cond["type"] == (
                        "Accepted" if case_id == "birch" else "ResolvedRefs")
                    reason = {"Accepted": "NotAllowedByListeners", "ResolvedRefs": "RefNotPermitted"}
                    self.assertEqual(cond["reason"], reason[cond["type"]] if fault else cond["type"])
                    self.assertEqual(cond["status"], "False" if fault else "True")

    def test_assessment_combination_matrix(self):
        for key, fault, fix in (("birch", "Accepted", "label"), ("cedar", "ResolvedRefs", "grant")):
            case = packet(key)
            for cause, citation, action in itertools.product(
                    lab.CAUSES, lab.status_choices(case, "ticket"), lab.ACTIONS):
                with self.subTest(key=key, cause=cause, citation=citation, action=action):
                    rows, effective = lab.assess(case, cause, citation, action)
                    self.assertEqual([ok for _, ok, _ in rows],
                                     [cause == fault, citation == ("ticket", fault), action == fix])
                    self.assertEqual(effective, action == fix or (key == "birch" and action == "all"))
            self.assertEqual(case, packet(key))

    def test_grant_requires_exact_source_and_target(self):
        for location, field, wrong in (
                ("metadata", "namespace", "reports"),
                ("from", "namespace", "ledger"), ("from", "kind", "Gateway"), ("from", "group", ""),
                ("to", "name", "archive-api"), ("to", "kind", "Secret"), ("to", "group", lab.GROUP)):
            case = packet("birch")
            grant = case["grants"][0]
            entry = grant["metadata"] if location == "metadata" else grant["spec"][location][0]
            entry[field] = wrong
            self.assertFalse(lab.evaluate(case)[1], (location, field))

    def test_control_plane_proof_requires_intended_parent_controller_and_generation(self):
        for key in ("sectionName", "namespace", "name", "controller", "generation", "status"):
            case = packet("cedar")
            status = case["status"]["followup"]
            selection = ("followup", "ResolvedRefs")
            self.assertTrue(lab.cited(case, selection, "followup", "ResolvedRefs", "True"))
            if key == "generation":
                status["conditions"][1]["observedGeneration"] -= 1
            elif key == "controller":
                status["controllerName"] = "training.example.test/other"
            elif key == "status":
                status["conditions"][1]["status"] = "Unknown"
            else:
                status["parentRef"][key] = "other"
            self.assertFalse(lab.cited(case, selection, "followup", "ResolvedRefs", "True"), key)


OFFLINE = """
import runpy, sys
def offline(event, args):
    if event.startswith(('socket.', 'subprocess.', 'os.exec', 'os.spawn', 'os.posix_spawn')) or event == 'os.system':
        raise RuntimeError('External operation: ' + event)
sys.addaudithook(offline)
runpy.run_path(sys.argv[1], run_name='__main__')
"""


class LearnerFlow(unittest.TestCase):
    def run_cli(self, answers):
        with tempfile.TemporaryDirectory() as temp:
            proc = subprocess.run([sys.executable, "-I", "-B", "-c", OFFLINE, str(ROOT / "exercise.py")],
                                  cwd=temp, env={"PATH": "", "HOME": temp}, text=True, capture_output=True,
                                  input="\n".join(answers.split()) + "\n", timeout=5)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(list(Path(temp).iterdir()), [])
        return proc.stdout

    def test_both_complete_paths_with_reordered_and_reopened_cards(self):
        for answers in ("1 6 1 2 3 4 5 6 7 1 3 1 3 4 1", "2 3 4 5 6 2 1 6 7 2 4 2 3 4 1"):
            out = self.run_cli(answers)
            self.assertIn(lab.TICKET, out)
            for card in lab.CARDS.values():
                self.assertIn(f"[snapshot exercise · synthetic] {card}", out)
            self.assertEqual(out.count("[snapshot exercise · synthetic] " + lab.CARDS["status"]), 2)
            for kind in ("Accepted", "ResolvedRefs", "Application evidence"):
                self.assertIn(f"[snapshot exercise] {kind} — supported", out)
            self.assertIn("[snapshot exercise] 3/3", out)
            self.assertIn("GET /inventory", out)
            self.assertIn("Host: inventory.example.test", out)
            self.assertIn("Namespaces admitted in this packet: ledger, reports", out)

    def test_swapped_repairs_and_grant_in_wrong_namespace(self):
        for answers in ("1 7 1 3 2", "2 7 2 4 1", "2 7 2 4 3", "2 7 2 4 4"):
            out = self.run_cli(answers)
            self.assertIn("[snapshot exercise] 2/3", out)
            self.assertIn("Narrowest effective repair — revisit", out)
            self.assertNotIn("[snapshot exercise · synthetic follow-up]", out)

    def test_overbroad_but_effective_listener_change(self):
        out = self.run_cli("1 7 1 3 4 3 4 1")
        self.assertIn("[snapshot exercise] 2/3", out)
        self.assertIn("Allowing all namespaces also admits sandbox", out)
        self.assertIn("Namespaces admitted in this packet: ledger, reports, sandbox", out)
        self.assertIn("Application evidence — supported", out)

    def test_stale_citations_and_an_unproven_application_response(self):
        out = self.run_cli("2 7 2 2 2 1 2 2")
        self.assertIn("[snapshot exercise] 2/3", out)
        self.assertIn("The archived observation predates", out)
        for kind in ("Decisive condition", "Accepted", "ResolvedRefs", "Application evidence"):
            self.assertIn(f"[snapshot exercise] {kind} — revisit", out)

    def test_quit_without_grade(self):
        out = self.run_cli("? 1 q")
        self.assertIn("Enter 1 through 2", out)
        self.assertIn("Closed snapshot exercise", out)
        self.assertNotIn("choices supported", out)


if __name__ == "__main__":
    unittest.main()
