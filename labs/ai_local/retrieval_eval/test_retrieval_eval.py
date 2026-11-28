from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from labs.ai_local.retrieval_eval.__main__ import macro_average, main
from labs.ai_local.retrieval_eval.evaluation import DATA, Hit, load, metrics, rank


class RetrievalTests(unittest.TestCase):
    def test_metrics_at_cutoff(self):
        hits = [Hit(key, 1, [], []) for key in ("noise", "first", "other", "second")]
        relevant = {"first", "second"}
        self.assertEqual(metrics(hits, relevant, 1), (0, 0))
        self.assertEqual(metrics(hits, relevant, 2), (0.5, 0.5))
        self.assertEqual(metrics(hits, relevant, 4), (1, 0.5))
        self.assertEqual(metrics(hits, relevant, 10), (1, 0.5))
        self.assertEqual(macro_average([(0.5, 0.5), (1, 1)]), (0.75, 0.75))

    def test_ties_and_term_counting(self):
        docs = {key: {"body": "light LIGHT", "title": "Lamp-light"} for key in ("B", "A")}
        for items in (docs, dict(reversed(docs.items()))):
            hits = rank("LIGHT lamp lamp", items, 2)
            self.assertEqual([h.id for h in hits], ["A", "B"])
            self.assertEqual(hits[0], Hit("A", 5, ["light"], ["lamp", "light"]))

    def test_no_terms_and_title_only_match(self):
        docs = {"A": {"body": "glass", "title": "amber"}}
        self.assertEqual(rank("amber", docs), [])
        self.assertEqual(rank("amber", docs, 2)[0].score, 2)
        for query in ("quartz", "???"):
            hits = rank(query, docs, 2)
            self.assertEqual(hits, [])
            self.assertEqual(metrics(hits, {"A"}, 3), (0, 0))

    def test_invalid_settings(self):
        for args in (["--compare", "--k", "0"], ["--compare", "--k", "-2"],
                     ["--compare", "--title-weight", "-1"], ["--query", "no-such-query"]):
            with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                main(args)
            self.assertEqual(error.exception.code, 2)

    def test_dataset_integrity(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for name in ("queries.json", "judgments.json", "passages.json"):
                shutil.copy(DATA / name, directory)
            path = directory / "passages.json"
            rows = json.loads(path.read_text())
            path.write_text(json.dumps(rows + [rows[0]]))
            with self.assertRaisesRegex(ValueError, "Duplicate ID"):
                load(directory)
            path.write_text(json.dumps(rows))
            path = directory / "judgments.json"
            judgments = json.loads(path.read_text())
            judgments["resume"]["absent"] = "Synthetic dangling reference"
            path.write_text(json.dumps(judgments))
            with self.assertRaisesRegex(ValueError, "missing passages: absent"):
                load(directory)

    def test_resume_trace_and_cli(self):
        docs, queries, truth = load()
        text = queries["resume"]["text"]
        base, weighted = rank(text, docs), rank(text, docs, 2)
        self.assertEqual([(h.id, h.score) for h in base], [("P02", 3), ("P01", 1)])
        self.assertEqual([(h.id, h.score) for h in weighted], [("P01", 5), ("P02", 3)])
        self.assertEqual(metrics(weighted, truth["resume"], 1), (0, 0))
        self.assertEqual(metrics(weighted, truth["resume"], 3), (1, 0.5))
        output = StringIO()
        with redirect_stdout(output):
            main(["--compare", "--query", "resume", "--k", "1", "--title-weight", "0"])
        self.assertIn("Mean RR is MRR", output.getvalue())
        self.assertIn("P01  Interrupted scan totals  | score 1 | nonrelevant | below k", output.getvalue())


if __name__ == "__main__":
    unittest.main()
