"""Compare a small offline runbook question-answering pipeline."""
import argparse
import json

from .evaluation import METRICS, load, report


def show_count(value):
    numerator, denominator = value["numerator"], value["denominator"]
    return f"{numerator}/{denominator}" if denominator else "0/0 N/A"


def show_row(key, config, metrics):
    values = [show_count(metrics[metric]) for metric in METRICS]
    print(f"{key:10} {config:16} " + " ".join(f"{value:>18}" for value in values))


def show_detail(case):
    print(f"\n{case['id']} — {case['question']}")
    judgment = case["judgment"]
    print("Reference evidence")
    print(f"  {judgment['note']}")
    for key in judgment["required"]:
        print(f"  Required {key} — " + " ".join(judgment["support"][key].values()))
    for name, result in case["runs"].items():
        print(f"\n{name} | query terms " + (", ".join(result["query_terms"]) or "none"))
        for position, hit in enumerate(result["ranked"], start=1):
            body = ", ".join(hit["body_matches"]) or "—"
            title = ", ".join(hit["title_matches"]) or "—"
            relevance = "relevant" if hit["id"] in judgment["relevant"] else "not judged relevant"
            print(f"  {position}. {hit['id']} {hit['title']} | score {hit['score']} | "
                  f"body [{body}] title [{title}] | best sentence matches {hit['best_sentence_match_count']} | {relevance}")
        if not result["ranked"]:
            print("  No retrieved passages.")
        answer = result["answer"]
        print(f"  {answer['decision'].capitalize()} — {answer['reason']}")
        for item in answer["extracts"]:
            evidence = judgment["support"].get(item["id"], {}).get(item["passage_id"])
            print(f"    [{item['passage_id']} · {item['id']}] {item['text']}")
            print("    Sentence matches — " + ", ".join(item["matched_terms"]))
            print(f"    Judgment — {evidence or 'Unsupported for this question.'}")


def display(data, show_case):
    print(data["label"])
    for name, config in data["configurations"].items():
        print(f"{name}: k={config['k']}, title weight={config['title_weight']}, "
              f"sentence threshold={config['minimum_evidence_terms']}")
    print()
    print(f"{'Case':10} {'Configuration':16} " + " ".join(f"{label:>18}" for label in METRICS.values()))
    for case in data["cases"]:
        for name, result in case["runs"].items():
            show_row(case["id"], name, result["metrics"])
        if case["regressions"]:
            print("  Regression — " + ", ".join(METRICS[key] for key in case["regressions"]))
    if not show_case:
        for name, scores in data["totals"].items():
            show_row("Pooled", name, scores)
    if show_case:
        show_detail(data["cases"][0])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compare", action="store_true", help="show both configurations (default)")
    mode.add_argument("--config", choices=["body-only", "title-weighted"], help="show one configuration")
    parser.add_argument("--k", default=3, type=int, help="retrieval cutoff (default 3)")
    parser.add_argument("--title-weight", default=2, type=int, help="points per title match (default 2)")
    parser.add_argument("--case", metavar="ID", help="inspect one question and its evidence")
    parser.add_argument("--json", action="store_true", help="print the reproducible evaluation report")
    args = parser.parse_args(argv)
    if args.k < 1 or args.title_weight < 0:
        parser.error("--k must be positive and --title-weight must be nonnegative")
    try:
        passages, questions, judgments = load()
        if args.case is not None:
            if args.case not in questions:
                parser.error("choose a case from " + ", ".join(questions))
            questions = {args.case: questions[args.case]}
        weights = {"body-only": 0, "title-weighted": args.title_weight}
        if args.config:
            weights = {args.config: weights[args.config]}
        data = report(passages, questions, judgments, args.k, weights)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        display(data, args.case is not None)


if __name__ == "__main__":
    main()
