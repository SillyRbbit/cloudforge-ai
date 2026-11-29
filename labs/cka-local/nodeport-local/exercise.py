"""Standalone CKA networking-03 snapshot exercise. Reads only local fixtures."""
import json
from pathlib import Path


FIXTURES = Path(__file__).resolve().parent / "fixtures"
CARDS = {"requests": "External client request transcripts", "service": "Service and published ports",
         "nodes": "Node addresses and NodePort eligibility", "pods": "Deployment, placement and Pod readiness",
         "endpoints": "Complete EndpointSlice inventory for this Service"}
MISMATCH = {"port": "The failed request used the Service port on the node IP.",
            "target": "The failed request used the container targetPort on the node IP.",
            "local": "The request used the NodePort, but the contacted node has no ready local endpoint.",
            "remote": "A ready backend anywhere in the cluster should have served this external request.",
            "unknown": "Insufficient evidence. Inspect another card."}
REPAIRS = {"place": "Add one matching replica on worker-b. Wait until its local endpoint is ready.",
           "probe": "Correct the worker-b probe to the published NodePort. Keep the workload as it is.",
           "cluster": "Switch externalTrafficPolicy to Cluster so worker-a can serve the request.",
           "target": "Send the external probe to the node IP at targetPort."}
PROOFS = {"both": "Two external inventory responses at the published NodePort, each from a ready endpoint on the contacted node.",
          "a": "One HTTP 200 from worker-a at the NodePort.",
          "slice": "Both nodes now appear in the EndpointSlice.",
          "internal": "An in-cluster request to the Service port succeeds."}


def emit(message):
    print(f"[snapshot exercise] {message}")


def read(prompt):
    value = input(prompt + " (q to quit)> ").strip()
    if value.lower() == "q":
        raise EOFError
    return value


def choose(prompt, options):
    emit(prompt)
    for key, label in options.items():
        print(f"  {key:11} {label}")
    while True:
        answer = read("Choice").lower()
        if answer in options:
            return answer
        print("Enter a listed choice.")


def records(case, state, probes):
    return {
        "requests": [(key, r["at"], r) for key, r in zip(("RA", "RB"), probes)],
        "service": [("S", state["at"], state["service"])],
        "nodes": [("N", case["nodes"]["at"], case["nodes"])],
        "pods": [("P", state["at"], {"deployment": state["deployment"], "pods": state["pods"]})],
        "endpoints": [("E", state["at"], state["slice"])],
    }


def show(group, evidence, seen):
    emit(CARDS[group])
    for key, when, data in evidence[group]:
        print(f"  [{key}] {when}")
        for field, value in data.items():
            if isinstance(value, list) and field in ("pods", "endpoints"):
                print(f"    {field}:")
                for row in value:
                    print("      " + json.dumps(row))
            elif field != "at":
                print(f"    {field}: {json.dumps(value)}")
        seen.add(key)


def local_uids(state, node):
    """Join the Service, its slice, the endpoint targetRef and the ready Pod."""
    service, slice_ = state["service"], state["slice"]
    if (slice_["serviceUID"] != service["uid"] or slice_["serviceName"] != service["name"]
            or slice_["namespace"] != service["namespace"] or slice_["port"] != service["targetPort"]
            or slice_["protocol"] != service["protocol"]):
        return set()
    pods = {p["uid"]: p for p in state["pods"] if p["namespace"] == service["namespace"] and p["ready"]
            and not p["terminating"] and p["nodeName"] == node and service["selector"].items() <= p["labels"].items()}
    result = set()
    for ep in slice_["endpoints"]:
        ref = ep["targetRef"]
        pod = pods.get(ref["uid"])
        if (pod and ref["kind"] == "Pod" and ref["name"] == pod["name"] and ref["namespace"] == pod["namespace"]
                and ep["address"] == pod["podIP"] and ep["nodeName"] == node
                and ep["conditions"]["ready"] and not ep["conditions"]["terminating"]):
            result.add(pod["uid"])
    return result


def diagnosis(case):
    before = case["before"]
    service = before["service"]
    ip = case["nodes"]["addresses"]["worker-b"]
    failed, = [r for r in case["requests"] if r["destinationIP"] == ip and r["response"]["outcome"] == "timeout"]
    if failed["destinationPort"] == service["port"]:
        return ("port", "probe", {"RB", "S"},
                f"RB used {ip}:{service['port']}. S publishes {service['nodePort']} on the nodes.")
    if failed["destinationPort"] == service["nodePort"] and not local_uids(before, "worker-b"):
        return ("local", "place", {"RB", "S", "N", "E"},
                f"RB used the published {service['nodePort']} on {ip}. N maps that IP to worker-b, and E lists no ready endpoint there.")
    raise ValueError("Incident does not match either reviewed case.")


def grade(case, seen, mismatch, citations, repair):
    expected, effective, needed, why = diagnosis(case)
    evidence_ok = needed <= citations <= seen
    if not citations <= seen:
        evidence_feedback = "Open each record you cite."
    elif not evidence_ok:
        evidence_feedback = "Recheck " + ", ".join(sorted(needed - citations)) + ". " + why
    else:
        evidence_feedback = why
    repair_feedback = ("The ticket requires externalTrafficPolicy: Local." if repair == "cluster" else REPAIRS[effective])
    return [("First mismatch", mismatch == expected, why), ("Cited records", evidence_ok, evidence_feedback),
            ("Smallest repair", repair == effective, repair_feedback)]


