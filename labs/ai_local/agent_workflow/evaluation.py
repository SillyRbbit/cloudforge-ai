"""Score finished workflow traces against separate reference expectations."""
import json
from pathlib import Path

from .workflow import BOOTH, TICKET, run

DATA = Path(__file__).resolve().parent
BUDGETS = (2, 3)
TOOLS_BY_CLAIM = {"booth": BOOTH, "ticket": TICKET}
METRICS = {
    "complete_answers": "Complete answers",
    "supported_claims": "Supported claims",
    "call_count_matches": "Call counts match",
}


def load(directory=DATA):
    scenarios = json.loads((directory / "scenarios.json").read_text(encoding="utf-8"))
    expectations = json.loads((directory / "expectations.json").read_text(encoding="utf-8"))
    ids = {scenario["id"] for scenario in scenarios}
    if not ids or len(ids) != len(scenarios) or ids != expectations.keys():
        raise ValueError("Each scenario needs a unique ID and one reference expectation.")
    if any(set(expected["budgets"]) != {str(budget) for budget in BUDGETS} for expected in expectations.values()):
        raise ValueError("Each expectation needs entries for both compared budgets.")
    return scenarios, expectations


def counts(numerator, denominator):
    return {"numerator": int(numerator), "denominator": denominator}


def scores(trace, expected):
    calls = {call["number"]: call for call in trace["calls"]}
    claims = trace["claims"]
    supported = set()
    for number, item in enumerate(claims):
        source = calls.get(item["call_number"], {})
        receipt = source.get("receipt")
        fields = {key: item[key] for key in ("record_id", "status", "receipt_id")}
        if (fields == expected["supported"].get(item["kind"])
                and source.get("tool") == TOOLS_BY_CLAIM.get(item["kind"]) and source.get("outcome") == "ok"
                and isinstance(receipt, dict) and receipt.get("outcome") == "ok"
                and source.get("record_id") == item["record_id"]
                and all(receipt.get(key) == value for key, value in fields.items())):
            supported.add(number)
    complete = len(supported) == len(claims) == 2 and {item["kind"] for item in claims} == TOOLS_BY_CLAIM.keys()
    budget = expected["budgets"][str(trace["budget"])]
    return {
        "complete_answers": counts(complete, 1),
        "supported_claims": counts(len(supported), len(claims)),
        "call_count_matches": counts(len(trace["calls"]) == budget["calls"], 1),
    }


def report(scenarios, expectations):
    results = []
    totals = {str(budget): {"calls": 0, **{key: counts(0, 0) for key in METRICS}} for budget in BUDGETS}
    for scenario in scenarios:
        expected = expectations[scenario["id"]]
        traces = {}
        for budget in BUDGETS:
            key = str(budget)
            trace = run(scenario, budget)
            traces[key] = trace
            metrics = scores(trace, expected)
            trace["metrics"] = metrics
            totals[key]["calls"] += len(trace["calls"])
            for metric, values in metrics.items():
                for count, value in values.items():
                    totals[key][metric][count] += value
        results.append({"id": scenario["id"], "description": scenario["description"],
                        "booth_id": scenario["booth_id"], "expectation": expected, "runs": traces})
    return {
        "label": "Deterministic agent workflow over synthetic recording-booth data",
        "budgets": list(BUDGETS),
        "cases": results,
        "totals": totals,
    }
