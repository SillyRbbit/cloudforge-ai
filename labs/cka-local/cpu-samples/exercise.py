"""Offline CKA troubleshooting-03 CPU snapshot exercise."""
import json
import re
from decimal import Decimal
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CARDS = {"node": "Node CPU samples", "pods": "Pod placement and identity",
         "cpu": "Per-container CPU samples", "limits": "Requests and limits"}
PODS = {"api": "Inventory API Pod", "worker": "Inventory worker Pod",
        "unknown": "Insufficient evidence"}
IMPACT = {"throttling": "Usage above a CPU request proves throttling.",
          "latency": "The increase proves inventory requests became slower.",
          "measure": "Check throttling counters and application latency separately."}


def emit(message):
    print(f"[snapshot exercise] {message}")


def read(prompt):
    value = input(prompt + " (q to quit)> ").strip()
    if value.lower() == "q":
        raise EOFError
    return value


def choose(prompt, choices):
    emit(prompt)
    for key, message in choices.items():
        print(f"  {key:10} {message}")
    while True:
        key = read("Choice").lower()
        if key in choices:
            return key
        print("Enter a listed choice.")


def millicores(value):
    """Convert learner quantities and fixture readings without binary rounding."""
    match = re.fullmatch(r"([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))\s*(m|millicores?|cores?)?", value.strip())
    if match is None:
        raise ValueError("Use 400m or 0.4 cores, for example.")
    amount, unit = match.groups()
    return Decimal(amount) * (1 if unit and unit.startswith("m") else 1000)


def read_delta(prompt):
    while True:
        value = read(prompt)
        if value.lower() == "unknown":
            return None
        try:
            return millicores(value)
        except ValueError as error:
            print(error)


def cpu_label(value):
    return "unknown" if value is None else f"{value.normalize():f}m"


def aligned(case, rows, role, target):
    pod = case["placement"][role]
    matching = [row for row in rows
                if all(row[key] == pod[key] for key in ("namespace", "pod", "uid", "node", "container"))
                and row["timestamp"] == target["timestamp"] and row["window"] == target["window"]]
    if len(matching) > 1:
        raise ValueError("Ambiguous samples in the fixture")
    return matching[0] if matching else None


def findings(case, rows):
    first, last = case["nodes"]
    node_change = millicores(last["usage"]) - millicores(first["usage"])
    ends, changes, sources = {}, {}, {}
    for role in case["placement"]:
        before, after = (aligned(case, rows, role, target) for target in (first, last))
        sources[role] = tuple(row["id"] if row else "missing" for row in (before, after))
        if after:
            ends[role] = millicores(after["usage"])
            if before:
                changes[role] = ends[role] - millicores(before["usage"])
    largest = contributor = "unknown"
    if len(ends) == len(case["placement"]):
        leaders = [role for role in ends if ends[role] == max(ends.values())]
        if len(leaders) == 1:
            largest = leaders[0]
    if len(changes) == len(case["placement"]):
        accounts = [role for role, delta in changes.items() if delta == node_change
                    and all(other == 0 for key, other in changes.items() if key != role)]
        if len(accounts) == 1:
            contributor = accounts[0]
    return node_change, changes.get("worker"), largest, contributor, sources["worker"]


def show(card, case, rows):
    emit(CARDS[card])
    if card in ("node", "cpu"):
        for row in case["nodes"] if card == "node" else rows:
            print(f"{row['id']:3}  {row['timestamp']}  window {row['window']}  CPU {row['usage']}  {row['node']}", end="")
            if card == "cpu":
                print(f"  {row['namespace']}/{row['pod']} UID {row['uid']} container {row['container']}", end="")
            print()
    else:
        key = "placement" if card == "pods" else "resources"
        print(json.dumps(case[key], indent=2))


