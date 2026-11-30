import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from labs.ai_local.selective_answering import __main__ as cli
from labs.ai_local.selective_answering.evaluation import Counts, measure, tune


def run(*options):
    with redirect_stdout(io.StringIO()) as output:
        cli.main(["--compare", *options])
    return output.getvalue()


class ThresholdTests(unittest.TestCase):
    def test_boundary_and_tied_scores(self):
        cases = {"a": {"score": 70}, "b": {"score": 70}, "c": {"score": 69}}
        reviews = {"a": {"correct": True}, "b": {"correct": False}, "c": {"correct": True}}
        self.assertEqual(measure(cases, reviews, 70), Counts(2, 3, 1))
        self.assertEqual(measure(cases, reviews, 71), Counts(0, 3, 0))
        self.assertFalse(Counts(0, 3, 0).qualifies)

    def test_exact_limit(self):
        self.assertTrue(Counts(5, 8, 1).qualifies)
        self.assertFalse(Counts(9999, 10000, 2000).qualifies)

    def test_equal_coverage_picks_lowest_integer_cutoff(self):
        cases = {"low": {"score": 20}, "high": {"score": 80}}
        reviews = {"low": {"correct": False}, "high": {"correct": True}}
        table, chosen = tune(cases, reviews)
        self.assertEqual(chosen, 21)
        self.assertEqual(table[21], table[80])

    def test_no_qualifying_cutoff(self):
        with patch.object(cli, "load_split", return_value=({"a": {"score": 99}}, {"a": {"correct": False}})):
            report = run("--development-only")
        self.assertIn("No development cutoff qualifies", report)
        self.assertIn("N/A (0/0)", report)


class LabTests(unittest.TestCase):
    def test_development_only_never_reads_held_out_fixtures(self):
        with patch.object(cli, "fixture", wraps=cli.fixture) as read:
            report = run("--development-only")
        self.assertEqual([call.args[0] for call in read.call_args_list], ["development", "development_reviews"])
        self.assertNotIn("Held-out", report)

    def test_flipping_test_labels_changes_error_but_cannot_change_cutoff(self):
        original = run()
        load = cli.fixture

        def flipped(name):
            data = load(name)
            if name == "test_reviews":
                for review in data.values():
                    review["correct"] = not review["correct"]
            return data

        with patch.object(cli, "fixture", side_effect=flipped):
            changed = run()
        self.assertEqual(original.split("Held-out")[0], changed.split("Held-out")[0])
        self.assertRegex(original, r"Tuned \(>= 70\)\s+4/8\s+1/4")
        self.assertRegex(changed, r"Tuned \(>= 70\)\s+4/8\s+3/4")

    def test_case_inspection_preserves_full_suite_counts(self):
        report = run("--case", "foldback-return")
        self.assertRegex(report, r"Always answer\s+8/8\s+3/8")
        self.assertIn("Tuned (>= 70): answer (wrong answer emitted)", report)
        self.assertIn("Bay C", report)
        self.assertIn("correct answer withheld", run("--case", "booth-map"))
        self.assertIn("abstain (error prevented)", run("--case", "loan-stand"))

    def test_learner_threshold_is_separate(self):
        report = run("--threshold", "100")
        self.assertRegex(report, r"Tuned \(>= 70\)\s+4/8\s+1/4")
        self.assertRegex(report, r"Learner \(>= 100\)\s+0/8\s+N/A \(0/0\)")

    def test_splits_have_distinct_cases_and_separate_labels(self):
        dev, _ = cli.load_split("development", "development_reviews")
        test, _ = cli.load_split("test_cases", "test_reviews")
        self.assertFalse(dev.keys() & test.keys())
        for cases in (dev, test):
            self.assertGreaterEqual(len(cases), 6)
            for case in cases.values():
                self.assertEqual(set(case), {"question", "passage", "answer", "score"})
