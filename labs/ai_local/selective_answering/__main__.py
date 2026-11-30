"""Compare always answering with a threshold chosen using development data."""
import argparse
from itertools import groupby
import json
from pathlib import Path

from .evaluation import answers, measure, tune


def fixture(name):
    return json.loads(Path(__file__).with_name(name + ".json").read_text(encoding="utf-8"))


def load_split(case_file, review_file):
    cases, reviews = fixture(case_file), fixture(review_file)
    if not cases or cases.keys() != reviews.keys():
        raise ValueError(f"{case_file}: expected a nonempty set with a review for each case ID")
    for case_id, case in cases.items():
        if type(case["score"]) is not int or not 0 <= case["score"] <= 100:
            raise ValueError(f"{case_id}: expected an integer score from 0 to 100")
        if type(reviews[case_id]["correct"]) is not bool:
            raise ValueError(f"{case_id}: expected a boolean correctness label")
    return cases, reviews


def ratio(n, d):
    return f"{n}/{d}" if d else "N/A (0/0)"


def row(label, counts):
    return (f"{label:<23} {ratio(counts.answered, counts.total):<12} "
            f"{ratio(counts.wrong, counts.answered):<12}")


def development_report(table, chosen):
    print("Development | synthetic ranking signals, integer cutoffs 0–100")
    print("Cutoffs                 Coverage     Error        Meets 1/5 limit")
    for counts, thresholds in groupby(table, key=table.get):
        group = list(thresholds)
        label = str(group[0]) if len(group) == 1 else f"{group[0]}–{group[-1]}"
        print(row(label, counts), "yes" if counts.qualifies else "no")
    if chosen is None:
        print("No development cutoff qualifies. The tuned policy is unavailable.")
    else:
        print(f"Frozen cutoff: {chosen} (greatest qualifying coverage, lowest cutoff on a tie).")


def outcome(correct, answered):
    if answered:
        return "correct answer" if correct else "wrong answer emitted"
    return "correct answer withheld" if correct else "error prevented"


def case_report(case_id, case, review, policies):
    print(f"\n{case_id} | synthetic score {case['score']}")
    print(f"Question: {case['question']}\nSource: {case['passage']}\nProposed answer: {case['answer']}")
    for label, cutoff in policies.items():
        emits = answers(case, cutoff)
        action = "answer" if emits else "abstain"
        print(f"{label}: {action} ({outcome(review['correct'], emits)})")
    print(f"Reviewed rationale: {review['rationale']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", required=True, help="compare answer policies")
    parser.add_argument("--development-only", action="store_true", help="show only development evidence")
    parser.add_argument("--threshold", type=int, metavar="N", help="also evaluate a learner-selected cutoff")
    parser.add_argument("--case", metavar="ID", help="inspect a development or test case")
    args = parser.parse_args(argv)
    if args.threshold is not None and not 0 <= args.threshold <= 100:
        parser.error("--threshold must be an integer from 0 to 100")

    dev, dev_reviews = load_split("development", "development_reviews")
    table, chosen = tune(dev, dev_reviews)
    development_report(table, chosen)
    # Scores are nonnegative, so cutoff zero is the always-answer baseline.
    policies = {"Always answer": 0}
    if chosen is not None:
        policies[f"Tuned (>= {chosen})"] = chosen
    if args.threshold is not None:
        policies[f"Learner (>= {args.threshold})"] = args.threshold
    if args.development_only:
        if args.case:
            if args.case not in dev:
                parser.error("--development-only requires a development case ID")
            case_report(args.case, dev[args.case], dev_reviews[args.case], policies)
        return

    cases, reviews = load_split("test_cases", "test_reviews")
    if cases.keys() & dev.keys():
        parser.error("development and test case IDs must be disjoint")
    if args.case and args.case not in cases and args.case not in dev:
        parser.error("unknown case ID; choose from " + ", ".join([*dev, *cases]))
    print("\nHeld-out test")
    print("Policy                  Coverage     Error")
    for label, cutoff in policies.items():
        print(row(label, measure(cases, reviews, cutoff)).rstrip())
    if chosen is not None:
        print("\nTuned policy decisions")
        for case_id, case in cases.items():
            print(f"  {case_id:<18} {case['score']:>3}  {outcome(reviews[case_id]['correct'], answers(case, chosen))}")
    if args.case:
        if args.case in dev:
            case_report(args.case, dev[args.case], dev_reviews[args.case], policies)
        else:
            case_report(args.case, cases[args.case], reviews[args.case], policies)


if __name__ == "__main__":
    main()
