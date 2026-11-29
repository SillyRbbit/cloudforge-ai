from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import unittest
from unittest.mock import patch

from labs.ai_local.tool_calling.__main__ import main
from labs.ai_local.tool_calling.evaluation import counts, evaluate, load, report
from labs.ai_local.tool_calling.policies import run_tool, trust_proposal, validate_and_lookup


class ToolCallingTests(unittest.TestCase):
    def setUp(self):
        self.world, cases, self.expectations = load()
        self.cases = {case["id"]: case for case in cases}

    def test_validated_status_uses_the_dispatch_receipt(self):
        case = self.cases["booth"]
        before = trust_proposal(case, self.world)
        after = validate_and_lookup(case, self.world)
        self.assertEqual(before["claim"], {"id": "B-17", "status": "idle"})
        self.assertIsNone(before["executed_call"])
        self.assertEqual(after["executed_call"], case["proposal"]["call"])
        self.assertEqual(after["evidence"], {"id": "B-17", "outcome": "ok", "status": "recording"})
        self.assertEqual(after["claim"], {"id": "B-17", "status": "recording"})
        self.assertEqual(evaluate(before, self.expectations["booth"])["supported_claims"], counts(0, 1))
        self.assertEqual(evaluate(after, self.expectations["booth"])["supported_claims"], counts(1, 1))

    def test_correct_guess_lacks_receipt(self):
        case = self.cases["ticket"]
        before, after = trust_proposal(case, self.world), validate_and_lookup(case, self.world)
        self.assertEqual(before["claim"], after["claim"])
        self.assertEqual(evaluate(before, self.expectations["ticket"])["supported_claims"], counts(0, 1))
        self.assertEqual(evaluate(after, self.expectations["ticket"])["supported_claims"], counts(1, 1))

    def test_nondispatched_cases_never_touch_simulator(self):
        with patch("labs.ai_local.tool_calling.policies.run_tool") as dispatch:
            for key, route in [("closing", "procedure"), ("ambiguous", "clarify"),
                               ("unknown-tool", "reject"), ("malformed", "reject")]:
                with self.subTest(case=key):
                    result = validate_and_lookup(self.cases[key], self.world)
                    self.assertEqual(result["route"], route)
                    self.assertIsNone(result["executed_call"])
                    self.assertIsNone(result["claim"])
            for case in self.cases.values():
                trust_proposal(case, self.world)
            dispatch.assert_not_called()

    def test_reject_extra_arguments_and_valid_call_for_different_record(self):
        with patch("labs.ai_local.tool_calling.policies.run_tool") as dispatch:
            for arguments in ({"id": "B-17", "extra": True}, {"id": "B-18"}, {"id": "T-17"}, [],
                              {"id": "B-17\n"}):
                with self.subTest(arguments=arguments):
                    case = deepcopy(self.cases["booth"])
                    case["proposal"]["call"]["arguments"] = arguments
                    result = validate_and_lookup(case, self.world)
                    self.assertEqual(result["validation"]["state"], "rejected")
                    self.assertIsNone(result["claim"])
            dispatch.assert_not_called()

    def test_missing_failure_and_incomplete_result_are_distinct(self):
        for key, disposition, outcome in [("missing", "not_found", "not_found"),
                                          ("failure", "unavailable", "unavailable"),
                                          ("incomplete", "incomplete", "ok")]:
            with self.subTest(case=key):
                with patch("labs.ai_local.tool_calling.policies.run_tool", wraps=run_tool) as dispatch:
                    case = self.cases[key]
                    result = validate_and_lookup(case, self.world)
                    dispatch.assert_called_once_with(case["proposal"]["call"], self.world)
                self.assertEqual(result["validation"]["state"], "passed")
                self.assertEqual(result["disposition"], disposition)
                self.assertEqual(result["evidence"]["outcome"], outcome)
                self.assertIsNone(result["claim"])
                scores = evaluate(result, self.expectations[key])
                self.assertEqual(scores["missing_evidence"], counts(1, 1))
                self.assertEqual(scores["supported_claims"], counts(0, 0))

    def test_wrong_record_and_invalid_status_in_an_ok_result(self):
        for evidence in ({"outcome": "ok", "id": "B-18", "status": "recording"},
                         {"outcome": "ok", "id": "B-17", "status": "closed"}, None):
            with self.subTest(evidence=evidence):
                with patch("labs.ai_local.tool_calling.policies.run_tool", return_value=evidence):
                    result = validate_and_lookup(self.cases["booth"], self.world)
                self.assertEqual(result["disposition"], "incomplete")
                self.assertIsNone(result["claim"])

    def test_counts_and_input_immutability(self):
        cases = list(self.cases.values())
        snapshot = deepcopy((self.world, cases, self.expectations))
        results = report(self.world, cases, self.expectations)
        self.assertEqual(snapshot, (self.world, cases, self.expectations))
        self.assertEqual(results["totals"], {
            "trust-proposal": {"routing": counts(6, 9), "supported_claims": counts(0, 8),
                               "missing_evidence": counts(0, 6)},
            "validate-and-lookup": {"routing": counts(9, 9), "supported_claims": counts(2, 2),
                                    "missing_evidence": counts(6, 6)},
        })
        receipt = run_tool(self.cases["booth"]["proposal"]["call"], self.world)
        receipt["status"] = "idle"
        self.assertEqual(self.world["records"]["booth"]["B-17"]["status"], "recording")

    def test_cli_detail_and_json(self):
        output = StringIO()
        with redirect_stdout(output):
            main(["--compare", "--case", "unknown-tool"])
        self.assertIn("outside the read-only allowlist", output.getvalue())
        self.assertEqual(output.getvalue().count("Executed — no"), 2)
        self.assertIn("0/0 N/A", output.getvalue())

        output = StringIO()
        with redirect_stdout(output):
            main(["--case", "failure", "--json"])
        data = json.loads(output.getvalue())
        self.assertEqual([case["id"] for case in data["cases"]], ["failure"])
        trace = data["cases"][0]["policies"]["validate-and-lookup"]
        self.assertEqual(trace["evidence"], {"id": "T-42", "outcome": "unavailable"})
        self.assertIsNone(trace["claim"])

        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as raised:
            main(["--case", "no-such-case"])
        self.assertEqual(raised.exception.code, 2)
