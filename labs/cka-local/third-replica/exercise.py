"""An offline CKA snapshot exercise. All choices live in memory."""
import json
from pathlib import Path


FIXTURES = Path(__file__).resolve().parent / "fixtures"
CARDS = {
    "scale": "Scale request, previous replica count and API readback",
    "deployment": "Deployment generation and status",
    "replicas": "ReplicaSet counts and controller owners",
    "pods": "Pod identities, controller owners, placement and readiness",
    "scheduling": "Worker feasibility and current / archived scheduler events",
    "host": "Current host-local control-plane component records",
}
STAGES = {
    "persist": "Store the scale change in the API.",
    "reconcile": "Observe the new Deployment generation and scale the existing ReplicaSet.",
    "bind": "Assign the already-created third Pod to a node.",
    "start": "Start a container in a third Pod already assigned to a node.",
}
OBSERVATIONS = {
    "manager": "The current host check on cp-1 identifies kube-controller-manager as stopped.",
    "scheduler": "The current host check on cp-1 identifies kube-scheduler as stopped.",
    "accepted": "The scale request succeeded.",
    "count": "The Deployment reports two Ready replicas.",
    "empty": "The current event list is empty.",
    "archived": "The archived FailedScheduling event reports insufficient CPU.",
}
REPAIRS = {
    "manager": "Restore the controller manager on cp-1 and let it reconcile the saved scale.",
    "scheduler": "Restore the scheduler on cp-1 and let it bind eligible Pods.",
    "scale": "Submit the same scale request again.",
    "restart": "Restart the running application Pods.",
}
PROOFS = {
    "creation": "The existing owned ReplicaSet scales to three and creates a third Pod. Three of its Pods become Ready.",
    "assignment": "The earlier unbound Pod UID gets a node assignment. Three Pods of the same owned ReplicaSet become Ready.",
    "label": "Three Ready Pods share the inventory label.",
    "event": "An archived event mentions a scheduling decision.",
}
COMPONENTS = {"kube-controller-manager": "manager", "kube-scheduler": "scheduler"}


def emit(message):
    print(f"[snapshot exercise] {message}")


def choose(question, options):
    emit(question)
    for key, text in options.items():
        print(f"  {key:12} {text}")
    while True:
        answer = input("Choice (q to quit)> ").strip().lower()
        if answer == "q":
            raise EOFError
        if answer in options:
            return answer
        print("Enter one of the listed choices.")


def owned_pods(pods, replica_set):
    return [p for p in pods if p["ownerKind"] == "ReplicaSet" and p["ownerUID"] == replica_set["uid"]]


def incident(case):
    dep = case["deployment"]["record"]
    rs, = [r for r in case["replicas"]["records"]
           if r["ownerKind"] == "Deployment" and r["ownerUID"] == dep["uid"]]
    pods = owned_pods(case["pods"]["records"], rs)
    if dep["observedGeneration"] < dep["generation"] and rs["desiredReplicas"] < dep["desiredReplicas"]:
        return "reconcile", rs, pods
    if len(pods) == dep["desiredReplicas"] and any(not p["nodeName"] for p in pods):
        return "bind", rs, pods
    raise ValueError("The incident packet does not establish either supported missing transition.")


def grade(case, seen, stage, evidence, repair):
    expected, rs, pods = incident(case)
    dep = case["deployment"]["record"]
    stopped, = [COMPONENTS[r["component"]] for r in case["host"]["records"] if r["state"] == "stopped"]
    unassigned = sum(not p["nodeName"] for p in pods)
    stage_reason = (f"Deployment generation {dep['generation']}, observed {dep['observedGeneration']}. "
                    f"ReplicaSet desired {rs['desiredReplicas']}. {len(pods)} owned Pods, {unassigned} unassigned.")
    if "host" not in seen:
        observation_reason = "Open the host card to cite a current component observation."
    elif evidence == "archived":
        event = case["scheduling"]["archivedEvent"]
        observation_reason = f"That event concerns UID {event['regardingUID']} at {event['at']}, before the scale."
    else:
        observation_reason = f"At {case['host']['at']} on cp-1: {OBSERVATIONS[stopped]}"
    return [
        ("First missing change", stage == expected, stage_reason),
        ("Decisive observation", evidence == stopped and "host" in seen, observation_reason),
        ("Smallest recovery", repair == stopped, REPAIRS[stopped]),
    ]


