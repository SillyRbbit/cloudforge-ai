"""Offline CKA storage-02 exercise. All observations are immutable snapshots."""
import json
from pathlib import Path


FIXTURES = Path(__file__).resolve().parent / "fixtures"
LABEL = "snapshot exercise"
LIFECYCLES = {
    "Delete": "The provisioner should remove the bound volume and its backing asset.",
    "Retain": "Expect the released volume and its backing asset to await owner handoff.",
    "class": "The StorageClass always decides, even after the bound PV is patched.",
}
DISPOSITIONS = {
    "pending": "Cleanup pending. Keep the ticket open.",
    "retained": "Retained for owner handoff. Record that disposition without deleting storage.",
    "deleted": "Deletion verified. Close with the original backing asset recorded as deleted.",
    "backup": "Data readability and a usable backup are verified.",
}
PROOFS = {
    "retained": "The original PV is Released and its exact driver/handle is present in storage inventory.",
    "deleted": "A completed deletion for the original asset, the original PV absent, and an authoritative NotFound for that driver/handle.",
    "pvc": "The namespace no longer contains a PVC with this name.",
    "archive": "The historical same-named claim's handle returns NotFound.",
}


def load_case(case):
    return json.loads((FIXTURES / f"{case}-v1.json").read_text())


def asset_trace(binding):
    pvc, pv = binding["pvc"], binding["pv"]
    claim = pvc["metadata"]
    ref = pv["spec"]["claimRef"]
    if (pvc["spec"]["volumeName"] != pv["metadata"]["name"]
            or any(ref[field] != claim[field] for field in ("uid", "namespace", "name"))):
        raise ValueError("The recorded PVC and PV do not form the claimed binding.")
    csi = pv["spec"]["csi"]
    return f"{claim['uid']} → {pv['metadata']['name']} → {csi['driver']} / {csi['volumeHandle']}"


def disposition(case, packet):
    """Require evidence for the bound asset. An incomplete record stays open."""
    pv = case["binding"]["pv"]
    asset = pv["spec"]["csi"]
    obs = packet["kubernetes"]
    seen = obs["pvLookup"]
    inventory = packet["inventory"]
    if seen["name"] != pv["metadata"]["name"] or not inventory["authoritative"]:
        return "pending"
    matches = [row["result"] for row in inventory["lookups"]
               if all(row[key] == asset[key] for key in ("driver", "volumeHandle"))]
    if pv["spec"]["persistentVolumeReclaimPolicy"] == "Retain":
        if (seen["result"] == "Found" and seen.get("uid") == pv["metadata"]["uid"]
                and seen.get("phase") == "Released" and not seen.get("deletionTimestamp")
                and matches == ["Present"]):
            return "retained"
    elif pv["spec"]["persistentVolumeReclaimPolicy"] == "Delete":
        receipt = obs.get("provisionerReceipt", {})
        expected = {**asset, "pvUID": pv["metadata"]["uid"], "operation": "DeleteVolume", "result": "Completed"}
        if (seen["result"] == "NotFound" and matches == ["NotFound"]
                and all(receipt.get(key) == value for key, value in expected.items())):
            return "deleted"
    return "pending"


def announce(message):
    print(f"[{LABEL}] {message}")


def read(prompt):
    value = input(prompt).strip().lower()
    if value == "q":
        raise EOFError
    return value


def choose(title, options):
    announce(title)
    keys = list(options)
    for number, key in enumerate(keys, 1):
        print(f"  {number}. {options[key]}")
    while True:
        answer = read("Choice (number, q to quit)> ")
        if answer in map(str, range(1, len(keys) + 1)):
            return keys[int(answer) - 1]
        print("Choose one of the listed numbers.")


def inspect(cards, proceed):
    while True:
        choice = choose("Inspect any card, in any order.", {**{key: key for key in cards}, "next": proceed})
        if choice == "next":
            return
        announce(choice)
        print(json.dumps(cards[choice], indent=2))


def feedback(title, answer, expected, explanation):
    passed = answer == expected
    announce(f"{title} — {'correct' if passed else 'revisit'}. {explanation}")
    return passed


def run():
    case = load_case(choose("Choose a synthetic ticket packet.", {"a": "Packet A", "b": "Packet B"}))
    announce(f"{case['ticket']} (packet {case['case'].upper()}, revision {case['revision']})")
    print(case["scope"])
    original = asset_trace(case["binding"])
    archived = asset_trace(case["archive"])
    traces = {trace: trace for trace in sorted((archived, original))}
    policy = case["binding"]["pv"]["spec"]["persistentVolumeReclaimPolicy"]
    initial = disposition(case, case["first"])
    cards = {
        "Last binding before deletion": case["binding"],
        "Historical same-named claim and PV": case["archive"],
        "StorageClass": case["storageClass"],
        "Ticket timeline": case["history"],
        "First Kubernetes observations": case["first"]["kubernetes"],
        "First storage inventory": case["first"]["inventory"],
    }
    while True:
        inspect(cards, "Assess the original asset")
        trace = choose("Which UID → bound PV → CSI asset belongs to this ticket?", traces)
        lifecycle = choose("Predict the lifecycle from the binding.", LIFECYCLES)
        decision = choose("Which disposition can you record at the first observation?", DISPOSITIONS)
        good_trace = feedback("Selected asset", trace, original,
                              f"The original PVC UID matches the PV claimRef UID. Its volumeName leads to {original}.")
        good_policy = feedback("Predicted lifecycle", lifecycle, policy,
                               f"The bound PV has spec.persistentVolumeReclaimPolicy={policy}. The class supplies the provisioning default.")
        good_decision = feedback("First disposition", decision, initial, {
            "retained": "The original PV is Released and the exact handle is present. The ticket authorizes owner handoff.",
            "pending": "The PV has a deletionTimestamp and the exact backing handle is still present. Cleanup is pending.",
        }[initial])
        if good_trace and good_policy and good_decision:
            break
    expected_proof = "retained" if policy == "Retain" else "deleted"
    while True:
        proof = choose("Before opening a later snapshot, which observation would establish the outcome?", PROOFS)
        if feedback("Evidence prediction", proof, expected_proof,
                    "Trace the original binding through the Kubernetes and storage records at the same observation."):
            break
    choose("A later packet is available.", {"later": "Request the later snapshot"})
    later = case["later"]
    announce("Later synthetic Kubernetes observation and storage inventory")
    print(json.dumps(later, indent=2))
    expected = disposition(case, later)
    while True:
        decision = choose("What disposition does the later evidence support?", DISPOSITIONS)
        if feedback("Later disposition", decision, expected, DISPOSITIONS[expected]):
            break
    if expected == "retained":
        announce("Close as retained for owner handoff. Asset existence alone establishes neither data readability nor a usable backup.")
    elif expected == "deleted":
        announce("Close as deletion verified for the original driver and handle. The recorded provisioner completion, absent PV and exact inventory lookup agree.")


if __name__ == "__main__":
    try:
        run()
    except (EOFError, KeyboardInterrupt):
        announce("Session ended.")
