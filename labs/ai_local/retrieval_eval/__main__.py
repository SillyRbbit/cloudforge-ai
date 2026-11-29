import argparse
from statistics import mean

from .evaluation import load, metrics, rank


def detail(label, hits, passages, relevant, k):
    print(f"\n{label} — {len(hits)} positive-score matches")
    for i, hit in enumerate(hits, start=1):
        title = passages[hit.id]["title"]
        relevance = "relevant" if hit.id in relevant else "nonrelevant"
        cutoff = "top k" if i <= k else "below k"
        body = ", ".join(hit.body_terms) or "—"
        heading = ", ".join(hit.title_terms) or "—"
        print(f"  {i:2}  {hit.id}  {title}  | score {hit.score} | {relevance} | {cutoff}")
        print(f"      body [{body}]  title [{heading}]")
    if not hits:
        print("  No matching passages.")


def comparison_line(label, baseline, weighted):
    recall, rr = baseline
    weighted_recall, weighted_rr = weighted
    print(f"{label:<12} {recall:>7.3f} {weighted_recall:>9.3f} {weighted_recall-recall:>+8.3f}"
          f"   {rr:>7.3f} {weighted_rr:>9.3f} {weighted_rr-rr:>+8.3f}")


def macro_average(scores):
    recalls, reciprocal_ranks = zip(*scores)
    return mean(recalls), mean(reciprocal_ranks)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare lexical retrieval on synthetic archive runbooks.")
    parser.add_argument("--compare", action="store_true", help="show all queries and their macro averages")
    parser.add_argument("--query", metavar="ID", help="inspect matched passages for a query ID from the table")
    parser.add_argument("--k", type=int, default=3, help="number of ranked results scored (default 3)")
    parser.add_argument("--title-weight", type=int, default=2, help="points per distinct title match (default 2)")
    args = parser.parse_args(argv)
    if not args.compare and args.query is None:
        parser.error("choose --compare, --query ID, or both")
    if args.k < 1 or args.title_weight < 0:
        parser.error("--k must be positive and --title-weight must be nonnegative")
    try:
        passages, queries, judgments = load()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(f"Cannot read lab data: {exc}")
    if args.query is not None and args.query not in queries:
        parser.error("choose a query ID from: " + ", ".join(queries))

    print(f"Local lexical retrieval over synthetic data | k={args.k} | title weight={args.title_weight}")
    print(f"{'':13} {'Recall@' + str(args.k):^26}   {'RR@' + str(args.k):^26}")
    print(f"{'Query':12} {'Body':>7} {'Weighted':>9} {'Delta':>8}   {'Body':>7} {'Weighted':>9} {'Delta':>8}")
    baseline_metrics, weighted_metrics = [], []
    selected = queries if args.compare else [args.query]
    for key in selected:
        query = queries[key]["text"]
        relevant = judgments[key]
        base = rank(query, passages)
        weighted = rank(query, passages, args.title_weight)
        baseline_metrics.append(metrics(base, relevant, args.k))
        weighted_metrics.append(metrics(weighted, relevant, args.k))
        comparison_line(key, baseline_metrics[-1], weighted_metrics[-1])
        if key == args.query:
            inspected = query, relevant, base, weighted
    if args.compare:
        comparison_line("Mean", macro_average(baseline_metrics), macro_average(weighted_metrics))
        print("Mean RR is MRR. Deltas are weighted minus body-only.")
    if args.query is not None:
        query, relevant, base, weighted = inspected
        print(f"\nQuery {args.query}: {query}")
        detail("Body only", base, passages, relevant, args.k)
        detail(f"Title weight {args.title_weight}", weighted, passages, relevant, args.k)
        print("\nRelevance judgments")
        for key, reason in relevant.items():
            print(f"  {key}: {reason}")


if __name__ == "__main__":
    main()