def assess(case, rows, phase):
    while True:
        card = choose(f"{phase} · inspect the cards in any order.", {**CARDS, "assess": "Submit an interpretation"})
        if card == "assess":
            break
        show(card, case, rows)
    largest = choose("Which of the two Pods used the most CPU in the second window?", PODS)
    print("Enter changes in cores or millicores, or enter unknown.")
    node = read_delta("Node CPU change")
    worker = read_delta("Worker Pod CPU change")
    cause = choose("Which Pod's change accounts for the node increase?", PODS)
    print("Cite the worker readings in window order. Use missing for a window with no matching reading.")
    evidence = tuple(read("First and second sample IDs, separated by a space").upper().split())
    impact = choose("What does this evidence establish about application impact?", IMPACT)
    expected_node, expected_worker, expected_largest, contributor, refs = findings(case, rows)
    answers = [
        ("Arithmetic", (node, worker) == (expected_node, expected_worker),
         f"Node {cpu_label(node)}, worker {cpu_label(worker)}",
         f"Node {cpu_label(expected_node)}, worker {cpu_label(expected_worker)}."),
        ("Largest consumer", largest == expected_largest, largest, expected_largest),
        ("Workload attribution", cause == contributor, cause, contributor),
        ("Cited evidence", evidence == tuple(ref.upper() for ref in refs), " ".join(evidence), " then ".join(refs)),
        ("Application impact", impact == "measure", impact,
         "A CPU request is a scheduling input. Throttling needs container CPU throttled-time or throttled-period counters over the interval. "
         "Latency needs timed application requests or a latency trace for that interval."),
    ]
    for label, passed, given, explanation in answers:
        emit(f"{phase} · {label} — {'correct' if passed else 'revisit'}. You chose {given}. Finding: {explanation}")
    if expected_worker is None:
        emit("The supplied worker samples contain no reading for the second node window. "
             "An older value or a zero would invent a measurement.")
    else:
        for role in case["placement"]:
            pair = [aligned(case, rows, role, sample) for sample in case["nodes"]]
            before, after = [millicores(row["usage"]) for row in pair]
            emit(f"{role}: {pair[0]['id']} {cpu_label(before)} → {pair[1]['id']} {cpu_label(after)} "
                 f"(change {cpu_label(after - before)}).")
    return answers


def main():
    key = choose("Choose a synthetic CPU incident.", {"a": "Packet A", "b": "Packet B"})
    case = json.loads((FIXTURES / f"{key}-v1.json").read_text())
    emit(case["ticket"])
    print(f"Packet {key.upper()} revision {case['revision']}. All timestamps are UTC window ends. "
          "Each reading is average CPU usage over its preceding window. Each listed Pod has one container. "
          "Node CPU includes other work. There is no separate measurement of that work.")
    rows = list(case["containers"])
    history = []
    phase = "Initial packet"
    while True:
        answers = assess(case, rows, phase)
        history.append((phase, answers))
        if not all(passed for _, passed, _, _ in answers):
            emit("Reopen the evidence and try this packet again.")
            continue
        if phase == "Follow-up" or "requestedObservation" not in case:
            break
        target = case["nodes"][-1]
        pod = case["placement"]["worker"]
        while choose("Which observation do you want to request?", {
            "latest": "Newest available reading for any Pod named inventory-worker.",
            "aligned": f"CPU for {pod['namespace']}/{pod['pod']} UID {pod['uid']}, container {pod['container']}, "
                       f"ending {target['timestamp']}, window {target['window']}.",
            "limit": "The worker Pod's CPU limit for the target window.",
        }) != "aligned":
            emit("Request the worker container's usage for the original Pod UID and the target window.")
        phase = "Follow-up"
        emit("Requested synthetic follow-up observation")
        show("cpu", case, [case["requestedObservation"]])
        rows.append(case["requestedObservation"])
    remainders = []
    for sample in case["nodes"]:
        pod_total = sum(millicores(aligned(case, rows, role, sample)["usage"])
                        for role in case["placement"])
        remainders.append(cpu_label(millicores(sample["usage"]) - pod_total))
    emit(f"Ticket complete. Node CPU remaining after subtracting the two Pods: {' then '.join(remainders)}.")

    for number, (phase, answers) in enumerate(history, 1):
        emit(f"Submission {number} · {phase}: " + " | ".join(
            f"{label}: {given} ({'correct' if passed else 'revisit'})" for label, passed, given, _ in answers))


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        emit("Session ended.")
