"""Read-only networking-05 exercise using two supplied Ingress snapshots."""
import argparse
import json
from copy import deepcopy
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v1"
LABEL = "snapshot exercise"
HOST = "inventory.example.test"
PROBES = ((HOST, "/api"), (HOST, "/api/items"), (HOST, "/apiv2"), ("other.example.test", "/api/items"))
CARDS = {"http": "Original HTTP exchange", "ingress": "Ingress and class", "service": "Service ports",
         "slice": "Ready EndpointSlice entries", "controller": "Controller access log", "backend": "Backend access log"}
LISTENERS = {"api": "Inventory API listener", "diagnostics": "Inventory diagnostics listener", "default": "Default backend"}
DESTINATIONS = {**LISTENERS, "unresolved": "Backend Service port cannot be resolved"}
CHANGES = {"prefix": "Set pathType to Prefix on the existing /api rule.",
           "api": "Reference the existing Service port named api.",
           "target": "Use the API Pod targetPort number 8080 as the Ingress Service port number.",
           "catchall": "Send every host and path to the inventory API using a hostless Prefix / rule."}


def load_case(letter):
    def read(name):
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return read("environment.json"), read(f"inventory-{letter}.json")


def proposed_rule(packet, change):
    rule = deepcopy(packet["ingress"]["spec"]["rules"][0])
    path = rule["http"]["paths"][0]
    backend = path["backend"]["service"]
    if change == "prefix":
        path["pathType"] = "Prefix"
    elif change == "api":
        backend["port"] = {"name": "api"}
    elif change == "target":
        backend["port"] = {"number": 8080}
    elif change == "catchall":
        del rule["host"]
        path.update(path="/", pathType="Prefix")
        backend["port"] = {"name": "api"}
    return rule


def route(env, rule, host, request_path):
    path = rule["http"]["paths"][0]
    configured = path["path"]
    matches = request_path == configured
    if path["pathType"] == "Prefix":
        base = configured.rstrip("/")
        matches = request_path == base or request_path.startswith(base + "/")
    if rule.get("host", host) != host or not matches:
        return env["controller"]["fallback"]
    ref = path["backend"]["service"]
    service = env["service"]
    if ref["name"] == service["metadata"]["name"]:
        for port in service["spec"]["ports"]:
            if ref["port"] in ({"name": port["name"]}, {"number": port["port"]}):
                return port["name"]
    return "unresolved"


def inspect(env, packet, card):
    print(f"\n{LABEL} | {CARDS[card]}")
    if card in ("controller", "backend"):
        for i, row in enumerate(packet[card + "Log"], 1):
            print(f"{card} row {i}  {json.dumps(row)}")
    else:
        data = {"http": packet["http"], "ingress": [packet["ingress"], env["ingressClass"], env["controller"]],
                "service": env["service"], "slice": env["endpointSlice"]}
        print(json.dumps(data[card], indent=2))


def choose(prompt, choices):
    print(prompt)
    for key, title in choices.items():
        print(f"  {key:<12} {title}")
    while True:
        value = input("> ").strip().lower()
        if value in choices:
            return value
        if value == "q":
            raise EOFError
        print("Choose one of " + ", ".join(choices) + ", or q to quit.")


def select_row(packet, kind):
    options = {str(i): f"{r['requestId']}  {r['host']}{r['path']}"
               for i, r in enumerate(packet[kind + "Log"], 1)}
    return packet[kind + "Log"][int(choose(f"Cite the {kind} log row.", options)) - 1]


def grade(env, packet, source, controller, backend, change):
    exchange = packet["http"]
    rid = exchange["requestId"]
    observed = next(r for r in packet["backendLog"] if r["requestId"] == rid)
    proof = (controller["requestId"] == backend["requestId"] == rid
             and controller["upstream"] == backend["localAddress"]
             and controller["upstreamStatus"] == backend["responseStatus"] == exchange["status"])
    rule = proposed_rule(packet, change)
    destinations = [route(env, rule, host, path) for host, path in PROBES]
    boundaries_ok = destinations == ["api", "api", "default", "default"]
    original = packet["ingress"]["spec"]["rules"][0]["http"]["paths"][0]
    repair_feedback = ("Preserve the host and /api path and change Exact to Prefix." if original["pathType"] == "Exact"
                       else "Keep the Prefix rule. Select the api Service port (80), which maps to Pod port 8080.")
    if change == "target":
        repair_feedback += " Service inventory exposes 80 and 81. Neither Service port is numbered 8080."
    if change == "catchall":
        repair_feedback += " The catch-all also sends /apiv2 and the other Host to the API."
    return [
        ("Responder", source == observed["listener"], f"The {observed['listener']} listener returned the 404. " +
         ("Exact /api missed /api/items, so the controller used its default backend." if original["pathType"] == "Exact"
          else "Prefix /api matched, and diagnostics Service port 81 forwarded to Pod port 9090.")),
        ("Cited observation", proof, f"Join request {rid}: controller upstream and backend localAddress "
         f"both identify {observed['localAddress']}, where the listener logged status 404."),
        ("Repair", boundaries_ok, repair_feedback),
    ], destinations


def play(env, packet):
    print(f"\n{LABEL} | {packet['id']} revision {packet['revision']} | CKA networking-05")
    print(packet["ticket"])
    print("Serve /api and its child paths on inventory.example.test. Other hosts and paths use the default backend.")
    while True:
        card = choose("Inspect a card in any order, or submit your decisions. Enter q to finish.",
                      {**CARDS, "answer": "Answer"})
        if card != "answer":
            inspect(env, packet, card)
            continue
        source = choose("Which component returned the original 404?", LISTENERS)
        controller = select_row(packet, "controller")
        backend = select_row(packet, "backend")
        change = choose("Choose the narrowest effective repair.", CHANGES)
        predictions = [choose(f"After YOUR change, where does GET {host}{path} go?", DESTINATIONS)
                       for host, path in PROBES]
        results, actual = grade(env, packet, source, controller, backend, change)
        for part, ok, explanation in results:
            print(f"{LABEL} | {part} | {'correct' if ok else 'revisit'} | {explanation}")
        for (host, path), predicted, destination in zip(PROBES, predictions, actual):
            mark = "correct" if predicted == destination else "revisit"
            print(f"{LABEL} | GET {host}{path} | {mark} | predicted {predicted}, routes to {destination}")
        if all(ok for _, ok, _ in results) and predictions == actual:
            print(f"\n{LABEL} | synthetic follow-up | repaired ticket")
            print(json.dumps(packet["followup"], indent=2))
            return
        if choose("Continue?", {"retry": "Try again from the original snapshot", "end": "Finish"}) == "end":
            return


def main():
    parser = argparse.ArgumentParser(description="Which component returned this 404?")
    parser.add_argument("--case", choices=("a", "b"), help="open a specific inventory case")
    args = parser.parse_args()
    try:
        case = args.case or choose("Choose a snapshot exercise.", {"a": "Inventory A", "b": "Inventory B"})
        play(*load_case(case))
    except (EOFError, KeyboardInterrupt):
        print(f"\n{LABEL} closed.")


if __name__ == "__main__":
    main()
