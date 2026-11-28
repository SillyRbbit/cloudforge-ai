"""Offline CKA storage-01 exercise. All observations come from versioned packets."""

import json
from pathlib import Path


PACKETS = Path(__file__).resolve().parent / "fixtures" / "v1"
LABEL = "snapshot exercise"
TICKET = "The inventory-data claim is Pending."
CARDS = {
    "pods": "Namespace Pod inventory and claim references",
    "claim": "Original PVC",
    "storageClass": "StorageClass",
    "template": "Original workload manifest and placement requirement",
    "nodes": "Node names, readiness and labels",
    "events": "PVC events",
}
CAUSES = {
    "consumer": "Delayed binding is waiting for the first consuming Pod.",
    "pin": "The consuming Pod bypassed scheduler placement.",
    "driver": "The storage provisioner has failed.",
}
EVIDENCE = {
    "missing": "The class delays binding and the complete Pod list has no consumer of this claim.",
    "manifest": "The existing consumer mounts the claim and its original manifest explicitly assigns a node.",
    "node": "A live Pod has a node name in the namespace inventory.",
    "phase": "The claim has phase Pending.",
}


ACTIONS = {
    "launch": "Start inventory from the supplied workload manifest as written.",
    "selector": "Recreate the consumer with nodeName removed and a hostname nodeSelector matching the required host.",
    "wait": "Leave the workload as it is and wait longer.",
    "restart": "Restart the storage provisioner.",
    "unpin": "Drop all node placement constraints and recreate the consumer.",
}


def choose(title, options):
    print("\n" + title)
    numbered = {str(n): key for n, key in enumerate(options, start=1)}
    for n, key in numbered.items():
        print(f"  {n}. {options[key]}")
    while True:
        value = input("Choice (q to quit): ").strip().lower()
        if value == "q":
            raise EOFError
        if value in numbered:
            return numbered[value]
        print(f"Enter a number from 1 to {len(options)}, or q.")


def show_card(case, key):
    ns = case["claim"]["metadata"]["namespace"]
    print(f"\n[{LABEL} · synthetic] {CARDS[key]}")
    if key == "pods":
        print(f"All Pods in {ns} at ticket time (one row per Pod):")
        for pod in case[key]:
            refs = ", ".join(pod["claims"]) or "(none)"
            print(f"  {pod['name']}   {pod['phase']}   spec.nodeName={pod['nodeName']}   PVCs={refs}")
    elif key == "template":
        print(case[key]["provenance"])
        print(case[key]["placement"])
        print(json.dumps(case[key]["manifest"], indent=2))
    else:
        print(json.dumps(case[key], indent=2))


def assess(case, cause, evidence, action):
    claim = case["claim"]["metadata"]
    spec = case["template"]["manifest"]["spec"]
    ns = claim["namespace"]
    if "nodeName" in spec:
        node = spec["nodeName"]
        host = next(item["labels"]["kubernetes.io/hostname"] for item in case["nodes"] if item["name"] == node)
        correct = ("pin", "manifest", "selector")
        why = f"The original inventory manifest sets spec.nodeName={node}, bypassing the scheduler needed for delayed binding."
        observation = f"The Pod inventory links inventory to {ns}/{claim['name']}. The pre-admission manifest establishes who set nodeName."
        remedy = f"Recreate inventory with spec.nodeName omitted and spec.nodeSelector set to kubernetes.io/hostname={host}."
    else:
        correct = ("consumer", "missing", "launch")
        why = "WaitForFirstConsumer defers provisioning until the scheduler can select a node for a consumer."
        observation = f"No Pod in the complete {ns} inventory references {claim['name']}. The approved workload manifest includes the mount and is awaiting launch."
        remedy = "Launch the approved inventory manifest. Its volume and mount already reference the claim, and either ready node is allowed."

    if cause == "driver":
        why = "The Pending phase and normal wait event supply no evidence of a driver failure. " + why
    if evidence == "node":
        observation = "A live nodeName can also be assigned by the scheduler. " + observation
    elif evidence == "phase":
        observation = "Pending alone does not identify the cause. " + observation
    if action == "wait":
        remedy = "Waiting alone changes neither the consumers nor their placement. " + remedy
    elif action == "unpin" and correct[2] == "selector":
        remedy = "Dropping all constraints loses the required host placement. " + remedy
    return [
        ("Diagnosis", cause == correct[0], why),
        ("Decisive evidence", evidence == correct[1], observation),
        ("Smallest effective action", action == correct[2], remedy),
    ]