def recovered(case):
    before, after = case["before"], case["after"]
    service = before["service"]
    if (service != after["service"] or service["externalTrafficPolicy"] != "Local"
            or service["type"] != "NodePort" or service["protocol"] != "TCP"
            or not max(r["at"] for r in case["requests"]) < after["at"]):
        return False
    addresses = case["nodes"]["addresses"]
    if len(case["rechecks"]) != len(addresses):
        return False
    for node, address in addresses.items():
        hits = [r for r in case["rechecks"] if r["destinationIP"] == address]
        if len(hits) != 1:
            return False
        hit = hits[0]
        if (hit["at"] <= after["at"] or hit["clientIP"] != case["clientIP"] or hit["protocol"] != "TCP"
                or hit["destinationPort"] != service["nodePort"] or hit["method"] != "GET" or hit["path"] != "/inventory"):
            return False
        response = hit["response"]
        body = response.get("body", {})
        if (response["outcome"] != "HTTP" or response["status"] != 200 or body.get("application") != "inventory"
                or body.get("nodeName") != node or body.get("podUID") not in local_uids(after, node)):
            return False
    if diagnosis(case)[1] == "probe":
        # Pod and EndpointSlice list ordering is incidental to a probe-only change.
        return (before["deployment"] == after["deployment"]
                and len(before["pods"]) == len(after["pods"]) and all(p in after["pods"] for p in before["pods"])
                and {k: v for k, v in before["slice"].items() if k != "endpoints"}
                == {k: v for k, v in after["slice"].items() if k != "endpoints"}
                and len(before["slice"]["endpoints"]) == len(after["slice"]["endpoints"])
                and all(ep in after["slice"]["endpoints"] for ep in before["slice"]["endpoints"]))
    original_a = local_uids(before, "worker-a")
    old_ids = {p["uid"] for p in before["pods"]}
    new_pods = [p for p in after["pods"] if p["uid"] not in old_ids]
    return (after["deployment"] == {**before["deployment"], "replicas": before["deployment"]["replicas"] + 1}
            and len(after["pods"]) == len(before["pods"]) + 1 and all(p in after["pods"] for p in before["pods"])
            and local_uids(after, "worker-a") == original_a and len(new_pods) == 1
            and new_pods[0]["uid"] in local_uids(after, "worker-b")
            and max(r["at"] for r in case["requests"]) < new_pods[0]["createdAt"] <= after["at"])


def main():
    packet = choose("Why does this NodePort work on only one node?", {"a": "Packet A", "b": "Packet B"})
    case = json.loads((FIXTURES / f"{packet}-v1.json").read_text())
    emit(f"{case['ticket']} (packet {packet.upper()}, revision {case['revision']})")
    print(case["scope"])
    print("Synthetic UTC records. Both node IPs are eligible for NodePort traffic. All endpoints are non-terminating.")
    initial = records(case, case["before"], case["requests"])
    seen = set()
    while True:
        card = choose("Inspect a card or assess the incident.", {**CARDS, "assess": "Submit a diagnosis"})
        if card != "assess":
            show(card, initial, seen)
            continue
        mismatch = choose("What is the first mismatch supported by the records?", MISMATCH)
        if mismatch == "unknown":
            emit("Diagnosis deferred. A timeout alone leaves the cause open.")
            show(choose("Which card would you like next?", CARDS), initial, seen)
            continue
        print("For a port mismatch cite the failed transcript and Service. For a locality mismatch also cite "
              "the address mapping and complete EndpointSlice.")
        citations = set(read("Inspected record IDs, separated by spaces").upper().split())
        repair = choose("Which change addresses this ticket?", REPAIRS)
        grades = grade(case, seen, mismatch, citations, repair)
        for label, passed, feedback in grades:
            emit(f"{label} — {'correct' if passed else 'revisit'}. {feedback}")
        if all(passed for _, passed, _ in grades):
            break
    while choose("Before opening the follow-up, what would establish recovery?", PROOFS) != "both":
        emit("Revisit the proof. The ticket requires an external application response through each node's own address.")
    emit("Synthetic follow-up after the selected repair")
    later = records(case, case["after"], case["rechecks"])
    for card in ("service", "pods", "endpoints", "requests"):
        show(card, later, set())
    if recovered(case):
        for node, address in case["nodes"]["addresses"].items():
            hit, = [r for r in case["rechecks"] if r["destinationIP"] == address]
            uid = hit["response"]["body"]["podUID"]
            identity = "original" if uid in local_uids(case["before"], node) else "new"
            emit(f"{node} {address}:{hit['destinationPort']} → inventory HTTP 200 from {identity} ready local Pod UID {uid}.")
        emit("Recovery verified in both external request snapshots.")
    else:
        emit("Recovery unverified. Recheck policy, destinations, responses and ready backend identities.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        emit("Session ended.")
