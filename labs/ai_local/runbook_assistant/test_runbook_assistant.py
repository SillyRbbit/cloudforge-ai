from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import unittest

from labs.ai_local.runbook_assistant.__main__ import main
from labs.ai_local.runbook_assistant.evaluation import counts, evaluate, load, report
from labs.ai_local.runbook_assistant.pipeline import answer


class RunbookAssistantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.passages, cls.questions, cls.judgments = load()

    def run_case(self, key, title_weight=0, k=3):
        result = answer(self.questions[key]["text"], self.passages, k, title_weight)
        return result, evaluate(result, self.judgments[key])

    def test_title_weight_regression_despite_unchanged_recall(self):
        before, baseline = self.run_case("resume")
        after, weighted = self.run_case("resume", title_weight=2)
        self.assertEqual([(row["id"], row["score"]) for row in before["ranked"]], [("P02", 3), ("P01", 2)])
        self.assertEqual([(row["id"], row["score"]) for row in after["ranked"]], [("P01", 6), ("P02", 3)])
        self.assertEqual([item["id"] for item in before["answer"]["extracts"]], ["P02.1"])
        self.assertEqual([item["id"] for item in after["answer"]["extracts"]], ["P01.1"])
        self.assertEqual(baseline["recall"], counts(1, 1))
        self.assertEqual(weighted["recall"], counts(1, 1))
        self.assertEqual(baseline["citation_precision"], counts(1, 1))
        self.assertEqual(weighted["citation_precision"], counts(0, 1))
        self.assertEqual(weighted["grounded_coverage"], counts(0, 1))
        self.assertEqual(self.run_case("resume", title_weight=2, k=1)[1]["recall"], counts(0, 1))

    def test_two_required_claims_across_passages(self):
        result, scores = self.run_case("alarm")
        self.assertEqual([item["id"] for item in result["answer"]["extracts"]], ["P07.1"])
        self.assertEqual(scores, {
            "recall": counts(2, 2),
            "citation_precision": counts(1, 1),
            "grounded_coverage": counts(1, 2),
            "abstention_accuracy": counts(1, 1),
        })

    def test_evidence_threshold_and_wrong_answer_on_unanswerable_question(self):
        result, scores = self.run_case("disposal")
        self.assertEqual(result["answer"]["decision"], "abstain")
        self.assertEqual(result["ranked"][0]["best_sentence_match_count"], 1)
        self.assertEqual(scores, {
            "recall": counts(0, 0), "citation_precision": counts(0, 0),
            "grounded_coverage": counts(0, 0), "abstention_accuracy": counts(1, 1),
        })
        result, scores = self.run_case("retention")
        self.assertEqual(result["answer"]["decision"], "answer")
        self.assertEqual(scores["citation_precision"], counts(0, 1))
        self.assertEqual(scores["abstention_accuracy"], counts(0, 1))

    def test_citation_judgment_does_not_affect_selection(self):
        result, measurements = self.run_case("ticket")
        self.assertEqual([item["id"] for item in result["answer"]["extracts"]], ["P09.1"])
        before = result["answer"].copy()
        altered = {**self.judgments["ticket"], "support": {}}
        self.assertEqual(measurements["citation_precision"], counts(1, 1))
        self.assertEqual(evaluate(result, altered)["citation_precision"], counts(0, 1))
        self.assertEqual(result["answer"], before)

    def test_skip_title_only_hit_until_cutoff(self):
        passages = {
            "A": {"title": "repair tray", "body": "file slip", "sentences": ["file slip"]},
            "B": {"title": "instructions", "body": "repair tray", "sentences": ["repair tray"]},
        }
        result = answer("repair tray", passages, k=1, title_weight=2)
        self.assertEqual(result["answer"]["decision"], "abstain")
        result = answer("repair tray", passages, k=2, title_weight=2)
        self.assertEqual(result["answer"]["extracts"][0]["passage_id"], "B")

    def test_suite_counts_and_cli_output(self):
        weights = {"body-only": 0, "title-weighted": 2}
        data = report(self.passages, self.questions, self.judgments, 3, weights)
        self.assertEqual(data["totals"]["body-only"]["citation_precision"], counts(3, 6))
        self.assertEqual(data["totals"]["title-weighted"]["citation_precision"], counts(4, 6))
        self.assertEqual(data["totals"]["title-weighted"]["grounded_coverage"], counts(4, 6))
        self.assertEqual(data["totals"]["title-weighted"]["abstention_accuracy"], counts(6, 7))
        self.assertEqual(data["cases"][0]["regressions"], ["citation_precision", "grounded_coverage"])

        output = StringIO()
        with redirect_stdout(output):
            main(["--compare", "--case", "resume", "--title-weight", "1", "--json"])
        selected = json.loads(output.getvalue())
        self.assertEqual(selected["configurations"]["title-weighted"]["title_weight"], 1)
        self.assertEqual([case["id"] for case in selected["cases"]], ["resume"])
        self.assertEqual(selected["cases"][0]["runs"]["title-weighted"]["answer"]["extracts"][0]["id"], "P01.1")

        output = StringIO()
        with redirect_stdout(output):
            main(["--case", "disposal", "--config", "body-only"])
        self.assertIn("0/0 N/A", output.getvalue())
        self.assertIn("Abstain", output.getvalue())
        self.assertNotIn("title-weighted", output.getvalue())

        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as raised:
            main(["--k", "0"])
        self.assertEqual(raised.exception.code, 2)
