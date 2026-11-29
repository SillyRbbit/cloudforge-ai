"""Read-only CKA cluster-07 incident packets. All decisions are local to this session."""
import ipaddress
import json
from pathlib import Path


FIXTURES = Path(__file__).resolve().parent / "fixtures"
CARDS = {
    "pod": "Pod identity, assigned node and container state",
    "events": "Current and archived Kubernetes events",
    "kubelet": "Kubelet operation records",
    "runtime": "Runtime records on the assigned node",
    "network": "Network plugin evidence on the assigned node",
    "storage": "Volume references and binding evidence",
    "registration": "Node-local CSI driver registration",
}
OPERATIONS = {
    "schedule": "Select a node for this Pod.",
    "dial": "Connect to the configured runtime service for sandbox creation.",
    "allocate": "Allocate a Pod address during network ADD.",
    "mount": "Resolve the required node driver to mount the Pod volume.",
    "unknown": "Insufficient evidence. Choose another card.",
}
INTERFACES = {"scheduler": "Scheduling", "cri": "Container Runtime Interface",
              "cni": "Container Network Interface", "csi": "Container Storage Interface"}
PROOFS = {
    "sandbox": "A successful RunPodSandbox at the original runtime endpoint on the assigned node.",
    "address": "Successful ADD with an address from the configured pool for the retry sandbox.",
    "mounted": "Successful Pod volume mount for the required driver and handle on the assigned node.",
    "bound": "The claim is Bound to a PV.",
    "other": "The driver is registered on worker-2.",
    "running": "A same-named Pod has a running container.",
}


def emit(message):
    print(f"[snapshot exercise] {message}")


def read(prompt):
    value = input(prompt + " (q to quit)> ").strip()
    if value.lower() == "q":
        raise EOFError
    return value


def choose(title, options):
    emit(title)
    for key, label in options.items():
        print(f"  {key:13} {label}")
    while True:
        answer = read("Choice").lower()
        if answer in options:
            return answer
        print("Enter a listed choice.")


def show(record):
    fields = {key: value for key, value in record.items() if key not in ("id", "at", "source")}
    print(f"  {record.get('id', '')}  {record['at']}  {record.get('source', '')}")
    for key, value in fields.items():
        print(f"    {key}: {json.dumps(value, ensure_ascii=False)}")


def inspect(case, card, seen):
    emit(CARDS[card])
    for record in case["cards"][card]:
        show(record)
        seen.add(record["id"])


def grade(case, operation, interface, citations, seen):
    key = case["assessment"]
    cited = set(citations)
    sufficient = any(cited == set(group) for group in key["citations"])
    if not cited <= seen:
        why = "Open the records you cite and check their identities."
    elif "E0" in cited:
        why = "E0 predates this Pod and has a different UID despite the same name."
    elif case["case"] == "c" and "D2" in cited:
        why = "D2 describes worker-2. The affected Pod was assigned to worker-1."
    elif sufficient:
        why = key["explanation"]
    else:
        why = "Compare the records at both ends of the operation. " + key["explanation"]
    return [
        ("Failed operation", operation == key["operation"], OPERATIONS[key["operation"]]),
        ("Responsible interface", interface == key["interface"], INTERFACES[key["interface"]]),
        ("Cited records", sufficient and cited <= seen, why),
    ]


