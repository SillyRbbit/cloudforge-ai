"""Standalone CKA cluster-04 snapshot exercise. Uses only bundled observations."""
import argparse
import json
from pathlib import Path


LABEL = "snapshot exercise"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
CARDS = {
    "nodes": "Node placement and cordon",
    "replicas": "Deployment replicas",
    "pods": "Selected Pods and readiness",
    "budget": "Matching PodDisruptionBudget spec and status",
    "eviction": "Last recorded eviction response",
}
PREDICTIONS = {"allow": "Budget permits one healthy-target eviction now.",
               "block": "Budget blocks this healthy-target eviction now."}
EVIDENCE = {
    "minimum": "Two healthy Pods meet the integer minimum exactly. The controller allows zero disruptions.",
    "lag": "Three Pods report Ready, but the budget still counts two healthy and allows zero disruptions.",
    "headroom": "The matching budget counts three healthy against a minimum of two and allows one disruption.",
    "all": "The 100% budget requires every desired replica healthy. Its reconciled allowance is zero.",
    "ready": "Pod readiness alone proves it is safe to evict the target.",
    "cordon": "The cordon keeps the existing target from running.",
}
ACTIONS = {
    "watch": "Watch for recovery and a positive allowance on the matching budget.",
    "retry": "Retry eviction of this one target through the Eviction API.",
    "scale-retry": "Add a fourth replica and retry as soon as that Pod is Ready.",
    "defer": "Defer this drain and request an approved maintenance plan.",
    "delete": "Delete the healthy target Pod directly.",
}


def load_case(letter):
    return json.loads((FIXTURES / f"inventory-{letter}.v1.json").read_text(encoding="utf-8"))


def ready_count(snapshot):
    return sum(pod["Ready"] for pod in snapshot["pods"])


def show_card(case, snapshot, card):
    print(f"\n{LABEL} | {snapshot['title']} | {snapshot['at']} | {CARDS[card]}")
    if card == "nodes":
        for node in case["nodes"]:
            names = [pod["name"] for pod in snapshot["pods"] if pod["node"] == node["name"]]
            print(f"{node['name']}  spec.unschedulable={node['spec.unschedulable']}  Pods: {', '.join(names)}")
        print("Cordoning worker-1 stops ordinary new placements there. Its existing API Pod keeps running.")
    elif card == "replicas":
        print(f"Deployment/{case['deployment']}  namespace={case['namespace']}  "
              f"spec.replicas={snapshot['replicas']}  status.readyReplicas={ready_count(snapshot)}")
    elif card == "pods":
        for pod in snapshot["pods"]:
            target = "  eviction target" if pod["name"] == case["targetPod"] else ""
            print(f"{pod['name']}  namespace={case['namespace']}  app={pod['labels']['app']}  "
                  f"node={pod['node']}  Ready={pod['Ready']}{target}")
    elif card == "budget":
        budget = {"apiVersion": "policy/v1", "kind": "PodDisruptionBudget",
                  "metadata": {"name": case["pdbName"], "namespace": case["namespace"],
                               "generation": case["generation"]},
                  "spec": {"selector": {"matchLabels": case["selector"]},
                           "minAvailable": case["minAvailable"]},
                  "status": snapshot["budgetStatus"]}
        print(json.dumps(budget, indent=2))
    elif card == "eviction":
        print(json.dumps(case["eviction"], indent=2))
        print("This dated response is the only recorded request in the packet.")


