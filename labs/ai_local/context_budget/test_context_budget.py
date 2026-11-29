import io
import unittest
from contextlib import redirect_stderr, redirect_stdout

from labs.ai_local.context_budget.__main__ import fact_evidence, load_fixture, main, supported_count, validate
from labs.ai_local.context_budget.packing import POLICIES, RANK_ORDER, SHORTEST_FIRST, pack


class PackingTests(unittest.TestCase):
    def test_skip_then_exact_fit_for_both_policies(self):
        passages = {"long": "four whole words here", "short": "two words"}
        for policy in POLICIES:
            with self.subTest(policy=policy):
                trace = pack(passages, list(passages), 2, policy)
                self.assertEqual([r.passage_id for r in trace if r.included], ["short"])
                self.assertEqual(trace[-1].remaining, 0)
                self.assertEqual(len(trace), 2)

    def test_equal_cost_tie_uses_original_rank(self):
        passages = {"a": "well-lit room", "z": "door\topen", "b": "on\nair"}
        trace = pack(passages, ["z", "b", "a"], 2, SHORTEST_FIRST)
        self.assertEqual([(r.rank, r.passage_id, r.cost, r.included) for r in trace],
                         [(1, "z", 2, True), (2, "b", 2, False), (3, "a", 2, False)])

    def test_budget_must_be_positive_integer(self):
        for budget in [0, -1, 1.5, False]:
            with self.subTest(budget=budget), self.assertRaisesRegex(ValueError, "positive integer"):
                pack({}, [], budget, RANK_ORDER)

    def test_unknown_passage_in_ranking_or_support(self):
        for ranking, sources in [(["absent"], ["known"]), (["known"], ["absent"])]:
            with self.subTest(ranking=ranking), self.assertRaisesRegex(ValueError, "unknown passage.*absent"):
                validate({"known": "a passage"}, {"q": {"ranking": ranking}}, {"q": {"fact": sources}})

    def test_duplicate_support_and_absent_support(self):
        facts = {"duration": ["card", "manual"], "procedure": ["guide"]}
        evidence = fact_evidence(facts, ["manual", "card"])
        self.assertEqual(evidence, {"duration": ["card", "manual"], "procedure": []})
        self.assertEqual(supported_count(evidence), 1)


class RunbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.passages = load_fixture("passages")
        cls.questions = load_fixture("questions")
        cls.judgments = load_fixture("judgments")

    def kept_sources(self, case, budget, policy):
        trace = pack(self.passages, self.questions[case]["ranking"], budget, policy)
        return [r.passage_id for r in trace if r.included]

    def test_opposite_effects_at_eighty(self):
        for case, expected in [("key-handoff", [1, 2]), ("carbon-copy", [1, 0])]:
            counts = [supported_count(fact_evidence(self.judgments[case], self.kept_sources(case, 80, policy)))
                      for policy in POLICIES]
            self.assertEqual(counts, expected)

    def test_first_budget_that_preserves_both_key_facts(self):
        both = {"normal-transfer", "late-transfer"}
        complete = [b for b in range(1, 89) if both.issubset(self.kept_sources("key-handoff", b, RANK_ORDER))]
        self.assertEqual(complete, [*range(23, 65), 88])

    def test_cli_totals(self):
        for budget, packed, complete in [(80, "8/10", "4/6"), (88, "9/10", "5/6")]:
            with self.subTest(budget=budget), redirect_stdout(io.StringIO()) as output:
                main(["--compare", "--budget", str(budget)])
                totals = output.getvalue().split("Total\n")[1].splitlines()
                self.assertEqual([line.split()[-3:] for line in totals], [["9/10", packed, complete]] * 2)

    def test_cli_case_trace(self):
        with redirect_stdout(io.StringIO()) as output:
            main(["--compare", "--case", "key-handoff"])
        self.assertIn(self.passages["late-transfer"], output.getvalue())
        self.assertRegex(output.getvalue(), r"#3 late-transfer\s+12\s+skip\s+4")
        self.assertRegex(output.getvalue(), r"#3 late-transfer\s+12\s+include\s+57")

    def test_invalid_cli_budget(self):
        for budget in ["0", "3.5"]:
            with self.subTest(budget=budget), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                main(["--compare", "--budget", budget])
            self.assertEqual(error.exception.code, 2)
