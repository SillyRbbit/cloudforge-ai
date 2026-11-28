from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from labs.ai_local.eval_gate.__main__ import DATA, main
from labs.ai_local.eval_gate.gate import METRICS, InvalidReport, compare, decreased, load


BASE = "body-only"
CANDIDATE = "title-weighted"


def case_at(data, key):
    return next(case for case in data["cases"] if case["id"] == key)


def retotal(data):
    for name in (BASE, CANDIDATE):
        rows = [case["runs"][name]["metrics"] for case in data["cases"]]
        for metric in METRICS:
            data["totals"][name][metric] = {
                field: sum(row[metric][field] for row in rows) for field in ("numerator", "denominator")
            }


class EvalGateTests(unittest.TestCase):
    def setUp(self):
        self.blocked = load(DATA / "blocked.json")
        self.passing = load(DATA / "passing.json")

    def test_same_pooled_gain_has_different_release_decisions(self):
        blocked = compare(self.blocked, BASE, CANDIDATE)
        passing = compare(self.passing, BASE, CANDIDATE)
        self.assertEqual(blocked["pooled_grounded_coverage"], passing["pooled_grounded_coverage"])
        self.assertEqual(passing["pooled_grounded_coverage"], {
            BASE: {"numerator": 3, "denominator": 6},
            CANDIDATE: {"numerator": 4, "denominator": 6},
        })
        self.assertEqual(passing["status"], "pass")
        self.assertEqual(blocked["status"], "blocked")
        finding, = blocked["findings"]
        self.assertEqual((finding["rule"], finding["case_id"]), ("case_coverage_decreased", "resume"))
        self.assertEqual(finding["baseline"]["extracts"][0]["id"], "P02.1")
        self.assertEqual(finding["candidate"]["extracts"][0]["id"], "P01.1")

    def test_pooled_decrease_and_exact_fraction_comparison(self):
        result = compare(self.blocked, CANDIDATE, BASE)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual([finding["rule"] for finding in result["findings"]],
                         ["pooled_coverage_decreased", "case_coverage_decreased", "case_coverage_decreased"])
        large = 2 ** 54
        self.assertTrue(decreased((large - 1, large), (large - 2, large)))
        self.assertFalse(decreased((1, 3), (2, 6)))

    def test_zero_denominator_and_lost_abstention(self):
        disposal = case_at(self.passing, "disposal")
        self.passing["cases"] = [disposal]
        retotal(self.passing)
        accepted = compare(self.passing, BASE, CANDIDATE)
        self.assertEqual(accepted["pooled_grounded_coverage"][BASE], {"numerator": 0, "denominator": 0})
        self.assertEqual(accepted["status"], "pass")

        run = disposal["runs"][CANDIDATE]
        run["answer"] = {
            "decision": "answer", "reason": "The candidate guessed a duration.",
            "extracts": [{"id": "P04.1", "passage_id": "P04", "text": "Keep it for five years."}],
        }
        run["metrics"]["abstention_accuracy"]["numerator"] = 0
        run["metrics"]["citation_precision"]["denominator"] = 1
        retotal(self.passing)
        outcome = compare(self.passing, BASE, CANDIDATE)
        finding, = outcome["findings"]
        self.assertEqual(outcome["status"], "blocked")
        self.assertEqual((finding["rule"], finding["case_id"]), ("lost_abstention", "disposal"))
        self.assertEqual(finding["baseline"]["decision"], "abstain")
        self.assertEqual(finding["candidate"]["decision"], "answer")

    def test_missing_selected_configuration_or_missing_case_result(self):
        with self.assertRaisesRegex(InvalidReport, "missing a selected configuration"):
            compare(self.passing, BASE, "unknown")
        with self.assertRaisesRegex(InvalidReport, "distinct"):
            compare(self.passing, BASE, BASE)
        del case_at(self.passing, "resume")["runs"][CANDIDATE]
        with self.assertRaisesRegex(InvalidReport, "Missing result for Case 'resume'"):
            compare(self.passing, BASE, CANDIDATE)

    def test_empty_cases_and_duplicate_ids(self):
        self.passing["cases"].append(deepcopy(self.passing["cases"][0]))
        with self.assertRaisesRegex(InvalidReport, "Duplicate case ID"):
            compare(self.passing, BASE, CANDIDATE)
        self.passing["cases"] = []
        with self.assertRaisesRegex(InvalidReport, "at least one case"):
            compare(self.passing, BASE, CANDIDATE)

    def test_changed_reference_and_forged_coverage(self):
        resume = case_at(self.passing, "resume")
        candidate = resume["runs"][CANDIDATE]
        candidate["judgment"] = {**resume["judgment"], "required": []}
        with self.assertRaisesRegex(InvalidReport, "different reference judgment"):
            compare(self.passing, BASE, CANDIDATE)
        del candidate["judgment"]
        candidate["metrics"]["grounded_coverage"]["numerator"] = 0
        retotal(self.passing)
        with self.assertRaisesRegex(InvalidReport, "coverage disagrees with its extracts"):
            compare(self.passing, BASE, CANDIDATE)

    def test_malformed_counts_and_inconsistent_totals(self):
        for bad in (-1, True, 1.0, "1", 2):
            with self.subTest(numerator=bad):
                data = deepcopy(self.passing)
                case_at(data, "resume")["runs"][CANDIDATE]["metrics"]["grounded_coverage"]["numerator"] = bad
                with self.assertRaisesRegex(InvalidReport, "needs integer counts"):
                    compare(data, BASE, CANDIDATE)
        self.passing["totals"][CANDIDATE]["grounded_coverage"]["numerator"] = 6
        with self.assertRaisesRegex(InvalidReport, "disagrees with the sum of its case counts"):
            compare(self.passing, BASE, CANDIDATE)

    def test_cli_exit_codes_and_unchanged_input(self):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["--demo", "passing"]), 0)
        self.assertIn("Gate pass", output.getvalue())
        with TemporaryDirectory() as temp:
            path = Path(temp) / "review.json"
            original = json.dumps(self.blocked).encode()
            path.write_bytes(original)
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(["--report", str(path), "--json"]), 1)
            self.assertEqual(json.loads(output.getvalue())["findings"][0]["case_id"], "resume")
            self.assertEqual(path.read_bytes(), original)

            for malformed, diagnostic in [('{"cases": [], "cases": []}', "Duplicate JSON key"),
                                          ('{"cases": NaN}', "not a JSON number")]:
                with self.subTest(malformed=malformed), redirect_stderr(StringIO()) as error:
                    path.write_text(malformed)
                    self.assertEqual(main(["--report", str(path)]), 2)
                    self.assertIn(diagnostic, error.getvalue())
