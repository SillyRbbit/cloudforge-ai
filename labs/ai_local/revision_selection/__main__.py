"""Compare the newest revision with the revision effective on a historical incident date."""
import argparse
from collections import Counter
import json
from pathlib import Path

from .selection import calendar_date, candidates_for, catalog, effective_on_date, latest_start


def fixture(name):
    return json.loads(Path(__file__).with_name(name + ".json").read_text(encoding="utf-8"))


def score(chosen, incident, expected):
    answer = None if chosen is None else {"citation": chosen.citation, "answer": chosen.instruction}
    return Counter(
        cases=1, exact=int(answer == expected), emitted=int(chosen is not None),
        outside=int(chosen is not None and not chosen.applies(incident)),
        requires_abstention=int(expected is None), correct_abstentions=int(expected is None and chosen is None),
    )


def fraction(numerator, denominator):
    return f"{numerator}/{denominator}" if denominator else "N/A (0/0)"


def compare(revisions, cases, expectations, detail):
    policies = {"Latest start": latest_start, "Incident date": effective_on_date}
    totals = {name: Counter() for name in policies}
    print("Synthetic recording-booth runbooks | fixed candidate revisions")
    print(f"{'Case':<17} {'Incident':<12} {'Latest start':<14} Incident date policy")
    for case_id, case in cases.items():
        incident = calendar_date(case["incident"])
        candidates = candidates_for(case, revisions)
        selections = {name: select(candidates, incident) for name, select in policies.items()}
        citations = [rev.citation if rev else "abstain" for rev in selections.values()]
        print(f"{case_id:<17} {incident.isoformat():<12} {citations[0]:<14} {citations[1]}")
        expected = expectations[case_id]
        if detail:
            print(f"\n{case['procedure']} | {case['question']}")
            print("Candidates (start inclusive, end exclusive):")
            for rev in candidates:
                state = "effective" if rev.applies(incident) else "outside period"
                print(f"  [{rev.citation}] [{rev.start}, {rev.end or 'open'}) {state} | {rev.instruction}")
        for name, chosen in selections.items():
            totals[name].update(score(chosen, incident, expected))
            if detail:
                answer = f"[{chosen.citation}] {chosen.instruction}" if chosen else "Abstain (no effective candidate)"
                print(f"{name}: {answer}")
        if detail:
            review = f"[{expected['citation']}] {expected['answer']}" if expected else "abstain"
            print(f"Reviewed answer: {review}")
    print("\nPolicy          Exact decisions    Out-of-period citations    Correct abstentions")
    for name, counts in totals.items():
        exact = fraction(counts["exact"], counts["cases"])
        outside = fraction(counts["outside"], counts["emitted"])
        abstentions = fraction(counts["correct_abstentions"], counts["requires_abstention"])
        print(f"{name:<15} {exact:<18} {outside:<25} {abstentions}")


def main(argv=None):
    cases = fixture("cases")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", required=True, help="run both revision selectors")
    parser.add_argument("--case", choices=cases, help="inspect one incident and its source passages")
    args = parser.parse_args(argv)
    try:
        revisions = catalog(fixture("revisions"))
        expectations = fixture("expectations")
        if cases.keys() != expectations.keys():
            raise ValueError("case and reviewed expectation IDs differ")
        selected = {args.case: cases[args.case]} if args.case else cases
        compare(revisions, selected, expectations, args.case is not None)
    except (ValueError, KeyError) as exc:
        parser.error(f"invalid fixture: {exc}")


if __name__ == "__main__":
    main()