def check_binding(original, after, pv, chosen_uid):
    identity = original["metadata"]
    ref = pv["spec"]["claimRef"]
    volume = after["spec"]["volumeName"]
    same_claim = all(after["metadata"][key] == identity[key] for key in ("namespace", "name", "uid"))
    matches = (same_claim and after["status"]["phase"] == pv["status"]["phase"] == "Bound"
               and volume == pv["metadata"]["name"] and chosen_uid == identity["uid"]
               and all(ref.get(key) == identity[key] for key in ("namespace", "name", "uid")))
    reason = (f"The original PVC UID is {identity['uid']}. The follow-up PVC names {volume}. "
              f"You selected {pv['metadata']['name']} with claimRef.uid {ref['uid']} and cited {chosen_uid}.")
    if matches:
        reason += " Both references identify this binding."
    else:
        reason += " Trace both references back to the original PVC. A claim name can be reused."
    return matches, reason


def binding_round(case):
    follow = case["followup"]
    print(f"\n[{LABEL} · synthetic follow-up] {follow['transition']}")
    pod = follow["pod"]
    after = follow["claim"]
    print(f"Pod {pod['name']}   UID={pod['uid']}   spec.nodeName={pod['nodeName']}")
    print(f"PVC {after['metadata']['namespace']}/{after['metadata']['name']}   {after['status']['phase']}")
    print(f"  metadata.uid={after['metadata']['uid']}   spec.volumeName={after['spec']['volumeName']}")
    for pv in follow["volumes"]:
        ref = pv["spec"]["claimRef"]
        print(f"PV {pv['metadata']['name']}   {pv['status']['phase']}")
        print(f"  spec.claimRef: {ref['namespace']}/{ref['name']}   uid={ref['uid']}")
    original = case["claim"]["metadata"]
    print(f"Original PVC: {original['namespace']}/{original['name']}   UID={original['uid']}")
    volumes = {pv["metadata"]["name"]: pv for pv in follow["volumes"]}
    name = choose("Which PV is bound to the original claim?", {key: key for key in volumes})
    uids = sorted(pv["spec"]["claimRef"]["uid"] for pv in volumes.values())
    uid = choose("Which claimRef UID must that PV carry?", {key: key for key in uids})
    ok, reason = check_binding(case["claim"], follow["claim"], volumes[name], uid)
    report("Binding identity", ok, reason)


def report(title, ok, explanation):
    print(f"\n[{LABEL}] {title} — {'supported' if ok else 'revisit'}\n{explanation}")


def main():
    print(f"Why is this volume claim still Pending? · CKA storage-01 · {LABEL}")
    key = choose("Choose a case", {"cove": "Cove", "mesa": "Mesa"})
    case = json.loads((PACKETS / f"{key}.json").read_text(encoding="utf-8"))
    print(f"\n[{LABEL} · {case['id'].title()} v{case['revision']}] {TICKET}")
    while True:
        card = choose("Inspect a synthetic snapshot or submit your choices.", {**CARDS, "submit": "Submit choices"})
        if card == "submit":
            break
        show_card(case, card)
    cause = choose("Why is the PVC waiting?", CAUSES)
    evidence = choose("Which observation establishes your diagnosis?", EVIDENCE)
    action = choose("What is the smallest effective action?", ACTIONS)
    results = assess(case, cause, evidence, action)
    for title, ok, explanation in results:
        report(title, ok, explanation)
    print(f"\n[{LABEL}] {sum(ok for _, ok, _ in results)}/3 choices supported.")
    if results[-1][1]:
        binding_round(case)
    else:
        print(f"[{LABEL}] The claim remains Pending in this scenario. Relaunch to try another action.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print(f"\nClosed {LABEL}.")
