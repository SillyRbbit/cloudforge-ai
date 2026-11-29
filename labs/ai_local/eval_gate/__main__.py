"""Report whether a synthetic evaluation candidate meets the release rules."""
import argparse
import json
from pathlib import Path
import sys

from .gate import compare, load

DATA = Path(__file__).resolve().parent
RULES = {
    "pooled_coverage_decreased": "Pooled grounded coverage decreased.",
    "case_coverage_decreased": "Grounded coverage decreased.",
    "lost_abstention": "The candidate answered a question where the baseline correctly abstained.",
}


def fraction(value):
    numerator, denominator = value["numerator"], value["denominator"]
    return f"{numerator}/{denominator}" if denominator else "0/0 N/A"


def display(result):
    first, second = result["baseline"], result["candidate"]
    pooled = result["pooled_grounded_coverage"]
    print(f"Gate {result['status']} | {second} against {first}")
    print(f"Pooled grounded coverage {fraction(pooled[first])} → {fraction(pooled[second])}")
    print(f"Cases {result['case_count']} | unanswerable {result['unanswerable_cases']}")
    for finding in result["findings"]:
        print()
        if "case_id" not in finding:
            print(RULES[finding["rule"]])
            continue
        print(f"{finding['case_id']} — {RULES[finding['rule']]}")
        print(f"  {finding['question']}")
        if finding["required"]:
            print("  Required claims — " + ", ".join(finding["required"]))
        for side, name in (("baseline", first), ("candidate", second)):
            trace = finding[side]
            print(f"  {name} | coverage {fraction(trace['grounded_coverage'])} | {trace['decision']}")
            print(f"    {trace['reason']}")
            for extract in trace["extracts"]:
                print(f"    [{extract['passage_id']} · {extract['id']}] {extract['text']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", nargs="?", const="blocked", choices=("blocked", "passing"),
                        help="run the blocked fixture by default, or choose passing")
    source.add_argument("--report", type=Path, help="read an existing comparison report")
    parser.add_argument("--baseline", default="body-only", help="baseline configuration name")
    parser.add_argument("--candidate", default="title-weighted", help="candidate configuration name")
    parser.add_argument("--json", action="store_true", help="emit the decision and evidence as JSON")
    args = parser.parse_args(argv)
    try:
        path = DATA / f"{args.demo}.json" if args.demo else args.report
        result = compare(load(path), args.baseline, args.candidate)
    except (OSError, ValueError, RecursionError) as exc:
        if args.json:
            print(json.dumps({"status": "invalid", "error": str(exc)}, sort_keys=True))
        else:
            print(f"Invalid report — {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        display(result)
    return int(result["status"] == "blocked")


if __name__ == "__main__":
    sys.exit(main())
