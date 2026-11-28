"""Offline CKA cluster-08 snapshot exercise."""
import argparse
import json
from pathlib import Path

LABEL = "snapshot exercise"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
PREFIX = "reports.training.example/"
CARDS = {"update": "Submitted update and API response", "report": "Stored Report spec and status",
         "crd": "CRD schema and API discovery", "controller": "Controller Deployment",
         "jobs": "Jobs in the Report namespace"}
YES_NO = {"yes": "Yes", "no": "No"}
EVIDENCE = {
    "enum": "The response rejected spec.mode, and the readback still has the summary spec and its original generation.",
    "lag": "The detail spec is stored, but Ready refers to the previous generation and the controller has zero replicas.",
    "discovery": "Discovery lists Report, so the requested work must be complete.",
    "http": "An HTTP success for the update demonstrates that the operator created a Job.",
}
REPAIRS = {"correct": "Correct the submitted mode and resubmit the update.",
           "restore": "Restore the controller Deployment to its approved replica count.",
           "repeat": "Send the original update again without changing anything."}


def load_case(letter):
    return json.loads((FIXTURES / f"inventory-{letter}.v1.json").read_text(encoding="utf-8"))


def ready(report):
    return any(c["type"] == "Ready" and c["status"] == "True"
               and c["observedGeneration"] == report["metadata"]["generation"]
               for c in report["status"]["conditions"])


def matching_job(report, job):
    target, candidate = report["metadata"], job["metadata"]
    annotations = candidate["annotations"]
    return (job["kind"] == "Job" and candidate["namespace"] == target["namespace"]
            and annotations[PREFIX + "mode"] == report["spec"]["mode"]
            and annotations[PREFIX + "generation"] == str(target["generation"])
            and any(ref["kind"] == "Report" and ref["uid"] == target["uid"]
                    for ref in candidate["ownerReferences"]))


def reconciled(snapshot, requested_mode):
    report = snapshot["report"]
    return (report["spec"]["mode"] == requested_mode and ready(report)
            and any(matching_job(report, j) for j in snapshot["jobs"]))


def pretty(value):
    print(json.dumps(value, indent=2))


def inspect(packet, card):
    before, now = packet["baseline"], packet["incident"]
    print(f"\n{LABEL} | {CARDS[card]}")
    if card == "update":
        pretty(packet["update"])
    elif card == "crd":
        pretty(packet["crd"])
        pretty(packet["discovery"])
    elif card == "controller":
        print("Approved spec.replicas =", packet["approvedControllerReplicas"])
        for snap in (before, now):
            print(snap["time"])
            pretty(snap["deployment"])
    elif card == "report":
        for snap in (before, now):
            print(snap["time"])
            pretty(snap["report"])
    else:
        print(now["time"], "| complete Job list for this namespace")
        for job in now["jobs"]:
            pretty(job["metadata"])


def choose(prompt, options):
    print(prompt)
    for key, text in options.items():
        print(f"  {key:<11} {text}")
    while True:
        reply = input("> ").strip().lower()
        if reply in options:
            return reply
        print("Choose one of " + ", ".join(options) + ".")


def grade(packet, stored, acted, evidence, repair, condition, job):
    incident = packet["incident"]
    report = incident["report"]
    update = packet["update"]
    saved = (200 <= update["response"]["http"] < 300
             and report["spec"]["mode"] == update["request"]["body"]["spec"]["mode"])
    complete = reconciled(incident, "detail")
    reason, action = ("lag", "restore") if saved else ("enum", "correct")
    generation = report["metadata"]["generation"]
    observed = report["status"]["conditions"][0]["observedGeneration"]
    return [
        ("Stored update", (stored == "yes") == saved,
         f"HTTP {update['response']['http']}. Stored spec.mode={report['spec']['mode']}, generation={generation}."),
        ("Requested detail reconciled", (acted == "yes") == complete,
         f"Ready reports generation {observed}. The only detail Job in the incident belongs to dispatch. "
         f"The inventory Job is for summary."),
        ("Decisive fields", evidence == reason, EVIDENCE[reason]),
        ("Smallest repair", repair == action, REPAIRS[action]),
        ("Predicted condition", condition == "current", "Ready must be True for the generation of the stored detail spec."),
        ("Predicted Job", job == "owned", "Match generation, detail mode and the inventory Report UID in ownerReferences."),
    ]


def predict(packet):
    baseline = packet["baseline"]["report"]["metadata"]
    gen = baseline["generation"] + 1
    foreign_uid = next(ref["uid"] for candidate in packet["incident"]["jobs"]
                       for ref in candidate["metadata"]["ownerReferences"] if ref["uid"] != baseline["uid"])
    condition = choose("Predict the Ready condition that would prove recovery alongside the Job.", {
        "previous": f"Ready=True, observedGeneration={gen - 1}",
        "current": f"Ready=True, observedGeneration={gen}",
        "pending": f"Ready=False, observedGeneration={gen}",
    })
    job = choose("Predict the Job metadata that would complete the evidence.", {
        "other": f"generation={gen}, mode=detail, owner UID={foreign_uid}",
        "summary": f"generation={gen - 1}, mode=summary, owner UID={baseline['uid']}",
        "owned": f"generation={gen}, mode=detail, owner UID={baseline['uid']}",
    })
    return condition, job


def play(packet):
    print(f"\n{LABEL} | {packet['id']} revision {packet['revision']} | CKA cluster-08")
    print(packet["ticket"])
    print("This fictional Report operator records Ready=True with observedGeneration equal to the "
          "stored Report generation, and creates a Job in the same namespace with that generation, "
          "mode, and Report owner UID. The two Job annotations belong to this operator's contract.")
    print("At 09:00 UTC the inventory Report had reconciled in summary mode. Inspect the later update.")
    while True:
        card = choose("Inspect evidence or make a decision.", {**CARDS, "answer": "Make a decision"})
        if card != "answer":
            inspect(packet, card)
            continue
        stored = choose("Did the API store the submitted update?", YES_NO)
        acted = choose("Did the operator reconcile the requested detail work by the incident readback?", YES_NO)
        evidence = choose("Which observation establishes your diagnosis?", EVIDENCE)
        repair = choose("Choose the smallest effective repair.", REPAIRS)
        condition, job = predict(packet)
        results = grade(packet, stored, acted, evidence, repair, condition, job)
        for name, correct, feedback in results:
            print(f"{LABEL} | {name} | {'correct' if correct else 'revisit'} | {feedback}")
        if all(correct for _, correct, _ in results):
            follow = packet["followup"]
            print(f"\n{LABEL} | synthetic follow-up | {follow['time']}")
            print(packet["recoveryAction"])
            pretty(follow["deployment"])
            pretty(follow["report"])
            for candidate in follow["jobs"]:
                print(f"{LABEL} | Job {candidate['metadata']['name']}")
                pretty(candidate["metadata"])
                if matching_job(follow["report"], candidate):
                    print(f"{LABEL} | matches the recovered Report generation, mode and owner UID")
            return
        if choose("Continue?", {"retry": "Reopen the original incident", "end": "Finish"}) == "end":
            return


def main():
    parser = argparse.ArgumentParser(description="Did the API accept my change, and did the operator act on it?")
    parser.add_argument("--case", choices=("a", "b"))
    args = parser.parse_args()
    try:
        letter = args.case or choose("Choose a snapshot exercise.", {"a": "Inventory A", "b": "Inventory B"})
        play(load_case(letter))
    except (EOFError, KeyboardInterrupt):
        print(f"\n{LABEL} closed.")


if __name__ == "__main__":
    main()
