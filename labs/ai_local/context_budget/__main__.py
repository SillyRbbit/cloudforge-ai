"""Compare the evidence available under two context packing policies."""
import argparse
import json
from pathlib import Path

from .packing import POLICIES, pack


def load_fixture(name):
    return json.loads(Path(__file__).with_name(name + ".json").read_text(encoding="utf-8"))


def validate(passages, questions, judgments):
    if questions.keys() != judgments.keys():
        raise ValueError("question and judgment IDs differ")
    for case, question in questions.items():
        ranking = question["ranking"]
        if len(ranking) != len(set(ranking)):
            raise ValueError(f"{case}: duplicate passage in ranking")
        if not judgments[case]:
            raise ValueError(f"{case}: missing required facts")
        references = set(ranking)
        for fact, sources in judgments[case].items():
            if not sources:
                raise ValueError(f"{case}: no supporting passage for {fact}")
            references.update(sources)
        unknown = references.difference(passages)
        if unknown:
            raise ValueError(f"{case}: unknown passage IDs: {', '.join(sorted(unknown))}")


def fact_evidence(facts, passage_ids):
    """Each fact receives at most one credit, regardless of the number of witnesses."""
    available = set(passage_ids)
    return {fact: [source for source in sources if source in available] for fact, sources in facts.items()}


def supported_count(evidence):
    return sum(bool(sources) for sources in evidence.values())


def comparison(passages, questions, judgments, budget, detail):
    print(f"Synthetic recording-booth runbooks | context budget: {budget} words (teaching approximation)")
    print("case / policy                    retrieved facts    packed facts    complete questions")
    retrieved_total = 0
    fact_total = 0
    packed_totals = dict.fromkeys(POLICIES, 0)
    complete_totals = dict.fromkeys(POLICIES, 0)
    for case, question in questions.items():
        ranking = question["ranking"]
        facts = judgments[case]
        retrieved = fact_evidence(facts, ranking)
        retrieved_count = supported_count(retrieved)
        retrieved_total += retrieved_count
        fact_total += len(facts)
        print(case)
        if detail:
            print(question["question"])
            print("Retrieved text in original rank order:")
            for rank, pid in enumerate(ranking, 1):
                print(f"  {rank}. {pid} | {passages[pid]}")
        for policy in POLICIES:
            trace = pack(passages, ranking, budget, policy)
            kept = fact_evidence(facts, [row.passage_id for row in trace if row.included])
            count = supported_count(kept)
            complete = int(count == len(facts))
            packed_totals[policy] += count
            complete_totals[policy] += complete
            print(f"  {policy:<30} {retrieved_count}/{len(facts):<17} {count}/{len(facts):<14} {complete}/1")
            if detail:
                print("    Scan order: original rank / passage / cost / decision / words left")
                for row in trace:
                    decision = "include" if row.included else "skip"
                    print(f"    #{row.rank} {row.passage_id:<18} {row.cost:>3}   {decision:<7} {row.remaining:>3}")
                for fact in facts:
                    before = ", ".join(retrieved[fact]) or "none"
                    after = ", ".join(kept[fact]) or "none"
                    print(f"    {fact}  [retrieved: {before}; packed: {after}]")
    print("Total")
    for policy in POLICIES:
        print(f"  {policy:<30} {retrieved_total}/{fact_total:<17} {packed_totals[policy]}/{fact_total:<14} "
              f"{complete_totals[policy]}/{len(questions)}")


def main(argv=None):
    passages = load_fixture("passages")
    questions = load_fixture("questions")
    judgments = load_fixture("judgments")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", required=True, help="compare both packing policies")
    parser.add_argument("--budget", type=int, default=80, help="positive word budget (default 80)")
    parser.add_argument("--case", choices=questions, help="inspect one ranking and both decision traces")
    args = parser.parse_args(argv)
    if args.budget < 1:
        parser.error("budget must be a positive integer")
    try:
        validate(passages, questions, judgments)
    except ValueError as exc:
        parser.error(str(exc))
    selected = {args.case: questions[args.case]} if args.case else questions
    comparison(passages, selected, judgments, args.budget, args.case is not None)


if __name__ == "__main__":
    main()
