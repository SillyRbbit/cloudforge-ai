"""Offline CKA workloads-05 snapshot exercise."""
import json
from copy import deepcopy
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v1"
TICKET = "The API Pod was admitted but remains Pending."
DIAGNOSES = {
    (): "Eligible",
    ("cpu",): "Insufficient CPU",
    ("affinity",): "Required affinity mismatch",
    ("cpu", "affinity"): "Both CPU and affinity",
}


def free_cpu(node):
    return node["allocatable_m"] - sum(node["assigned_m"].values())


def blockers(pod, node):
    reasons = []
    if free_cpu(node) < pod["request_m"]:
        reasons.append("cpu")
    if node["labels"].get(pod["required_key"]) not in pod["allowed_values"]:
        reasons.append("affinity")
    return tuple(reasons)



def comparisons(pod, node):
    key = pod["required_key"]
    cpu = (f"{node['allocatable_m']}m allocatable minus {sum(node['assigned_m'].values())}m "
           f"assigned leaves {free_cpu(node)}m for a {pod['request_m']}m request")
    affinity = (f"{key}={node['labels'].get(key, '(absent)')}; "
                f"required {key} In [{', '.join(pod['allowed_values'])}]")
    return cpu, affinity


def change_label(change):
    if change["kind"] == "finish":
        return f"Let {change['workload']} finish and its Pod leave {change['node']}."
    if change["kind"] == "sample":
        return f"Wait for measured CPU on {change['node']} to fall to {change['usage_m']}m with the same Pods assigned."
    if change["kind"] == "placement":
        return "Recreate the Pod with the allowed pools set to " + ", ".join(change["allowed_values"]) + "."
    raise ValueError("Unknown fixture change")


def simulate(case, change):
    after = deepcopy(case)
    if change["kind"] == "placement":
        after["pod"]["allowed_values"] = list(change["allowed_values"])
    else:
        node = next(n for n in after["nodes"] if n["name"] == change["node"])
        if change["kind"] == "finish":
            del node["assigned_m"][change["workload"]]
        elif change["kind"] == "sample":
            node["usage_m"] = change["usage_m"]
        else:
            raise ValueError("Unknown fixture change")
    return after


def snapshot(case):
    pod = case["pod"]
    print(f"\n{TICKET}\nSynthetic snapshot · {case['id']} v{case['revision']}")
    print(f"Pod {pod['name']} · phase Pending · nodeName unset · CPU request {pod['request_m']}m")
    print(f"Required node affinity (requiredDuringSchedulingIgnoredDuringExecution): "
          f"{pod['required_key']} In [{', '.join(pod['allowed_values'])}]")
    for node in case["nodes"]:
        assigned = ", ".join(f"{name} {m}m" for name, m in node["assigned_m"].items()) or "none"
        labels = ", ".join(f"{k}={v}" for k, v in node["labels"].items())
        print(f"\nNode {node['name']} · {labels}\n  Allocatable CPU: {node['allocatable_m']}m"
              f"\n  Assigned Pod CPU requests: {assigned}\n  Current CPU usage: {node['usage_m']}m")
    print("\nScheduler-event snapshot\n  " + case["event"])
    print("Operator note: " + case["note"])


def choose(prompt, options):
    print("\n" + prompt)
    for i, label in enumerate(options, 1):
        print(f"  {i}. {label}")
    while True:
        value = input("> ").strip()
        if value.lower() == "q":
            raise EOFError
        if value in map(str, range(1, len(options) + 1)):
            return int(value) - 1
        print(f"Enter 1–{len(options)}, or q to leave.")


def play():
    print("Why is this Pod still Pending? · CKA workloads-05 · snapshot exercise\nEnter q to leave.")
    files = sorted(FIXTURES.glob("*.json"))
    path = files[choose("Choose a ticket", [f.stem.title() for f in files])]
    case = json.loads(path.read_text(encoding="utf-8"))
    snapshot(case)
    answers = []
    for node in case["nodes"]:
        name = node["name"]
        diagnosis = list(DIAGNOSES)[choose(f"What rules out {name}?", DIAGNOSES.values())]
        cpu, affinity = comparisons(case["pod"], node)
        citations = {
            ("cpu",): cpu,
            ("affinity",): affinity,
            ("usage",): f"Current CPU usage is {node['usage_m']}m",
            ("cpu", "affinity"): "Both CPU-request and label comparisons",
        }
        evidence = list(citations)[choose(f"Cite the smallest set of comparisons proving the blocker(s) on {name}.", citations.values())]
        answers.append((diagnosis, evidence))
    changes = case["changes"]
    choice = changes[choose("Submit one change that would make at least one node eligible.",
                            [change_label(c) for c in changes])]
    after = simulate(case, choice)
    print("\nSnapshot exercise feedback")
    eligible = []
    for node, updated, (diagnosis, evidence) in zip(case["nodes"], after["nodes"], answers):
        reasons = blockers(case["pod"], node)
        actual = DIAGNOSES[reasons]
        cpu, affinity = comparisons(case["pod"], node)
        facts = {"cpu": cpu, "affinity": affinity}
        print(f"\n{node['name']} · Diagnosis — {'Correct' if diagnosis == reasons else 'Revisit'}. {actual}.")
        print(f"Evidence — {'Correct' if evidence == reasons else 'Revisit'}. "
              + "; ".join(facts[key] for key in reasons) + ".")
        if evidence == ("usage",):
            print("The CPU sample measures current use. Assigned requests still reserve CPU for scheduling.")
        changed = blockers(after["pod"], updated)
        if not changed:
            eligible.append(node["name"])
        print(f"Before: {actual} · {cpu}; {affinity}; measured use {node['usage_m']}m")
        print(f"After:  {DIAGNOSES[changed]} · " + "; ".join(comparisons(after["pod"], updated))
              + f"; measured use {updated['usage_m']}m")
    print("\nProposed change — " + change_label(choice))
    if eligible:
        print("Effective. Eligible nodes: " + ", ".join(eligible) + ".")
    else:
        print("Ineffective. The Pod remains Pending. Neither node passes both checks.")


if __name__ == "__main__":
    try:
        play()
    except (EOFError, KeyboardInterrupt):
        print("\nExercise closed.")
