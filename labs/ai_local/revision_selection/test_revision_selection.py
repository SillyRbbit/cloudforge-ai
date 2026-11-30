from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import unittest

from labs.ai_local.revision_selection.__main__ import fixture, main, score
from labs.ai_local.revision_selection.selection import (
    calendar_date, candidates_for, catalog, effective_on_date, latest_start,
)


class SelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = fixture("revisions")
        cls.revisions = catalog(cls.records)
        cls.cases = fixture("cases")

    def test_overnight_change_holds_question_and_pool_fixed(self):
        eve, change = [self.cases[key] for key in ("key-eve", "key-change")]
        self.assertEqual(eve["question"], change["question"])
        self.assertEqual(eve["candidates"], change["candidates"])
        candidates = candidates_for(eve, self.revisions)
        for case, citation in [(eve, "KEY-01"), (change, "KEY-02")]:
            incident = calendar_date(case["incident"])
            self.assertEqual(latest_start(candidates, incident).citation, "KEY-02")
            self.assertEqual(effective_on_date(candidates, incident).citation, citation)

    def test_open_end_and_exclusive_end(self):
        key = self.revisions["KEY-02"]
        self.assertTrue(key.applies(date.max))
        self.assertFalse(key.applies(date(2025, 6, 30)))
        old = self.revisions["KEY-01"]
        self.assertTrue(old.applies(date(2025, 1, 1)))
        self.assertFalse(old.applies(date(2025, 7, 1)))

    def test_gap_then_restart(self):
        candidates = candidates_for(self.cases["cue-gap"], self.revisions)
        for day in (10, 12, 13):
            self.assertIsNone(effective_on_date(candidates, date(2025, 4, day)))
        self.assertEqual(effective_on_date(candidates, date(2025, 4, 14)).citation, "CUE-02")

    def test_calendar_dates(self):
        for invalid in ["2025-02-29", "20250701", "2025-W27-2", "today", None]:
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
                calendar_date(invalid)
        self.assertEqual(calendar_date("2024-02-29"), date(2024, 2, 29))

    def test_invalid_intervals(self):
        for end in ["2025-01-01", "2024-12-31", "bad"]:
            with self.subTest(end=end), self.assertRaises(ValueError):
                catalog({"KEY-01": dict(self.records["KEY-01"], end=end)})

    def test_catalog_rejects_overlap_even_for_unselected_revisions(self):
        for end in ["2025-07-02", None]:
            with self.subTest(end=end), self.assertRaisesRegex(ValueError, "booth-key: overlapping"):
                catalog(dict(self.records, **{"KEY-01": dict(self.records["KEY-01"], end=end)}))

    def test_candidate_scope(self):
        for invalid in [["CUE-01"], ["missing"], ["KEY-01", "KEY-01"]]:
            with self.subTest(candidates=invalid), self.assertRaises(ValueError):
                candidates_for(dict(self.cases["key-eve"], candidates=invalid), self.revisions)

    def test_selector_uses_only_retrieved_candidates(self):
        candidates = [self.revisions["KEY-01"]]
        self.assertIsNone(effective_on_date(candidates, date(2025, 7, 1)))


class ReportTests(unittest.TestCase):
    def test_exact_match_checks_both_fields(self):
        rev = catalog(fixture("revisions"))["KEY-01"]
        for field in ("answer", "citation"):
            expected = {"citation": rev.citation, "answer": rev.instruction}
            expected[field] = "different"
            self.assertEqual(score(rev, rev.start, expected)["exact"], 0)

    def test_measured_totals(self):
        with redirect_stdout(StringIO()) as output:
            main(["--compare"])
        self.assertRegex(output.getvalue(), r"Latest start\s+3/7\s+4/7\s+0/2")
        self.assertRegex(output.getvalue(), r"Incident date\s+7/7\s+0/5\s+2/2")

    def test_zero_denominators_and_case_trace(self):
        with redirect_stdout(StringIO()) as output:
            main(["--compare", "--case", "cue-gap"])
        self.assertRegex(output.getvalue(), r"Incident date\s+1/1\s+N/A \(0/0\)\s+1/1")
        with redirect_stdout(StringIO()) as output:
            main(["--compare", "--case", "key-eve"])
        self.assertRegex(output.getvalue(), r"Incident date\s+1/1\s+0/1\s+N/A \(0/0\)")
        self.assertIn("2025-06-30", output.getvalue())
        self.assertIn("[KEY-02] [2025-07-01, open) outside period", output.getvalue())
        self.assertIn("[KEY-01] Return the booth key to the sound desk", output.getvalue())
