import argparse
from pathlib import Path

from .evaluation import CANDIDATES, DATA, load_case, pool, read, score


def report(rows):
    print(f"{'Case':<10} {'Answer':<7} {'Citation precision':>18} {'Grounded coverage':>18} {'Abstention accuracy':>20}")
    for key, candidate, counts in rows:
        values = []
        for hits, total in counts:
            rate = f"{hits / total:.0%}" if total else "N/A"
            values.append(f"{hits}/{total} {rate}")
        print(f"{key:<10} {candidate:<7} {values[0]:>18} {values[1]:>18} {values[2]:>20}")


def inspect(question, judgment, fixture, passages):
    print("\n" + question["question"])
    required = judgment["required"]
    print("Required claims:", ", ".join(required) or "none (unanswerable)")
    if judgment.get("rationale"):
        print(judgment["rationale"])
    print("Decisions: " + " | ".join(
        f"{name}: {'answer' if 'claims' in fixture[name] else 'abstain'}" for name in CANDIDATES
    ))
    shown = set()
    for claim, words in question["claims"].items():
        support = judgment["support"][claim]
        shown.update(support)
        print(f"\n{claim} — {words}")
        cells = []
        for name in CANDIDATES:
            claims = fixture[name].get("claims", {})
            cell = "omitted"
            if claim in claims:
                citations = dict.fromkeys(claims[claim])
                shown.update(citations)
                cell = ", ".join(f"{p} {'supports' if p in support else 'unsupported'}" for p in citations)
                cell = cell or "claimed without a citation"
            cells.append(f"{name}: {cell}")
        print("  " + " | ".join(cells))
        for passage, reason in support.items():
            print(f"  Judgment {passage}: {reason}")
        if not support:
            print("  Judgment: no passage supports this claim.")
    for key in sorted(shown):
        print(f"\n{key} — {passages[key]['title']}\n  {passages[key]['text']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare citations for two fictional booth runbook answers.")
    parser.add_argument("--compare", action="store_true", help="show all cases and pooled counts")
    parser.add_argument("--case", metavar="ID", help="inspect one case by its ID")
    parser.add_argument("--responses", type=Path, help="use an edited response file for the selected case")
    args = parser.parse_args(argv)
    if not (args.compare or args.case) or (args.responses and not args.case):
        parser.error("choose --compare or --case ID; --responses requires --case ID")
    try:
        passages = read(DATA / "passages.json")
        questions = read(DATA / "questions.json")
        judgments = read(DATA / "judgments.json")
        if questions.keys() != judgments.keys() or not questions:
            raise ValueError("questions and judgments must describe the same nonempty suite")
        if args.case is not None and args.case not in questions:
            raise ValueError("choose a case from " + ", ".join(questions))
        rows = []
        totals = {name: [] for name in CANDIDATES}
        for key in (questions if args.compare else [args.case]):
            path = DATA / "cases" / f"{key}.json"
            if key == args.case and args.responses:
                path = args.responses
            fixture = load_case(key, questions[key], judgments[key], passages, path)
            for name in CANDIDATES:
                counts = score(fixture[name], judgments[key])
                totals[name].append(counts)
                rows.append((key, name, counts))
            if key == args.case:
                selected = fixture
        if args.compare:
            rows.extend(("Pooled", name, pool(totals[name])) for name in CANDIDATES)
        print("Offline citation evaluation | synthetic data | support from supplied judgment labels")
        report(rows)
        if args.case:
            inspect(questions[args.case], judgments[args.case], selected, passages)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
