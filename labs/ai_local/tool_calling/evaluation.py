"""Score policy traces against separate synthetic reference expectations."""
import json
from pathlib import Path

from .policies import trust_proposal, validate_and_lookup

DATA = Path(__file__).resolve().parent
POLICIES = {"trust-proposal": trust_proposal, "validate-and-lookup": validate_and_lookup}
METRICS = {
    "routing": "Correct routing",
    "supported_claims": "Supported claims",
    "missing_evidence": "Missing evidence",
}


def load(directory=DATA):
    def read(name):
        return json.loads((directory / name).read_text(encoding="utf-8"))

    world, cases, expectations = read("world.json"), read("cases.json"), read("expectations.json")
    ids = {case["id"] for case in cases}
    if not ids or len(ids) != len(cases) or ids != expectations.keys():
        raise ValueError("Each case needs a unique ID and exactly one reference expectation.")
    return world, cases, expectations


def counts(numerator, denominator):
    return {"numerator": int(numerator), "denominator": int(denominator)}


def evaluate(result, expected):
    expected_call = expected.get("call")
    correct_route = result["route"] == expected["route"] and result["selected_call"] == expected_call
    claim = result["claim"]
    evidence = result["evidence"]
    supported = bool(
        claim and claim == expected.get("claim")
        and result["validation"]["state"] == "passed" and result["executed_call"] == expected_call
        and result["evidence_source"] == "simulator" and isinstance(evidence, dict)
        and evidence.get("outcome") == "ok" and all(evidence.get(key) == value for key, value in claim.items())
    )
    missing = expected["disposition"] not in {"procedure", "status"}
    handled = missing and claim is None and result["disposition"] == expected["disposition"]
    return {
        "routing": counts(correct_route, 1),
        "supported_claims": counts(supported, claim is not None),
        "missing_evidence": counts(handled, missing),
    }


def report(world, cases, expectations):
    rows = []
    totals = {name: {key: counts(0, 0) for key in METRICS} for name in POLICIES}
    for case in cases:
        expected = expectations[case["id"]]
        outcomes = {}
        for name, policy in POLICIES.items():
            result = policy(case, world)
            scores = evaluate(result, expected)
            outcomes[name] = {**result, "metrics": scores}
            for metric, tally in scores.items():
                for field, value in tally.items():
                    totals[name][metric][field] += value
        rows.append({**case, "expectation": expected, "policies": outcomes})
    return {"label": "Deterministic tool calling over synthetic recording-booth data",
            "cases": rows, "totals": totals}
