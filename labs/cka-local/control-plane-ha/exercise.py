"""Offline CKA cluster-05 exercise. All observations come from local JSON files."""
import argparse
import json
from pathlib import Path

LABEL = "snapshot exercise"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
CARDS = {"client": "Operator endpoint", "lb": "Load-balancer backend checks",
         "nodes": "Stacked node and voter placement", "peers": "etcd peer connectivity",
         "api": "API request outcomes"}
LAYERS = {"client": "Operator-to-API endpoint path", "storage": "etcd commit quorum",
          "listener": "Shared endpoint TCP listener"}
OBSERVATIONS = {
    "paths": "The direct request timed out before HTTP while a write via the shared endpoint succeeded.",
    "commit": "The shared endpoint returned an HTTP storage error. The trace and peer map show a proposal without a majority.",
    "tcp": "The load balancer found an API port accepting connections.",
}
REPAIRS = {"endpoint": "Select the approved shared endpoint in the operator client.",
           "peer": "Restore the path to one offline existing voter so it can participate again.",
           "retry": "Retry the write immediately with the current endpoint and peer connectivity."}
PROOFS = {"tcp": "Connect to TCP port 6443.", "backend": "Observe a passing load-balancer backend check.",
          "read": "Read an existing ConfigMap value.",
          "write": "Write a fresh value through the operator path and read that exact value back."}


def load_case(letter):
    return json.loads((FIXTURES / f"shift-{letter}.v1.json").read_text(encoding="utf-8"))


def show_card(packet, snap, key):
    print(f"\n{LABEL} | {CARDS[key]} | window beginning {snap['at']}")
    if key == "client":
        print("Configured server:", snap["clientEndpoint"])
        print("Approved shared endpoint:", packet["sharedEndpoint"])
    elif key == "lb":
        print("Shared endpoint:", packet["sharedEndpoint"])
        for node, result in snap["tcp6443"].items():
            print(f"  {node}:6443  TCP {result}")
    elif key == "nodes":
        for node in packet["nodes"]:
            state = "online" if node["node"] in snap["onlineNodes"] else "offline"
            print(f"  {node['node']}  {node['failureDomain']}  stacked voter {node['voter']}  {state}")
    elif key == "peers":
        print("Configured voting members:", ", ".join(n["voter"] for n in packet["nodes"]))
        print("Participating members online:", ", ".join(
            n["voter"] for n in packet["nodes"] if n["node"] in snap["onlineNodes"]))
        pairs = [f"{left} <-> {right}" for left, right in snap["reachablePeerPairs"]]
        print("Reachable voter pairs (complete bidirectional peer snapshot):", ", ".join(pairs) or "none")
    else:
        for r in snap["requests"]:
            print(f"  {r['at']}  {r['client']}  {r['method']} {r['endpoint']}{r['path']}")
            print(f"    backend={r['backend'] or 'unreached'}  HTTP={r['http'] or 'no response'}")
            if "submittedValue" in r:
                print("    submitted data.shift =", r["submittedValue"])
            if "returnedValue" in r:
                print(f"    returned data.shift = {r['returnedValue']}  resourceVersion={r['resourceVersion']}")
            if "outcome" in r:
                print("   ", r["outcome"])
            if "storageObservation" in r:
                print("   ", r["storageObservation"])


def choose(question, choices):
    print(question)
    for key, text in choices.items():
        print(f"  {key:<9} {text}")
    while True:
        answer = input("> ").strip().lower()
        if answer in choices:
            return answer
        print("Choose one of " + ", ".join(choices) + ".")


def quorum_prediction():
    while True:
        value = input("Quorum: votes needed / configured voters (enter two numbers as N/D) > ")
        parts = [s.strip() for s in value.split("/")]
        if len(parts) == 2 and all(p.isascii() and p.isdigit() and len(p) <= 3 for p in parts):
            return tuple(map(int, parts))
        print("Enter the required votes and your denominator, separated by /.")


def grade(packet, quorum, layer, observation, repair, proof):
    voters = len(packet["nodes"])
    needed = voters // 2 + 1
    key = packet["answer"]
    return [
        ("Quorum", quorum == (needed, voters),
         f"A majority of {voters} configured voters requires {needed} votes. Offline members still count toward membership."),
        ("Failing layer", layer == key["layer"], LAYERS[key["layer"]]),
        ("Decisive observation", observation == key["observation"], OBSERVATIONS[key["observation"]]),
        ("Smallest recovery", repair == key["repair"], REPAIRS[key["repair"]]),
        ("Recovery evidence", proof == "write", PROOFS["write"] + " A TCP check observes only the listener."),
    ]


def play(packet):
    print(f"\n{LABEL} | {packet['id']} revision {packet['revision']} | CKA cluster-05")
    print(packet["ticket"])
    print(packet["incident"], "All times are UTC. Only credential-free synthetic excerpts are displayed.")
    before = packet["before"]
    while True:
        key = choose("Inspect any card, or answer for the initial window.", {**CARDS, "answer": "Submit decisions"})
        if key != "answer":
            show_card(packet, before, key)
            continue
        quorum = quorum_prediction()
        layer = choose("Which layer caused the operator's failed write?", LAYERS)
        observation = choose("Which decisive comparison is recorded in this packet?", OBSERVATIONS)
        repair = choose("Which smallest change addresses that finding?", REPAIRS)
        proof = choose("What evidence would establish that writes recovered?", PROOFS)
        results = grade(packet, quorum, layer, observation, repair, proof)
        for part, ok, feedback in results:
            print(f"{LABEL} | {part} | {'correct' if ok else 'revisit'} | {feedback}")
        if all(ok for _, ok, _ in results):
            print(f"\n{LABEL} | synthetic follow-up | {packet['change']}")
            after = packet["after"]
            for card in ("client", "peers", "api"):
                show_card(packet, after, card)
            return
        if choose("Continue?", {"retry": "Reinspect the original window", "end": "Finish"}) == "end":
            return


def main():
    parser = argparse.ArgumentParser(description="Is the API endpoint down, or has etcd lost quorum?")
    parser.add_argument("--case", choices=("a", "b"))
    args = parser.parse_args()
    try:
        letter = args.case or choose("Choose a snapshot exercise.", {"a": "Shift A", "b": "Shift B"})
        play(load_case(letter))
    except (EOFError, KeyboardInterrupt):
        print(f"\n{LABEL} closed.")


if __name__ == "__main__":
    main()
