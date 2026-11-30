"""Compare note-level and incident-level separation on the same synthetic test notes."""
import argparse
import json
from pathlib import Path

from .classifier import predict


def fixture(name):
    return json.loads(Path(__file__).with_name(name + ".json").read_text(encoding="utf-8"))


def reference_sets(split):
    shared, swaps = split["shared"], split["replacements"]
    return {
        "Note split": shared + [swap["paraphrase"] for swap in swaps],
        "Incident split": shared + [swap["independent"] for swap in swaps],
    }


def validate(notes, teams, split):
    test = split["test"]
    if notes.keys() != teams.keys():
        raise ValueError("every note needs a reviewed team")
    slots = test + split["shared"] + [value for swap in split["replacements"] for value in swap.values()]
    if len(slots) != len(set(slots)) or set(slots) != set(notes):
        raise ValueError("expected a distinct, known note ID in every manifest slot")
    test_groups = {notes[n]["incident"] for n in test}
    if len(test_groups) != len(test):
        raise ValueError("test notes must represent distinct incidents")
    for swap in split["replacements"]:
        old, new = swap["paraphrase"], swap["independent"]
        if teams[old] != teams[new] or notes[old]["incident"] not in test_groups:
            raise ValueError("each swap needs a test-incident paraphrase and a label-matched replacement")
    if any(notes[n]["incident"] in test_groups for n in reference_sets(split)["Incident split"]):
        raise ValueError("incident split contains a test incident")


def routes(notes, teams, test, reference_ids):
    references = {n: (notes[n]["text"], teams[n]) for n in reference_ids}
    return {n: predict(notes[n]["text"], references) for n in test}


def team_name(match):
    return match.team if match else "abstain"


def compare(notes, teams, split, case):
    validate(notes, teams, split)
    test = split["test"]
    test_groups = {notes[n]["incident"] for n in test}
    results = {}
    print("Synthetic booth incidents | same test notes in both runs")
    print("Reference set    Notes   Test incidents represented   Correct routes")
    for label, ids in reference_sets(split).items():
        predictions = routes(notes, teams, test, ids)
        results[label] = predictions
        represented = test_groups & {notes[n]["incident"] for n in ids}
        correct = sum(match is not None and match.team == teams[n] for n, match in predictions.items())
        print(f"{label:<16} {len(ids):<7} {len(represented)}/{len(test_groups):<25} {correct}/{len(test)}")

    before, after = results["Note split"], results["Incident split"]
    print("\nNote  Note split         Incident split     Reviewed team      Change")
    for n in test:
        first, second = team_name(before[n]), team_name(after[n])
        print(f"{n:<5} {first:<18} {second:<18} {teams[n]:<18} {'changed' if first != second else 'same'}")

    if case:
        print(f"\nTest {case} | incident {notes[case]['incident']} | {notes[case]['text']}")
        for label, predictions in results.items():
            match = predictions[case]
            if match is None:
                print(f"{label}: no shared words with any reference; abstain")
                continue
            note = notes[match.note_id]
            print(f"{label}: {match.note_id} | incident {note['incident']} | {note['text']}")
            print(f"  Shared words: {', '.join(match.shared)}")
            print(f"  Intersection/union: {len(match.shared)}/{match.union_size} | predicted team: {match.team}")
        print(f"Reviewed team: {teams[case]}")


def main(argv=None):
    split = fixture("splits")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", required=True, action="store_true", help="compare both reference sets")
    parser.add_argument("--case", choices=split["test"], help="inspect both nearest neighbors for one test note")
    args = parser.parse_args(argv)
    compare(fixture("notes"), fixture("teams"), split, args.case)


if __name__ == "__main__":
    main()