def confirms_recovery(case):
    stage, old_rs, old_pods = incident(case)
    prior = case["deployment"]["record"]
    after = case["followUp"]
    dep, rs = after["deployment"], after["replicaSet"]
    if (dep["uid"] != prior["uid"] or dep["generation"] != prior["generation"]
            or dep["observedGeneration"] != dep["generation"] or dep["desiredReplicas"] != 3
            or dep["readyReplicas"] != 3 or rs["ownerKind"] != "Deployment"
            or rs["ownerUID"] != dep["uid"] or rs["uid"] != old_rs["uid"] or rs["desiredReplicas"] != 3
            or dep["templateRevision"] != prior["templateRevision"] or rs["templateRevision"] != old_rs["templateRevision"]):
        return False
    pods = owned_pods(after["pods"], rs)
    ids = {p["uid"] for p in pods}
    originals = set(case["scale"]["before"]["readyPodUIDs"])
    if (len(pods) != 3 or len(ids) != 3 or not originals <= ids
            or not all(p["ready"] and p["phase"] == "Running" and p["nodeName"] for p in pods)):
        return False
    third, = [p for p in pods if p["uid"] not in originals]
    events = after["timeline"]
    times = [event["at"] for event in events]
    # All packet times are canonical UTC to the second.
    if not times or times != sorted(times) or not case["pods"]["at"] < times[0] <= times[-1] <= after["at"]:
        return False
    if stage == "reconcile":
        if len(events) != 2:
            return False
        scale, create = events
        return (scale["event"] == "ReplicaSet desired count updated" and scale.get("desired") == 3
                and scale.get("replicaSetUID") == rs["uid"] and create["event"] == "Pod created"
                and create.get("replicaSetUID") == rs["uid"] and create.get("podUID") == third["uid"]
                and create["at"] == third["createdAt"] and third["uid"] not in {p["uid"] for p in old_pods})
    pending, = [p for p in old_pods if not p["nodeName"]]
    return (third["uid"] == pending["uid"] and third["createdAt"] == pending["createdAt"]
            and len(events) == 1 and events[0]["event"] == "Pod assigned"
            and events[0].get("podUID") == pending["uid"] and events[0].get("nodeName") == third["nodeName"])


def show_pods(pods):
    for pod in pods:
        print(f"  {pod['name']}  UID={pod['uid']}  app={pod['labels']['app']}")
        print(f"    {pod['ownerKind']} ownerUID={pod['ownerUID']}  created={pod['createdAt']}")
        print(f"    nodeName={pod['nodeName'] or '(unassigned)'}  phase={pod['phase']}  Ready={pod['ready']}")


def show_follow_up(case):
    after = case["followUp"]
    emit(f"Synthetic follow-up after the selected recovery · {after['at']}")
    for event in after["timeline"]:
        print(json.dumps(event))
    dep, rs = after["deployment"], after["replicaSet"]
    print(f"Deployment UID={dep['uid']}  generation={dep['generation']}  observedGeneration={dep['observedGeneration']}")
    print(f"ReplicaSet UID={rs['uid']}  Deployment ownerUID={rs['ownerUID']}  desired={rs['desiredReplicas']}")
    show_pods(after["pods"])


def main():
    packet = choose("Why didn’t the third replica start?", {"a": "Packet A", "b": "Packet B"})
    case = json.loads((FIXTURES / f"{packet}-v1.json").read_text())
    emit(f"{case['ticket']} (packet {packet.upper()}, revision {case['revision']})")
    print(case["scope"])
    seen = set()
    while True:
        card = choose("Inspect a timestamped card or submit your diagnosis.", {**CARDS, "assess": "Submit choices"})
        if card != "assess":
            seen.add(card)
            emit(CARDS[card])
            if card == "pods":
                print(case[card]["at"])
                show_pods(case[card]["records"])
            else:
                print(json.dumps(case[card], indent=2))
            continue
        stage = choose("Which expected change is missing first?", STAGES)
        evidence = choose("Which observation confirms the stopped component?", OBSERVATIONS)
        repair = choose("Which action addresses this fault?", REPAIRS)
        results = grade(case, seen, stage, evidence, repair)
        for label, passed, why in results:
            emit(f"{label} — {'correct' if passed else 'revisit'}. {why}")
        if all(passed for _, passed, _ in results):
            break
    emit("Counterfactual: a fresh FailedScheduling event from the scheduler for the exact pending Pod UID "
         "citing insufficient CPU would show a scheduling attempt. Investigate placement capacity in that case.")
    expected = "creation" if incident(case)[0] == "reconcile" else "assignment"
    while True:
        proof = choose("Before opening the follow-up, which observation would prove this repair?", PROOFS)
        if proof == expected:
            break
        if proof == "label":
            emit("Revisit the proof. The Job-owned Pod also has the inventory label. Trace the controller owner UID.")
        elif proof == "event":
            emit("Revisit the proof. The archived event predates the scale and refers to a different UID.")
        else:
            emit("Revisit the proof. Determine whether the third owned Pod existed before the repair.")
    show_follow_up(case)
    if confirms_recovery(case):
        emit("Workload recovery verified. Three Ready Pods trace to the intended ReplicaSet and Deployment. "
             "Application success requires a request through the intended application path and the expected response.")
    else:
        emit("Workload recovery unverified. Check the transition, ownership, identities and readiness.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        emit("Session ended.")
