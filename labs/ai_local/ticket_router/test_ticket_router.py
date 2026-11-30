from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from math import log
import re
import unittest
from unittest.mock import patch

from labs.ai_local.ticket_router import __main__ as cli
from labs.ai_local.ticket_router.model import Router


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.model = Router.fit({
            "A1": {"team": "A", "text": "cable cable"},
            "A2": {"team": "A", "text": "hum"},
            "B1": {"team": "B", "text": "hum hum"},
        })

    def test_hand_calculation_with_smoothing_and_repetition(self):
        a, b = self.model.rank("Cable, cable! hum")
        self.assertEqual((a.team, b.team), ("A", "B"))
        self.assertEqual(self.model.vocabulary, {"cable", "hum"})
        self.assertAlmostEqual(a.total, log(2/3 * (3/5)**2 * 2/5))
        self.assertAlmostEqual(b.total, log(1/3 * (1/4)**2 * 3/4))
        self.assertAlmostEqual(b.contributions["cable"], 2 * log(1/4))

    def test_all_unseen_falls_back_to_priors(self):
        a, b = self.model.rank("unlisted")
        self.assertEqual(a.team, self.model.majority)
        self.assertEqual(a.contributions, {})
        self.assertAlmostEqual(a.total, log(2/3))
        self.assertAlmostEqual(b.total, log(1/3))

    def test_deterministic_ties(self):
        training = {"b": {"team": "B", "text": "lamp"}, "a": {"team": "A", "text": "lamp"}}
        for order in (list(training), list(reversed(training))):
            model = Router.fit({key: training[key] for key in order})
            self.assertEqual(model.majority, "A")
            self.assertEqual([score.team for score in model.rank("lamp")], ["A", "B"])


class ExperimentTests(unittest.TestCase):
    def test_split_by_incident_and_training_only_vocabulary(self):
        training, held_out, reviews = map(cli.fixture, ("training", "held_out", "reviews"))
        self.assertTrue(training.keys().isdisjoint(held_out))
        self.assertEqual(held_out.keys(), reviews.keys())
        self.assertEqual(Counter(r["team"] for r in training.values()),
                         {"Audio": 6, "Booth hardware": 3, "Session software": 3})
        self.assertEqual(Counter(r["team"] for r in reviews.values()),
                         {"Audio": 2, "Booth hardware": 2, "Session software": 2})
        self.assertNotIn("waveform", Router.fit(training).vocabulary)
        with self.assertRaisesRegex(ValueError, "both splits"):
            cli.check_split(training, {next(iter(training)): "another note about the same incident"})

    def test_changing_only_reviews_keeps_actual_fits_and_predictions(self):
        original_fit, original_confusion, original_fixture = Router.fit, cli.confusion, cli.fixture
        fitted, predictions = [], []

        def capture_fit(training):
            model = original_fit(training)
            fitted.append(model)
            return model

        def capture_predictions(routes, reviews):
            predictions.append(routes.copy())
            return original_confusion(routes, reviews)

        def rotate_reviews(name):
            rows = original_fixture(name)
            if name == "reviews":
                next_team = {"Audio": "Booth hardware", "Booth hardware": "Session software", "Session software": "Audio"}
                for row in rows.values():
                    row["team"] = next_team[row["team"]]
            return rows

        with patch.object(Router, "fit", side_effect=capture_fit), patch.object(cli, "confusion", capture_predictions):
            with redirect_stdout(StringIO()) as original:
                cli.main(["--compare"])
            with patch.object(cli, "fixture", rotate_reviews), redirect_stdout(StringIO()) as edited:
                cli.main(["--compare"])
        self.assertEqual(fitted[0], fitted[1])
        self.assertEqual(predictions[:2], predictions[2:])
        self.assertIn("Naive Bayes: 5/6", original.getvalue())
        self.assertIn("Naive Bayes: 1/6", edited.getvalue())

    def test_matrices_and_case_explanation(self):
        with redirect_stdout(StringIO()) as output:
            cli.main(["--compare", "--case", "Q203"])
        report = output.getvalue()
        self.assertIn("Training majority: 2/6", report)
        self.assertRegex(report, r"Session software\s+1\s+0\s+1\s+1/2")
        self.assertIn("Baseline: Audio | Learned: Booth hardware | Reviewed: Booth hardware", report)
        self.assertRegex(report, r"latch\s+x2\s+\+3\.225644")

    def test_displayed_contributions_sum_to_margin_for_every_case(self):
        for case in cli.fixture("held_out"):
            with self.subTest(case=case), redirect_stdout(StringIO()) as output:
                cli.main(["--compare", "--case", case])
                explanation = output.getvalue().split("Starting log-prior difference: ")[1]
                numbers = [float(n) for n in re.findall(r"[+-]\d+\.\d{6}", explanation)]
                self.assertGreaterEqual(len(numbers), 2)
                self.assertLessEqual(abs(sum(numbers[:-1]) - numbers[-1]), len(numbers) * 0.0000005)
