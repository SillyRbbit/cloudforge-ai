"""Train and compare two offline routing policies on identical held-out incident notes."""
import argparse
from collections import Counter
import json
from pathlib import Path

from .model import Router, tokens


def fixture(name):
    return json.loads(Path(__file__).with_name(name + ".json").read_text(encoding="utf-8"))


def check_split(training, held_out):
    shared = training.keys() & held_out.keys()
    if shared:
        raise ValueError(f"incident IDs occur in both splits: {', '.join(sorted(shared))}")


def confusion(predictions, reviews):
    if predictions.keys() != reviews.keys():
        raise ValueError("predicted and reviewed incident IDs differ")
    return Counter((reviews[case]["team"], prediction) for case, prediction in predictions.items())


def report(name, matrix, teams):
    total = sum(matrix.values())
    correct = sum(matrix[t, t] for t in teams)
    print(f"\n{name}: {correct}/{total} correct")
    print("Rows: reviewed team | Columns: predicted team")
    print(f"{'':<18}" + "".join(f"{team:>18}" for team in teams) + "    Recall")
    for team in teams:
        counts = [matrix[team, predicted] for predicted in teams]
        recall = f"{matrix[team, team]}/{sum(counts)}" if sum(counts) else "N/A (0/0)"
        print(f"{team:<18}" + "".join(f"{count:>18}" for count in counts) + f"    {recall}")


def explain(case, text, majority, ranking, review):
    winner, runner = ranking[:2]
    print(f"\n{case}: {text}")
    print(f"Baseline: {majority} | Learned: {winner.team} | Reviewed: {review['team']}")
    print(f"Review: {review['reason']}")
    print(f"Log-score difference: {winner.team} minus {runner.team}")
    print(f"  Starting log-prior difference: {winner.log_prior - runner.log_prior:+.6f}")
    counts = Counter(tokens(text))
    for word in sorted(winner.contributions):
        delta = winner.contributions[word] - runner.contributions[word]
        print(f"  {word:<16} x{counts[word]}  {delta:+.6f}")
    unseen = sorted(counts.keys() - winner.contributions.keys())
    print(f"  Ignored unseen words: {', '.join(unseen) or 'none'}")
    print(f"  Final log-score difference: {winner.total - runner.total:+.6f}")


def main(argv=None):
    training = fixture("training")
    held_out = fixture("held_out")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", required=True, help="evaluate both policies")
    parser.add_argument("--case", choices=held_out, help="explain the score of one held-out note")
    args = parser.parse_args(argv)
    check_split(training, held_out)
    model = Router.fit(training)
    teams = sorted(model.documents)
    rankings = {case: model.rank(text) for case, text in held_out.items()}
    majority = model.majority
    baseline = dict.fromkeys(held_out, majority)
    learned = {case: ranking[0].team for case, ranking in rankings.items()}

    reviews = fixture("reviews")
    if any(row["team"] not in teams for row in reviews.values()):
        raise ValueError("reviewed team missing from training")
    print(f"Synthetic booth incidents | {len(training)} training, {len(held_out)} held out")
    print("Training notes: " + ", ".join(f"{team} {model.documents[team]}" for team in teams))
    report("Training majority", confusion(baseline, reviews), teams)
    report("Multinomial Naive Bayes", confusion(learned, reviews), teams)
    if args.case:
        case = args.case
        explain(case, held_out[case], majority, rankings[case], reviews[case])


if __name__ == "__main__":
    main()