def confirmed(case):
    """Compare the supplied retry observations to the identities in the incident."""
    cards = case["cards"]
    pod = cards["pod"][0]
    scope = case["scope"]
    if len(case["followUp"]) != 2:
        return False
    evidence, start = case["followUp"]
    if any(row.get("podUID") != pod["uid"] or row.get("node") != pod["nodeName"]
           or row.get("result") != "success" for row in (evidence, start)):
        return False
    if (not evidence.get("attempt") or evidence["attempt"] == scope["attempt"]
            or evidence["attempt"] != start.get("attempt") or not pod["at"] < evidence["at"] < start["at"]
            or start["operation"] != "StartContainer" or start.get("container") != pod["container"]):
        return False
    kind = case["assessment"]["interface"]
    if kind == "cri":
        return (evidence["operation"] == "RunPodSandbox"
                and evidence.get("endpoint") == cards["kubelet"][0]["configuredEndpoint"]
                and bool(evidence.get("sandboxID")) and evidence["sandboxID"] == start.get("sandboxID"))
    if kind == "cni":
        pool = ipaddress.ip_network(cards["network"][0]["configuredPool"])
        try:
            address = ipaddress.ip_address(evidence.get("podIP"))
        except ValueError:
            return False
        return (evidence["operation"] == "CNI ADD" and evidence.get("pool") == str(pool)
                and address in pool and address not in (pool.network_address, pool.broadcast_address)
                and bool(evidence.get("sandboxID")) and evidence["sandboxID"] == start.get("sandboxID"))
    claim, pv = cards["storage"]
    return (kind == "csi" and evidence["operation"] == "NodePublishVolume"
            and pod["persistentVolumeClaim"] == claim["claim"] and pod["namespace"] == claim["namespace"]
            and claim["volumeName"] == pv["volume"] and claim["uid"] == pv["claimRefUID"]
            and evidence.get("driver") == pv["driver"] and evidence.get("volumeHandle") == pv["volumeHandle"]
            and evidence.get("target") == "Pod volume mount")


def main():
    packet = choose("The Pod was scheduled. What blocked startup?", {k: "Packet " + k.upper() for k in "abc"})
    case = json.loads((FIXTURES / f"{packet}-v1.json").read_text())
    emit(f"{case['ticket']} (packet {packet.upper()}, revision {case['revision']})")
    print("UTC synthetic excerpts. Attempt IDs correlate records within this packet. Inspect the incident in any order.")
    seen = set()
    while True:
        card = choose("Inspect evidence or submit a diagnosis.", {**CARDS, "assess": "Assess what the evidence supports"})
        if card != "assess":
            inspect(case, card, seen)
            continue
        operation = choose("Which operation first failed in this recorded attempt?", OPERATIONS)
        if operation == "unknown":
            emit("Diagnosis deferred. Inspect another source before assigning a cause.")
            inspect(case, choose("Which evidence would you like next?", CARDS), seen)
            continue
        interface = choose("Which interface owns the failing operation?", INTERFACES)
        print("Cite the smallest complete set of inspected record IDs, separated by spaces.")
        print("For a dial failure, pair the kubelet and service records. For allocation, trace the outer error, "
              "runtime acceptance and allocator. For a mount, trace the event, PV and assigned node's registration.")
        citations = read("Record IDs").upper().split()
        results = grade(case, operation, interface, citations, seen)
        for label, passed, why in results:
            emit(f"{label} — {'correct' if passed else 'revisit'}. {why}")
        if all(passed for _, passed, _ in results):
            break
    expected = case["assessment"]["proof"]
    while True:
        proof = choose("What would prove this specific operation recovered for the same Pod UID?", PROOFS)
        if proof == expected:
            break
        why = {
            "bound": "Binding associates the claim with its volume. Look for the node-local operation.",
            "other": "The registration was observed on worker-2. This Pod is on worker-1.",
            "running": "A reused name can identify a different Pod. Correlate the operation and start by UID.",
        }.get(proof, "Find the successful retry of the operation that failed in this packet.")
        emit("Revisit the proof. " + why)
    emit("Synthetic follow-up · retry observations")
    for record in case["followUp"]:
        show(record)
    if confirmed(case):
        emit("Startup verified in the snapshot. The operation succeeded for the same Pod UID before api started. "
             "Check a later Ready condition to establish readiness. Send an application request and compare the response to establish service behavior.")
    else:
        emit("Startup unverified. The retry evidence does not establish both operation success and container start.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        emit("Session ended.")