def grade(case, snapshot, prediction, evidence, action):
    status = snapshot["budgetStatus"]
    allowed = status["disruptionsAllowed"]
    if allowed:
        reason, next_action = "headroom", "retry"
    elif case["minAvailable"] == "100%":
        reason, next_action = "all", "defer"
    elif ready_count(snapshot) > status["currentHealthy"]:
        reason, next_action = "lag", "watch"
    else:
        reason, next_action = "minimum", "watch"
    expected = "allow" if allowed else "block"
    observation = (f"status.disruptionsAllowed={allowed}. The matching budget counts "
                   f"{status['currentHealthy']} healthy and requires {status['desiredHealthy']}.")
    advice = ACTIONS[next_action]
    if action == "delete":
        advice += " Direct deletion bypasses the Eviction API's budget check."
    if action == "scale-retry" and case["minAvailable"] == "100%":
        advice += " At four replicas the required healthy count becomes four."
    return [("Prediction", prediction == expected, observation),
            ("Evidence", evidence == reason, EVIDENCE[reason]),
            ("Next action", action == next_action, advice)]


def choose(question, choices):
    print(question)
    for key, title in choices.items():
        print(f"  {key:<12} {title}")
    while True:
        answer = input("> ").strip().lower()
        if answer in choices:
            return answer
        print("Enter one of " + ", ".join(choices) + ".")


def inspect(case, snapshot, can_test_scale=False):
    options = dict(CARDS)
    if can_test_scale:
        options["scale"] = "Inspect the synthetic outcome of the approved one-replica scale-up."
    options["answer"] = "Answer for the displayed observation."
    while True:
        print(f"\n{LABEL} | {snapshot['title']} | {snapshot['at']}")
        command = choose("Inspect a card or make your decision.", options)
        if command == "answer":
            return
        if command == "scale":
            follow = case["snapshots"][1]
            print(f"{LABEL} | Scale-up preview")
            for key in ("replicas", "pods", "budget"):
                show_card(case, follow, key)
            print("Return to the initial decision. The preview used a separate follow-up snapshot.")
        else:
            show_card(case, snapshot, command)


def play(case):
    print(f"\n{LABEL} | {case['id']} revision {case['revision']} | CKA cluster-04")
    print(case["ticket"])
    print(case["authorization"])
    print(f"Target: {case['namespace']}/{case['targetPod']} on worker-1. "
          "The cordon prevents ordinary new scheduling there. The existing target is still Ready.")
    for index, snapshot in enumerate(case["snapshots"]):
        while True:
            inspect(case, snapshot, can_test_scale=(index == 0 and case["minAvailable"] == "100%"))
            prediction = choose("What does the budget permit for this target at this instant?", PREDICTIONS)
            evidence = choose("Which observation supports your prediction?", EVIDENCE)
            action = choose("Which next action preserves the ticket's availability policy?", ACTIONS)
            results = grade(case, snapshot, prediction, evidence, action)
            for name, correct, feedback in results:
                print(f"{LABEL} | {name} | {'correct' if correct else 'revisit'} | {feedback}")
            if all(correct for _, correct, _ in results):
                break
            if choose("Continue?", {"retry": "Reinspect this observation", "end": "Finish"}) == "end":
                return
        if index + 1 < len(case["snapshots"]):
            label = ("Test the approved scale-up and decide again at four replicas"
                     if case["minAvailable"] == "100%" else "Open the next dated observation")
            if choose("Continue?", {"next": label, "end": "Finish"}) == "end":
                return
    if snapshot["budgetStatus"]["disruptionsAllowed"]:
        print(f"{LABEL} | One healthy-target eviction can be retried at this instant. "
              "The packet ends before another eviction response or a completed drain.")
    else:
        print(f"{LABEL} | Four healthy replicas still allow zero disruptions. "
              "Defer maintenance and request an approved plan. The worker remains cordoned.")


def main():
    parser = argparse.ArgumentParser(description="Can I drain this node without breaking the disruption budget?")
    parser.add_argument("--case", choices=("a", "b"), help="open a specific inventory packet")
    args = parser.parse_args()
    try:
        letter = args.case or choose("Choose a snapshot exercise.", {"a": "Inventory A", "b": "Inventory B"})
        play(load_case(letter))
    except (EOFError, KeyboardInterrupt):
        print(f"\n{LABEL} closed.")


if __name__ == "__main__":
    main()
