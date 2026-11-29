"""Compare two extraction conditions for the same recording-booth notes."""
import argparse
import json
from pathlib import Path
import sys
import textwrap

from labs.ai_local.inference_benchmark.client import RequestFailure, loopback_endpoint, require_installed_model

from .ollama import extract
from .ticket import FIELDS, Observation, evaluate

CONDITIONS = ("prompt only", "schema format")
METRICS = (("JSON parsed", "parsed"), ("schema compliant", "compliant"), ("exact ticket", "exact"))


def fixture(name):
    return json.loads(Path(__file__).with_name(name + ".json").read_text(encoding="utf-8"))


def case_detail(note, expected, observations, scores):
    print(f"\nSource note: {note}")

    def columns(label, left, right):
        # Escape control characters in generated text before rendering it in a terminal.
        print(label)
        lines = [textwrap.wrap(value, width=42, replace_whitespace=False) or [""] for value in (left, right)]
        for i in range(max(map(len, lines))):
            cells = [column[i] if i < len(column) else "" for column in lines]
            print(f"  {cells[0]:<42} | {cells[1]}")

    for label, obs in zip(CONDITIONS, observations):
        raw = ascii(obs.raw) if obs.raw is not None else "(no response)"
        print(f"Raw response, {label}: {raw}")
    columns("Condition", *CONDITIONS)
    columns("Validation", *[score.detail for score in scores])
    for field in FIELDS:
        def field_value(score):
            if score.values is None:
                return "unavailable"
            if field not in score.values:
                return "(missing)"
            value = score.values[field]
            mark = "match" if value == expected[field] else "mismatch"
            return f"{json.dumps(value)} [{mark}]"

        columns(f"{field} (expected {json.dumps(expected[field])})", *map(field_value, scores))


def compare(notes, expected, observe, inspect):
    totals = [[0, 0, 0], [0, 0, 0]]
    failures = [0, 0]
    for case, note in notes.items():
        observations = [observe(case, note, condition) for condition in CONDITIONS]
        scores = [evaluate(obs, expected[case]) for obs in observations]
        changes = []
        for index, (label, attribute) in enumerate(METRICS):
            before, after = [getattr(score, attribute) for score in scores]
            totals[0][index] += before
            totals[1][index] += after
            if before != after:
                changes.append(f"{label} {'improved' if after else 'regressed'}")
        for index, obs in enumerate(observations):
            failures[index] += obs.error is not None
        if any(obs.error is not None for obs in observations):
            changes = ["comparison incomplete"]
        print(f"{case}: {scores[0].detail} -> {scores[1].detail} ({', '.join(changes) or 'unchanged'})")
        if inspect:
            case_detail(note, expected[case], observations, scores)
    print("\nCondition         JSON parsed   Schema compliant   Exact ticket   Runtime failures")
    for condition, counts, failed in zip(CONDITIONS, totals, failures):
        fractions = [f"{value}/{len(notes)}" for value in [*counts, failed]]
        print(f"{condition:<17} {fractions[0]:<13} {fractions[1]:<18} {fractions[2]:<14} {fractions[3]}")
    return int(any(failures))


def main(argv=None):
    notes = fixture("notes")
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true", help="replay synthetic responses offline")
    mode.add_argument("--url", help="existing numeric HTTP loopback endpoint")
    parser.add_argument("--model", help="exact installed local Ollama model tag")
    parser.add_argument("--case", choices=notes, help="compare one note in detail")
    args = parser.parse_args(argv)
    if (args.url is None) != (args.model is None):
        parser.error("use --url and --model together")
    if args.case:
        notes = {args.case: notes[args.case]}
    if args.demo:
        scripted = fixture("replay")
        print("Synthetic evidence: scripted responses in both conditions.")

        def observe(case, note, condition):
            return Observation(raw=scripted[condition][case])
    else:
        try:
            endpoint = loopback_endpoint(args.url)
            require_installed_model(endpoint, args.model, 5)
        except (ValueError, RequestFailure) as exc:
            print(f"Ollama preflight failed at {ascii(args.url)}: {exc}", file=sys.stderr)
            return 1
        print(f"Local model evidence: {ascii(args.model)} on synthetic notes at {endpoint.url}.")

        def observe(case, note, condition):
            return extract(endpoint, args.model, note, condition == "schema format")

    return compare(notes, fixture("expected"), observe, args.case is not None)


if __name__ == "__main__":
    sys.exit(main())
