"""CKA troubleshooting-01. Read synthetic records and grade choices in memory."""
import json
from datetime import datetime
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CARDS = {
    "summary": "Node summary",
    "conditions": "Ready condition, reason and archived reading",
    "leases": "Two Lease observations",
    "kubelet": "Host-local kubelet service and journal",
    "runtime": "Host-local runtime service and CRI status",
}
KNOWLEDGE = {
    "reported": "The worker is reporting an unhealthy Ready condition.",
    "silent": "The control plane has lost fresh reports and cannot determine current node health.",
    "healthy": "A Lease exists, so the worker is ready.",
}
EVIDENCE = {
    "runtime": "The configured runtime unit is stopped and its CRI endpoint refuses the status check.",
    "kubelet": "The host service record explicitly shows the kubelet stopped.",
    "lease": "The Lease stopped advancing, which proves the kubelet process stopped.",
    "unknown": "Cause still unknown from the records I have inspected.",
}
ACTIONS = {
    "kubelet": "Restore the kubelet service on the affected worker.",
    "runtime": "Restore the configured container runtime on the affected worker.",
    "inspect": "Inspect the host-local service records before choosing a repair.",
}
PROOF = {
    "archive": "An earlier Ready=True condition for this worker.",
    "pair": "After the incident, the same Node UID reports Ready=True and its Lease advances across two later observations.",
    "lease": "One fresh Lease timestamp.",
}


def emit(message):
    print(f"[snapshot exercise] {message}")


def choose(prompt, options):
    emit(prompt)
    for key, description in options.items():
        print(f"  {key:10} {description}")
    while True:
        value = input("Choice (q to quit)> ").strip().lower()
        if value == "q":
            raise EOFError
        if value in options:
            return value
        print("Enter one of the listed choices.")


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def recovered(case):
    """Check the specific post-incident evidence promised by these packets."""
    summary = case["summary"]
    previous_read = instant(summary["observedAt"])
    incident = previous_read
    previous_renew = instant(case["leases"][-1]["lease"]["spec"]["renewTime"])
    if len(case["followUp"]) != 2:
        return False
    for sample in case["followUp"]:
        lease, condition = sample["lease"], sample["ready"]
        observed = instant(sample["observedAt"])
        renewed = instant(lease["spec"]["renewTime"])
        if (sample["nodeUID"] != summary["uid"] or lease["ownerNodeUID"] != summary["uid"]
                or lease["name"] != summary["name"] or lease["namespace"] != "kube-node-lease"
                or lease["spec"]["holderIdentity"] != summary["name"]):
            return False
        if not (previous_read < observed and previous_renew < renewed <= observed
                and (observed - renewed).total_seconds() <= case["graceSeconds"]):
            return False
        if (condition["type"] != "Ready" or condition["status"] != "True"
                or not incident < instant(condition["lastTransitionTime"]) <= instant(condition["lastHeartbeatTime"]) <= observed):
            return False
        previous_read, previous_renew = observed, renewed
    return True


def grade(case, seen, knowledge, evidence, action):
    condition = case["conditions"]["current"]["condition"]
    current = condition["status"]
    state = {"False": "reported", "Unknown": "silent"}[current]
    stopped = None
    for card in ("kubelet", "runtime"):
        record = case[card]
        if (card in seen and record["state"] == "inactive (stopped)"
                and record["host"] == case["summary"]["name"]
                and record["observedAt"] == case["summary"]["observedAt"]):
            if card == "kubelet" or record["endpoint"] == case["kubelet"]["configuredCRI"]:
                stopped = card
    expected_evidence = stopped or "unknown"
    expected_action = stopped or "inspect"
    renewals = [sample["lease"]["spec"]["renewTime"][11:19] for sample in case["leases"]]
    reason = f"Ready={current} ({condition['reason']}). Lease renewTime at the two reads: {' → '.join(renewals)} UTC."
    source = (f"The inspected {case[stopped]['unit']} record shows {case[stopped]['state']}."
              if stopped else "Service state needs a host observation. A heartbeat gap alone cannot identify a stopped process.")
    return [
        ("Control-plane conclusion", knowledge == state, reason),
        ("Cited observation", evidence == expected_evidence, source),
        ("Next action", action == expected_action, ACTIONS[expected_action]),
    ], stopped is not None


def main():
    packet = choose("Why is this worker NotReady? Choose a synthetic packet.", {"a": "Ticket A", "b": "Ticket B"})
    case = json.loads((FIXTURES / f"{packet}-v1.json").read_text())
    emit(case["ticket"])
    print(f"Packet {packet.upper()}, revision {case['revision']}. All clocks are UTC. "
          f"Configured node-monitor grace period: {case['graceSeconds']} seconds.")
    seen = set()
    while True:
        card = choose("Inspect evidence or assess what you know.", {**CARDS, "assess": "Make a decision"})
        if card != "assess":
            seen.add(card)
            emit(CARDS[card])
            print(json.dumps(case[card], indent=2))
            continue
        if not {"conditions", "leases"} <= seen:
            emit("Open the Ready and Lease cards to compare both API observations.")
            continue
        knowledge = choose("What does the control plane know?", KNOWLEDGE)
        evidence = choose("Which observation identifies the stopped component?", EVIDENCE)
        action = choose("What is the smallest supported next action?", ACTIONS)
        results, grounded = grade(case, seen, knowledge, evidence, action)
        for label, passed, explanation in results:
            emit(f"{label} — {'correct' if passed else 'revisit'}. {explanation}")
        if grounded and all(passed for _, passed, _ in results):
            break
        emit("The ticket stays open. Inspect or revisit the incident records.")
    while choose("What would establish node recovery?", PROOF) != "pair":
        emit("Revisit the proof. Check the observation time, node identity, current condition and continuing Lease renewals.")
    emit("Later observations after the selected repair")
    print(json.dumps(case["followUp"], indent=2))
    if recovered(case):
        emit("Node recovery verified in the supplied snapshots. The same worker reports Ready=True and continues renewing its Lease.")
        emit("Application recovery needs a separate request through the inventory Service with the expected application response.")
    else:
        emit("Recovery unverified. The later observations do not establish readiness and continuing heartbeats for this node.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        emit("Session ended.")
