from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import unittest
from unittest.mock import call, patch

from labs.ai_local.agent_workflow.__main__ import main
from labs.ai_local.agent_workflow.evaluation import BUDGETS, counts, load, report, scores
from labs.ai_local.agent_workflow.workflow import BOOTH, TICKET, dispatch, run


class AgentWorkflowTests(unittest.TestCase):
    def setUp(self):
        scenarios, self.expectations = load()
        self.scenarios = {scenario["id"]: scenario for scenario in scenarios}

    def test_acceptance_case_preserves_partial_evidence(self):
        case = self.scenarios["retry"]
        two, three = run(case, 2), run(case, 3)
        self.assertEqual([entry["outcome"] for entry in two["calls"]], ["transient", "ok"])
        self.assertEqual([entry["tool"] for entry in three["calls"]], [BOOTH, BOOTH, TICKET])
        self.assertIsNone(two["calls"][0]["retry_reason"])
        self.assertIn("transient failure", two["calls"][1]["retry_reason"])
        self.assertEqual(two["stop"], {"reason": "budget_exhausted", "tool": TICKET, "record_id": "T-42"})
        self.assertEqual(three["stop"]["reason"], "completed")
        booth = {"kind": "booth", "record_id": "B-17", "status": "recording",
                 "receipt_id": "retry-b2", "call_number": 2}
        ticket = {"kind": "ticket", "record_id": "T-42", "status": "review",
                  "receipt_id": "retry-t1", "call_number": 3}
        self.assertEqual(two["claims"], [booth])
        self.assertEqual(three["claims"], [booth, ticket])
        self.assertEqual(scores(two, self.expectations["retry"])["complete_answers"], counts(0, 1))
        self.assertEqual(scores(three, self.expectations["retry"])["complete_answers"], counts(1, 1))

    def test_retry_limit_leaves_third_scripted_result_unused(self):
        case = self.scenarios["retry-limit"]
        with patch("labs.ai_local.agent_workflow.workflow.dispatch", wraps=dispatch) as simulated:
            result = run(case, 3)
        responses = case["responses"]
        self.assertEqual(simulated.call_args_list, [call(responses, BOOTH, "B-29", 1),
                                                    call(responses, BOOTH, "B-29", 2)])
        self.assertEqual(result["stop"]["reason"], "retry_limit")
        self.assertEqual(result["calls"][-1]["budget_remaining"], 1)
        self.assertEqual(responses[BOOTH]["B-29"][2]["outcome"], "ok")
        self.assertFalse(result["claims"])

    def test_exhaustion_skips_unavailable_lookup_or_retry_slots(self):
        case = self.scenarios["retry"]
        for budget, expected_attempts in ((0, []), (1, [1]), (2, [1, 2])):
            with self.subTest(budget=budget):
                with patch("labs.ai_local.agent_workflow.workflow.dispatch", wraps=dispatch) as simulated:
                    result = run(case, budget)
                self.assertEqual([args.args[1:] for args in simulated.call_args_list],
                                 [(BOOTH, "B-17", step) for step in expected_attempts])
                self.assertEqual(result["stop"]["reason"], "budget_exhausted")

    def test_missing_ticket_is_terminal_and_keeps_booth_claim(self):
        result = run(self.scenarios["missing-ticket"], 3)
        self.assertEqual([item["outcome"] for item in result["calls"]], ["ok", "not_found"])
        self.assertEqual(result["stop"]["reason"], "not_found")
        self.assertEqual(result["calls"][-1]["budget_remaining"], 1)
        self.assertEqual([item["kind"] for item in result["claims"]], ["booth"])

    def test_invalid_booth_and_terminal_failure_never_dispatch_ticket(self):
        cases = [
            (self.scenarios["invalid-booth"], "invalid_receipt"),
            (deepcopy(self.scenarios["steady"]), "failed"),
            (deepcopy(self.scenarios["steady"]), "invalid_receipt"),
        ]
        cases[1][0]["responses"][BOOTH]["B-12"][0]["outcome"] = "failed"
        cases[2][0]["responses"][BOOTH]["B-12"][0] = "malformed response"
        for case, reason in cases:
            with self.subTest(case=case["id"], reason=reason):
                with patch("labs.ai_local.agent_workflow.workflow.dispatch", wraps=dispatch) as simulated:
                    result = run(case, 3)
                simulated.assert_called_once_with(case["responses"], BOOTH, case["booth_id"], 1)
                self.assertEqual(result["stop"]["reason"], reason)
                self.assertFalse(result["claims"])

    def test_all_case_budgets_and_fixture_immutability(self):
        before = deepcopy(self.scenarios)
        for key, case in self.scenarios.items():
            for budget in BUDGETS:
                with self.subTest(case=key, budget=budget):
                    with patch("labs.ai_local.agent_workflow.workflow.dispatch", wraps=dispatch) as simulated:
                        result = run(case, budget)
                    expected = self.expectations[key]["budgets"][str(budget)]
                    self.assertLessEqual(simulated.call_count, budget)
                    self.assertEqual(simulated.call_count, len(result["calls"]))
                    self.assertEqual(len(result["calls"]), expected["calls"])
                    self.assertEqual([step["budget_remaining"] for step in result["calls"]],
                                     list(range(budget - 1, budget - len(result["calls"]) - 1, -1)))
                    self.assertEqual(result["stop"]["reason"], expected["stop"])
                    self.assertEqual([item["kind"] for item in result["claims"]], expected["claims"])
        self.assertEqual(self.scenarios, before)

    def test_bad_receipt_reference_loses_support_and_completeness(self):
        result = run(self.scenarios["steady"], 2)
        result["claims"][1]["call_number"] = 1
        self.assertEqual(scores(result, self.expectations["steady"]), {
            "complete_answers": counts(0, 1),
            "supported_claims": counts(1, 2),
            "call_count_matches": counts(1, 1),
        })

    def test_totals_and_cli(self):
        data = report(list(self.scenarios.values()), self.expectations)
        self.assertEqual(data["totals"], {
            "2": {"calls": 11, "complete_answers": counts(1, 6),
                  "supported_claims": counts(5, 5), "call_count_matches": counts(6, 6)},
            "3": {"calls": 13, "complete_answers": counts(3, 6),
                  "supported_claims": counts(7, 7), "call_count_matches": counts(6, 6)},
        })
        output = StringIO()
        with redirect_stdout(output):
            main(["--compare", "--case", "retry", "--json"])
        selected = json.loads(output.getvalue())
        self.assertEqual([item["id"] for item in selected["cases"]], ["retry"])
        self.assertEqual(selected["cases"][0]["runs"]["3"]["claims"][1]["receipt_id"], "retry-t1")

        output = StringIO()
        with redirect_stdout(output):
            main(["--case", "retry-limit"])
        self.assertIn("0/0 N/A", output.getvalue())
        self.assertIn("retry_limit", output.getvalue())

        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as raised:
            main(["--case", "unknown"])
        self.assertEqual(raised.exception.code, 2)
