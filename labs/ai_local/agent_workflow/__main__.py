"""Compare call budgets in an offline, multi-step agent workflow."""
import argparse
import json

from .evaluation import METRICS, load, report


def show_row(case, budget, calls, metrics):
    values = []
    for key in METRICS:
        value = metrics[key]
        values.append(f"{value['numerator']}/{value['denominator']}" if value["denominator"] else "0/0 N/A")
    print(f"{case:16} {budget:>6} {calls:>5} " + " ".join(f"{value:>17}" for value in values))


def detail(case):
    print(f"\n{case['id']} — {case['description']}")
    print("Reference — " + case["expectation"]["note"])
    for budget, trace in case["runs"].items():
        expected = case["expectation"]["budgets"][budget]
        print(f"\nBudget {budget}")
        for call in trace["calls"]:
            print(f"  {call['number']}. {call['tool']}({call['record_id']}) attempt {call['attempt']} "
                  f"→ {call['outcome']} | {call['budget_remaining']} remaining")
            if call["retry_reason"]:
                print(f"     {call['retry_reason']}")
            print("     Receipt " + json.dumps(call["receipt"], sort_keys=True))
        stop = trace["stop"]
        print(f"  Stop — {stop['reason']} at {stop['tool']}({stop['record_id']})")
        if trace["claims"]:
            for item in trace["claims"]:
                print(f"  Confirmed {item['kind']} {item['record_id']} has status {item['status']} "
                      f"from call {item['call_number']}, receipt {item['receipt_id']}.")
        else:
            print("  No status confirmed.")
        claims = ", ".join(expected["claims"]) or "none"
        print(f"  Expected — {expected['calls']} calls, {expected['stop']}, confirmed {claims}.")


def display(data, selected):
    print(data["label"])
    print(f"\n{'Case':16} {'Budget':>6} {'Calls':>5} " + " ".join(f"{label:>17}" for label in METRICS.values()))
    for case in data["cases"]:
        for budget, trace in case["runs"].items():
            show_row(case["id"], budget, len(trace["calls"]), trace["metrics"])
    if selected:
        detail(data["cases"][0])
    else:
        for budget, totals in data["totals"].items():
            show_row("Pooled", budget, totals["calls"], totals)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", help="compare two-call and three-call budgets (default)")
    parser.add_argument("--case", metavar="ID", help="show a case with ordered calls and source receipts")
    parser.add_argument("--json", action="store_true", help="emit the deterministic report as JSON")
    args = parser.parse_args(argv)
    try:
        scenarios, expectations = load()
        if args.case is not None:
            selected = [scenario for scenario in scenarios if scenario["id"] == args.case]
            if not selected:
                parser.error("choose a case from " + ", ".join(scenario["id"] for scenario in scenarios))
            scenarios = selected
        data = report(scenarios, expectations)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        display(data, args.case is not None)


if __name__ == "__main__":
    main()
