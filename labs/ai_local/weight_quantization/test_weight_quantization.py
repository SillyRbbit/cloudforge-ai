from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from labs.ai_local.weight_quantization.__main__ import main
from labs.ai_local.weight_quantization.quantization import quantize, scores, winner


class QuantizationTests(unittest.TestCase):
    def test_signed_codes_and_halfway_rounding_to_even(self):
        # Peak 127 makes the scale exactly 1, so all halves below are exact.
        weights = [[-127, -2.5, -1.5, -0.6, -0.5, 0.5, 0.6, 1.5, 2.5, 127]]
        for per_row in (False, True):
            with self.subTest(per_row=per_row):
                matrix = quantize(weights, per_row=per_row)
                self.assertEqual(matrix.codes, [[-127, -2, -2, -1, 0, 0, 1, 2, 2, 127]])
                self.assertEqual(matrix.scales, [1.0])

    def test_zero_row_in_mixed_matrix(self):
        weights = [[0, 0], [-254, 2]]
        for per_row, scales in [(False, [2.0]), (True, [1.0, 2.0])]:
            with self.subTest(per_row=per_row):
                matrix = quantize(weights, per_row=per_row)
                self.assertEqual(matrix.scales, scales)
                self.assertEqual(matrix.codes, [[0, 0], [-127, 1]])
                self.assertEqual(matrix.reconstruct(), weights)

    def test_all_zero_matrix_leaves_bias_as_scores(self):
        weights, bias = [[0, 0], [0, 0]], [-2, 1]
        for per_row in (False, True):
            with self.subTest(per_row=per_row):
                matrix = quantize(weights, per_row=per_row)
                self.assertEqual(matrix.scales, [1.0, 1.0] if per_row else [1.0])
                self.assertEqual(matrix.codes, weights)
                self.assertEqual(scores(matrix.reconstruct(), bias, [20, -5]), bias)

    def test_ties_choose_lowest_output_index(self):
        self.assertEqual(winner([-3, -1, -1]), 2)
        self.assertEqual(winner([0.25, 0.25]), 1)

    def test_balanced_case(self):
        data = json.loads(Path(__file__).with_name("classifier.json").read_text())
        weights, bias, x = data["weights"], data["bias"], data["inputs"]["balanced"]
        original = scores(weights, bias, x)
        self.assertEqual((original, winner(original)), ([0.25, 0.5], 2))
        for per_row, small_codes, small_score, selected in [
                (False, [0, 0], 0.0, 1), (True, [127, 127], 0.5, 2)]:
            with self.subTest(per_row=per_row):
                matrix = quantize(weights, per_row=per_row)
                self.assertEqual(matrix.codes, [[127, -127], small_codes])
                values = scores(matrix.reconstruct(), bias, x)
                self.assertEqual((values, winner(values)), ([0.25, small_score], selected))

    def test_case_trace_keeps_suite_denominators_and_reports_score_errors(self):
        with redirect_stdout(StringIO()) as out:
            main(["--compare", "--case", "balanced"])
        report = out.getvalue()
        self.assertRegex(report, r"Shared INT8\s+5/7\s+1\n")
        self.assertRegex(report, r"Per-row INT8\s+7/7\s+0\n")
        self.assertRegex(report, r"left-only\s+1\s+1\s+1")
        self.assertIn("Reconstructed weights: [[100.0, -100.0], [0.0, 0.0]]", report)
        self.assertIn("Output scores: [0.25, 0.0] | winner: output 1", report)
