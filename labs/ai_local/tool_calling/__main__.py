"""Compare two offline tool-calling policies."""
import argparse
import json

from .evaluation import METRICS, load, report


def show_row(case, policy, metrics):
    values = [f"{m['numerator']}/{m['denominator']}" if m["denominator"] else "0/0 N/A"
              for m in (metrics[name] for name in METRICS)]
    print(f"{case:13} {policy:21} " + " ".join(f"{value:>17}" for value in values))


def detail(case):
    def inline(value):
        return json.dumps(value, sort_keys=True) if value is not None else "none"

    print(f"\n{case['id']} — {case['question']}")
    proposal = case["proposal"] or {}
    print(f"Proposed call — {inline(proposal.get('call'))}")
    print(f"Proposed result — {inline(proposal.get('result'))}")
    print(f"Reference — {case['expectation']['reason']}")
    for name, result in case["policies"].items():
        print(f"\n{name}")
        validation = result["validation"]
        explanation = f" — {validation['reason']}" if validation["reason"] else ""
        print(f"  Route — {result['route']}")
        print(f"  Validation — {validation['state']}{explanation}")
        call = result["executed_call"]
        print(f"  Executed — yes, {inline(call)}" if call else "  Executed — no")
        if result["evidence_source"] == "simulator":
            print(f"  Tool result — {inline(result['evidence'])}")
        elif result["evidence_source"] == "proposal":
            print("  Evidence — unverified proposed result")
        print(f"  Answer — {result['answer']}")


def display(data, case_id):
    print(data["label"])
    print(f"\n{'Case':13} {'Policy':21} " + " ".join(f"{label:>17}" for label in METRICS.values()))
    for case in data["cases"]:
        for name, result in case["policies"].items():
            show_row(case["id"], name, result["metrics"])
    if case_id:
        detail(data["cases"][0])
    else:
        for name, totals in data["totals"].items():
            show_row("Pooled", name, totals)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", help="compare both policies (default)")
    parser.add_argument("--case", metavar="ID", help="inspect a case from the comparison table")
    parser.add_argument("--json", action="store_true", help="emit the deterministic comparison as JSON")
    args = parser.parse_args(argv)
    try:
        world, cases, expectations = load()
        if args.case is not None:
            matches = [case for case in cases if case["id"] == args.case]
            if not matches:
                parser.error("choose a case from " + ", ".join(case["id"] for case in cases))
            cases = matches
        data = report(world, cases, expectations)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        display(data, args.case)


if __name__ == "__main__":
    main()
