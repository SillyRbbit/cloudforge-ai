"""Offline workloads-03 HPA snapshot exercise. Run with Python 3."""
import argparse
from fractions import Fraction
import json
from math import ceil
from pathlib import Path


FIXTURES = Path(__file__).resolve().parent / "fixtures"
CARDS = {
    "spec": ("HPA spec", "hpaSpec"),
    "status": ("HPA status", "hpaStatus"),
    "deployment": ("Deployment template, scale target and ready replicas", "deployment"),
    "pods": ("Admitted Pod specs and readiness", "pods"),
    "samples": ("Per-Pod CPU measurements", "samples"),
}
EVIDENCE = {
    "ceiling": "ScalingLimited is True. The requested CPU and usage imply more replicas than maxReplicas.",
    "request": "ScalingActive is False. Fresh samples exist, but the admitted containers have no requested CPU denominator.",
    "metrics": "The metrics service supplied no recent CPU samples for these Pods.",
    "idle": "An unavailable utilization reading means that the containers consumed zero CPU.",
}
CHANGES = {
    "maximum": "Raise maxReplicas to 5 if the ceiling is lower.",
    "request": "Add the approved 250m request to the API template if it is missing.",
    "metrics": "Repair the metrics service.",
    "wait": "Leave the configuration as it is and wait for another identical sample.",
}


def load_case(letter):
    return json.loads((FIXTURES / f"inventory-{letter}.v1.json").read_text(encoding="utf-8"))


def calculate(snapshot):
    """One CPU metric, ready Pods, fresh millicore samples and no rate limit."""
    samples = {row["name"]: row["containers"][0] for row in snapshot["samples"]}
    usage = requests = 0
    for pod in snapshot["pods"]:
        container = pod["spec"]["containers"][0]
        request = container["resources"]["requests"].get("cpu")
        if request is None:
            return None, None
        sample = samples[pod["name"]]
        usage += int(sample["usage"]["cpu"][:-1])
        requests += int(request[:-1])
    utilization = Fraction(100 * usage, requests)
    target = snapshot["hpaSpec"]["metrics"][0]["resource"]["target"]["averageUtilization"]
    return utilization, ceil(snapshot["hpaStatus"]["currentReplicas"] * utilization / target)


def grade(snapshot, prediction, evidence, change):
    utilization, raw = calculate(snapshot)
    spec = snapshot["hpaSpec"]
    desired = snapshot["deployment"]["spec"]["replicas"]
    if raw is None:
        expected_evidence, effective_change = "request", "request"
        math_feedback = (
            f"Utilization and the raw recommendation are unknown. All three samples show 200m, "
            f"but none of the containers has a CPU request. This metric produced no new recommendation. "
            f"The last desired count remains in HPA status and the Deployment target stays at {desired}."
        )
        repair = "Add the approved request to the template. The controller needs samples from the replacement Pods."
    else:
        expected_evidence, effective_change = "ceiling", "maximum"
        math_feedback = (
            f"200m / 250m = {utilization}%. Round 3 × {utilization} / 50 up to {raw}. "
            f"The HPA maximum of {spec['maxReplicas']} bounds the target at {desired}."
        )
        repair = "Raise the approved ceiling to five. Each API container already requests 250m."
    return [
        ("Prediction", prediction == (utilization, raw, desired), math_feedback),
        ("Evidence", evidence == expected_evidence, EVIDENCE[expected_evidence]),
        ("Change", change == effective_change, repair),
    ]


def choose(prompt, options):
    for key, label in options.items():
        print(f"  {key}  {label}")
    while True:
        value = input(prompt + " > ").strip().lower()
        if value in options:
            return value
        print("Enter one of " + ", ".join(options) + ".")


def number(prompt):
    while True:
        value = input(prompt + " (whole number or ?) > ").strip()
        if value == "?":
            return None
        if value.isascii() and value.isdigit() and len(value) <= 6:
            return int(value)
        print("Enter a nonnegative whole number, or ? for unavailable.")


def inspect(snapshot, next_command):
    options = {key: title for key, (title, _) in CARDS.items()}
    options[next_command] = "Submit a prediction" if next_command == "predict" else "Finish"
    while True:
        key = choose("Open a card or continue", options)
        if key == next_command:
            return
        title, field = CARDS[key]
        print(f"\nsnapshot exercise | {title} | sample ending {snapshot['sampleEnd']}")
        print(json.dumps(snapshot[field], indent=2))


def play(letter):
    case = load_case(letter)
    print(f"\nsnapshot exercise | {case['id']} revision {case['revision']} | workloads-03")
    print(case["ticket"])
    print(case["authorization"])
    print("Each packet covers one HPA reconciliation in the inventory namespace. All three API Pods "
          "were Ready throughout sampling and past CPU initialization. Scale-up rate and stabilization "
          "allow a change from three to five. Status cards are selected fields.")
    initial = case["initial"]
    while True:
        inspect(initial, "predict")
        prediction = (
            number("Average CPU utilization (%)"),
            number("Raw replica recommendation before bounds"),
            number("Deployment desired count after this reconciliation"),
        )
        evidence = choose("Cite the decisive evidence", EVIDENCE)
        change = choose("Choose the smallest effective change", CHANGES)
        results = grade(initial, prediction, evidence, change)
        for name, passed, feedback in results:
            print(f"snapshot exercise | {name} | {'correct' if passed else 'revisit'} | {feedback}")
        if results[-1][1]:
            break
        if choose("Continue", {"retry": "Reinspect and try again", "end": "Finish"}) == "end":
            return
    follow = case["followUp"]
    utilization, raw = calculate(follow)
    print(f"\nsnapshot exercise | synthetic follow-up | sample ending {follow['sampleEnd']}")
    if change == "request":
        print("The template rollout has completed. The three replacement API Pods were Ready "
              "before this fresh sample window began.")
    print(f"CPU utilization {utilization}% | raw recommendation {raw} | "
          f"HPA desired {follow['hpaStatus']['desiredReplicas']} | "
          f"Deployment desired {follow['deployment']['spec']['replicas']} | "
          f"observed ready {follow['deployment']['status']['readyReplicas']}")
    print("The scale target has changed. A later readiness observation would be needed to confirm five ready replicas.")
    inspect(follow, "end")


def main():
    parser = argparse.ArgumentParser(description="Why didn’t the HorizontalPodAutoscaler add a replica? (snapshot exercise)")
    parser.add_argument("--case", choices=("a", "b"), help="open a specific packet")
    args = parser.parse_args()
    try:
        letter = args.case or choose("Choose a snapshot exercise", {"a": "Inventory A", "b": "Inventory B"})
        play(letter)
    except (EOFError, KeyboardInterrupt):
        print("\nsnapshot exercise closed.")


if __name__ == "__main__":
    main()
