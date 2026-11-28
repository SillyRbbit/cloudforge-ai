"""Run with python3 -B -m unittest discover -s labs/cka-local/container-logs."""
import json
import subprocess
import sys
import tempfile
import unittest

import exercise


class SnapshotExerciseTests(unittest.TestCase):
    def journey(self, answers):
        with tempfile.TemporaryDirectory() as folder:
            # Exercise the entry point from outside the repository without a profile or kubectl.
            result = subprocess.run(
                [sys.executable, "-B", exercise.__file__], cwd=folder,
                env={"PATH": "", "PYTHONIOENCODING": "utf-8"},
                input="\n".join(map(str, answers)) + "\n",
                capture_output=True, text=True, check=True, timeout=5,
            )
        return result.stdout

    def test_harbor_identify_exact_previous_line(self):
        out = self.journey([1, 1, 2, 2, 1, 2, 1])
        self.assertIn("snapshot exercise", out)
        self.assertIn("-c api --previous", out)
        self.assertIn("You cited api/previous · 10:02:04Z FATAL", out)
        self.assertEqual(out.count("— Correct."), 3)

    def test_orchard_cite_missing_output_and_limit_conclusion(self):
        out = self.journey([2, 1, 2, 2, 1, 1, 3])
        self.assertIn("Snapshot availability — Previous API output unavailable", out)
        self.assertEqual(out.count("— Correct."), 3)

    def test_healthy_collector_and_current_api_in_both_cases(self):
        for ticket in (1, 2):
            for container in (1, 2):
                with self.subTest(ticket=ticket, container=container):
                    out = self.journey([ticket, container, 1, 2, 1, 1, 2])
                    self.assertIn("Stream — Revisit.", out)
                    self.assertIn("Observation — Revisit.", out)
                    self.assertIn("Conclusion — Revisit.", out)

    def test_review_multiple_streams_and_grade_dimensions_independently(self):
        # Inspect API/previous then collector/current. Submit the correct stream
        # but cite the collector warning and claim the cause is unknown.
        out = self.journey([1, 1, 2, 1, 2, 1, 2, 1, 3, 3])
        self.assertIn("Stream — Correct.", out)
        self.assertIn("You cited collector/current · 10:01:50Z WARN", out)
        self.assertIn("Observation — Revisit.", out)
        self.assertIn("Conclusion — Revisit.", out)

    def test_generic_exit_and_absence_do_not_support_a_specific_cause(self):
        out = self.journey([2, 1, 2, 2, 1, 1, 1])
        self.assertIn("Stream — Correct.", out)
        self.assertIn("Observation — Correct.", out)
        self.assertIn("Conclusion — Revisit.", out)

    def test_collector_previous_differs_from_unavailable_api_previous(self):
        out = self.journey([2, 2, 2, 1, 1, 2, 2, 2, 2, 3])
        self.assertIn("No previous instance in the Pod status", out)
        self.assertIn("Previous API output unavailable", out)
        self.assertEqual(out.count("— Correct."), 3)

    def test_invalid_choice_and_quit_before_submission(self):
        out = self.journey(["0", "hello", 1, "q"])
        self.assertIn("Enter a number from 1 to 2", out)
        self.assertIn("Pod-status snapshot", out)
        self.assertIn("Exercise closed", out)
        self.assertNotIn("Decisive evidence", out)

    def test_case_inventory_and_rubric_references(self):
        for name in exercise.CASES:
            case = json.loads((exercise.FIXTURES / (name.lower() + ".json")).read_text())
            self.assertEqual((case["case"], case["revision"]), (name, 1))
            self.assertEqual(set(case["logs"]), {"api/current", "api/previous", "collector/current", "collector/previous"})
            self.assertEqual(case["containers"]["api"]["restarts"], 1)
            self.assertEqual(case["containers"]["collector"]["restarts"], 0)
            self.assertTrue(all(status["ready"] for status in case["containers"].values()))
            self.assertIn(case["answer"]["conclusion"], exercise.CONCLUSIONS)
            self.assertIn((exercise.TARGET, case["answer"]["line"]), exercise.observations(case, exercise.TARGET))
