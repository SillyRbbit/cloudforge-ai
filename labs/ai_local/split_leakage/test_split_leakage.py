from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import unittest

from labs.ai_local.split_leakage.__main__ import fixture, main, reference_sets, routes, validate
from labs.ai_local.split_leakage.classifier import predict


class ClassifierTests(unittest.TestCase):
    def test_tie_uses_note_id_in_either_iteration_order(self):
        refs = {"N02": ("lamp glows", "Audio"), "N01": ("lamp pops", "Booth hardware")}
        for ordered in (refs, dict(reversed(list(refs.items())))):
            self.assertEqual(predict("lamp", ordered).note_id, "N01")

    def test_sets_ignore_repetition_case_and_punctuation(self):
        match = predict("LINE-line 4?", {"r": ("Line 4 drops.", "Audio")})
        self.assertEqual((match.shared, match.union_size), (("4", "line"), 3))

    def test_no_positive_similarity_abstains(self):
        for text, reference in [("lamp", "cable"), ("", ""), ("!?", "!!!")]:
            with self.subTest(text=text):
                self.assertIsNone(predict(text, {"N01": (reference, "Audio")}))


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.notes, self.teams, self.split = [fixture(name) for name in ("notes", "teams", "splits")]
        self.test = self.split["test"]
        self.pools = reference_sets(self.split)

    def test_controlled_swaps_and_isolation(self):
        validate(self.notes, self.teams, self.split)
        before, after = self.pools.values()
        self.assertEqual(len(before), len(after))
        self.assertEqual(set(before) & set(after), set(self.split["shared"]))
        self.assertFalse(set(self.test) & (set(before) | set(after)))
        self.assertEqual(Counter(self.teams[n] for n in before), Counter(self.teams[n] for n in after))
        test_groups = {self.notes[n]["incident"] for n in self.test}
        self.assertEqual(len(test_groups), len(self.test))
        self.assertEqual(test_groups & {self.notes[n]["incident"] for n in before}, {"B104", "B117"})
        self.assertFalse(test_groups & {self.notes[n]["incident"] for n in after})

    def test_rejects_test_note_or_test_incident_in_independent_references(self):
        split = deepcopy(self.split)
        split["shared"][0] = self.test[0]
        with self.assertRaisesRegex(ValueError, "distinct"):
            validate(self.notes, self.teams, split)
        self.notes["N21"]["incident"] = self.notes["N01"]["incident"]
        with self.assertRaisesRegex(ValueError, "test incident"):
            validate(self.notes, self.teams, self.split)

    def test_test_labels_do_not_affect_predictions(self):
        alternate = dict(self.teams)
        for note in self.test:
            alternate[note] = "changed test label"
        for refs in self.pools.values():
            original = routes(self.notes, self.teams, self.test, refs)
            self.assertEqual(original, routes(self.notes, alternate, self.test, refs))
            # Prediction can also run with no test labels or incident IDs at all.
            bare_notes = {n: {"text": row["text"]} for n, row in self.notes.items()}
            self.assertEqual(original, routes(bare_notes, {n: self.teams[n] for n in refs}, self.test, refs))

    def test_changed_neighbor_matches_hand_calculation(self):
        matches = [routes(self.notes, self.teams, ["N01"], refs)["N01"] for refs in self.pools.values()]
        self.assertEqual([(m.note_id, m.shared, m.union_size, m.team) for m in matches], [
            ("N11", ("amber", "bass", "lamp", "takes"), 8, "Audio"),
            ("N31", ("amber", "flickers", "lamp"), 8, "Booth hardware"),
        ])

    def test_report_includes_every_note_even_when_inspecting_one(self):
        with redirect_stdout(StringIO()) as out:
            main(["--compare", "--case", "N01"])
        report = out.getvalue()
        self.assertRegex(report, r"Note split\s+7\s+2/6\s+5/6")
        self.assertRegex(report, r"Incident split\s+7\s+0/6\s+3/6")
        self.assertRegex(report, r"N03\s+Audio\s+Audio\s+Audio\s+same")
        self.assertRegex(report, r"N06\s+abstain\s+abstain")
        self.assertIn("Intersection/union: 4/8", report)
        self.assertIn("Reviewed team: Audio", report)
