from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from labs.ai_local.citation_eval.__main__ import main
from labs.ai_local.citation_eval.evaluation import DATA, load_case, pool, read, score


class CitationEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.passages = read(DATA / "passages.json")
        self.questions = read(DATA / "questions.json")
        self.judgments = read(DATA / "judgments.json")

    def answers(self, key):
        return load_case(key, self.questions[key], self.judgments[key], self.passages,
                         DATA / "cases" / f"{key}.json")

    def measured(self, key, candidate):
        return score(self.answers(key)[candidate], self.judgments[key])

    def test_omission_and_partial_support(self):
        self.assertEqual(self.measured("handoff", "A"), ((1, 1), (1, 2), (1, 1)))
        self.assertEqual(self.measured("restart", "A"), ((1, 2), (1, 2), (1, 1)))
        self.assertEqual(self.measured("restart", "B"), ((2, 2), (2, 2), (1, 1)))

    def test_known_wrong_passage_and_uncited_claim(self):
        self.assertEqual(self.measured("appeal", "A"), ((0, 1), (0, 1), (1, 1)))
        self.assertEqual(self.measured("lamp", "A"), ((0, 0), (0, 1), (1, 1)))
        self.assertEqual(score({"claims": {}}, self.judgments["lamp"]).precision, (0, 0))

    def test_duplicate_and_mixed_citations(self):
        self.assertEqual(self.measured("count", "A"), ((1, 1), (1, 1), (1, 1)))
        self.assertEqual(self.measured("lamp", "B"), ((1, 2), (1, 1), (1, 1)))

    def test_answer_or_abstain(self):
        self.assertEqual(self.measured("expiry", "B"), ((0, 0), (0, 0), (1, 1)))
        self.assertEqual(self.measured("expiry", "A"), ((0, 1), (0, 0), (0, 1)))
        self.assertEqual(self.measured("count", "B"), ((0, 0), (0, 1), (0, 1)))

    def test_pooled_counts(self):
        for name, expected in [("A", ((3, 6), (3, 7), (5, 6))),
                               ("B", ((6, 7), (6, 7), (5, 6)))]:
            self.assertEqual(pool([self.measured(key, name) for key in self.questions]), expected)

    def test_edited_response_and_diagnostics(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "edited.json"
            fixture = self.answers("lamp")
            fixture["B"]["claims"]["flag"] = ["R4", "R4"]
            path.write_text(json.dumps(fixture))
            output = StringIO()
            with redirect_stdout(output):
                main(["--case", "lamp", "--responses", str(path)])
            self.assertIn("lamp B 1/1 100% 1/1 100% 1/1 100%", " ".join(output.getvalue().split()))
            self.assertIn("0/0 N/A", output.getvalue())
            self.assertIn("R4 — Booth lamp outage", output.getvalue())
            self.assertEqual(self.measured("lamp", "B").precision, (1, 2))

            for changes, diagnostic in [
                ({"claims": {"flag": ["R404"]}}, "unknown passage ID R404"),
                ({"claims": {"made-up": []}}, "unknown claim ID"),
                ({"abstain": True, "claims": {}}, "either claims or an explicit abstention"),
            ]:
                with self.subTest(changes=changes):
                    fixture["B"] = changes
                    path.write_text(json.dumps(fixture))
                    errors = StringIO()
                    with redirect_stderr(errors), self.assertRaises(SystemExit) as raised:
                        main(["--case", "lamp", "--responses", str(path)])
                    self.assertEqual(raised.exception.code, 2)
                    self.assertIn(diagnostic, errors.getvalue())


if __name__ == "__main__":
    unittest.main()
