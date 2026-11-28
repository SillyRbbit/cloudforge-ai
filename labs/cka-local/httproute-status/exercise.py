"""CKA networking-04. Read synthetic Gateway API excerpts from a local packet."""

import json
from pathlib import Path


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v1"
LABEL = "snapshot exercise"
TICKET = "The inventory route is configured, but clients cannot reach the API."
GROUP = "gateway.networking.k8s.io"
CARDS = {
    "listener": "Intended Gateway listener and allowedRoutes",
    "route": "HTTPRoute generation, parentRefs, matches and backendRefs",
    "namespaces": "Namespace labels and approved scope",
    "service": "Backend Service and ports",
    "grants": "ReferenceGrant inventory",
    "status": "HTTPRoute status for the intended parent",
}
CAUSES = {
    "Accepted": "The listener does not admit routes from the route namespace.",
    "ResolvedRefs": "The route lacks permission to reference its backend Service.",
    "port": "The route references a port missing from the Service.",
}
ACTIONS = {
    "label": "Add the approved edge-access label to reports. Keep the listener selector.",
    "grant": "In warehouse, grant HTTPRoutes from reports access to Service inventory-api only.",
    "wrong_namespace": "Put that same named Service grant in reports.",
    "all": "Set the listener to allow routes from every namespace.",
}
PROOFS = {
    "request": "Send an HTTP request through the intended Gateway with the matching Host and path, then verify the inventory API response.",
    "status": "Two True conditions prove that a client received the expected inventory response.",
    "service": "Finding the Service port proves that the request reached a healthy backend.",
}


def choose(title, options):
    print("\n" + title)
    numbers = {str(i): key for i, key in enumerate(options, 1)}
    for number, key in numbers.items():
        print(f"  {number}. {options[key]}")
    while True:
        answer = input("Choice (q to quit): ").strip().lower()
        if answer == "q":
            raise EOFError
        if answer in numbers:
            return numbers[answer]
        print(f"Enter 1 through {len(options)}, or q.")


def status_choices(case, moment):
    choices = {}
    for when in ("archive", moment):
        row = case["status"][when]
        ref = row["parentRef"]
        parent = f"{ref['namespace']}/{ref['name']}#{ref['sectionName']}"
        for cond in row["conditions"]:
            kind = cond["type"]
            choices[when, kind] = (f"{when} | {parent} | {kind}={cond['status']} "
                                   f"({cond['reason']}) | observedGeneration={cond['observedGeneration']}")
    return choices


def cited(case, selection, moment, kind, value):
    when, picked = selection
    status = case["status"][when]
    target = case["assignment"]
    namespace, name = target["gateway"].split("/")
    parent = {"group": GROUP, "kind": "Gateway", "namespace": namespace,
              "name": name, "sectionName": target["listener"]}
    return (when == moment and picked == kind
            and status["parentRef"] == parent and parent in case["route"]["spec"]["parentRefs"]
            and status["controllerName"] == case["assignment"]["controller"]
            and any(c["type"] == kind and c["status"] == value
                    and c["observedGeneration"] == case["route"]["metadata"]["generation"]
                    for c in status["conditions"]))


def show_card(case, key):
    print(f"\n[{LABEL} · synthetic] {CARDS[key]}")
    if key == "status":
        print("Historical capture:", case["archiveNote"])
        print("Current HTTPRoute metadata.generation:", case["route"]["metadata"]["generation"])
        status = case["status"]["ticket"]
        print("status.parents[].parentRef:", json.dumps(status["parentRef"]))
        print("controllerName:", status["controllerName"])
        print(*status_choices(case, "ticket").values(), sep="\n")
    else:
        if key == "namespaces":
            print(case["assignment"]["policy"])
        if key == "listener":
            print("Gateway:", case["assignment"]["gateway"])
        if key == "grants":
            print("Complete grants in reports and warehouse at ticket time:")
        print(json.dumps(case[key], indent=2))


def proposed_grant(case, namespace):
    route = case["route"]
    backend = route["spec"]["rules"][0]["backendRefs"][0]
    return {"metadata": {"namespace": namespace},
            "spec": {"from": [{"group": GROUP, "kind": "HTTPRoute", "namespace": route["metadata"]["namespace"]}],
                     "to": [{"group": "", "kind": "Service", "name": backend["name"]}]}}


def evaluate(case, action=None):
    """Apply one hypothetical edit to the packet's namespace selector or backend grant."""
    route = case["route"]
    source = route["metadata"]["namespace"]
    labels = {name: dict(values) for name, values in case["namespaces"].items()}
    selector = case["listener"]["allowedRoutes"]["namespaces"]["selector"]["matchLabels"]
    if action == "label":
        labels[source]["training.example.test/edge-access"] = "internal"
    admitted = {name for name, values in labels.items()
                if action == "all" or all(values.get(k) == v for k, v in selector.items())}

    backend = route["spec"]["rules"][0]["backendRefs"][0]
    target = backend["namespace"]
    grants = list(case["grants"])
    if action in ("grant", "wrong_namespace"):
        grants.append(proposed_grant(case, target if action == "grant" else source))
    service = case["service"]
    permitted = source == target or any(
        grant["metadata"]["namespace"] == target
        and {"group": GROUP, "kind": "HTTPRoute", "namespace": source} in grant["spec"]["from"]
        and any(to["group"] == "" and to["kind"] == "Service" and to.get("name", backend["name"]) == backend["name"]
                for to in grant["spec"]["to"])
        for grant in grants
    )
    resolves = (permitted and service["metadata"] == {"name": backend["name"], "namespace": target}
                and any(port["port"] == backend["port"] for port in service["spec"]["ports"]))
    return admitted, resolves


def assess(case, cause, evidence, action):
    source = case["route"]["metadata"]["namespace"]
    initial, _ = evaluate(case)
    fault = "Accepted" if source not in initial else "ResolvedRefs"
    admitted, resolves = evaluate(case, action)
    effective = source in admitted and resolves
    minimal = effective and admitted == (initial | {source})
    observation = status_choices(case, "ticket")["ticket", fault]
    if evidence[0] == "archive":
        observation = "The archived observation predates the current route generation. Current evidence: " + observation
    if fault == "Accepted":
        diagnosis = "The listener selector admits ledger. The reports namespace is missing its approved label."
    else:
        diagnosis = "The listener admits reports. The named Service and port exist, but warehouse has no matching grant."
    if action == "all":
        repair = "Allowing all namespaces also admits sandbox, outside the approved listener scope."
    elif action == "wrong_namespace":
        repair = "A grant in reports can authorize targets in reports. The backend is in warehouse."
    elif action == "label":
        repair = ("The approved label admits reports and preserves ledger's access." if source not in initial
                  else "The reports namespace already carries the approved label.")
        repair += " Backend permissions stay the same."
    else:
        repair = "The warehouse grant authorizes the named Service for HTTPRoutes from reports. It makes no change to listener admission."
    rows = [
        ("Failed relationship", cause == fault, diagnosis),
        ("Decisive condition", cited(case, evidence, "ticket", fault, "False"), observation),
        ("Narrowest effective repair", minimal, repair),
    ]
    return rows, effective


def report(title, ok, detail):
    print(f"\n[{LABEL}] {title} — {'supported' if ok else 'revisit'}\n{detail}")


def followup(case, action):
    admitted, _ = evaluate(case, action)
    print(f"\n[{LABEL} · synthetic follow-up] {ACTIONS[action]}")
    print("Namespaces admitted in this packet:", ", ".join(sorted(admitted)))
    if action == "grant":
        grant = proposed_grant(case, case["service"]["metadata"]["namespace"])
        print("New ReferenceGrant excerpt:", json.dumps(grant, indent=2))
    print("Reporting controller:", case["status"]["followup"]["controllerName"])
    print("HTTPRoute generation:", case["route"]["metadata"]["generation"])
    options = status_choices(case, "followup")
    selections = []
    for kind in ("Accepted", "ResolvedRefs"):
        choice = choose(f"Which row verifies {kind} for the intended parent now?", options)
        selections.append(cited(case, choice, "followup", kind, "True"))
    proof = choose("What would establish end-to-end access?", PROOFS)
    for ok, kind in zip(selections, ("Accepted", "ResolvedRefs")):
        report(kind, ok, options["followup", kind])
    spec = case["route"]["spec"]
    path = spec["rules"][0]["matches"][0]["path"]["value"]
    report("Application evidence", proof == "request",
           f"A client would need to send GET {path} through the intended listener with Host: {spec['hostnames'][0]} "
           "and verify the expected inventory response. This packet contains controller observations only.")


def main():
    print(f"Why isn’t this HTTPRoute serving traffic? · CKA networking-04 · {LABEL}")
    key = choose("Choose a case", {"birch": "Birch", "cedar": "Cedar"})
    case = json.loads((FIXTURES / f"{key}.json").read_text(encoding="utf-8"))
    print(f"\n[{LABEL} · {key.title()} v{case['revision']}] {TICKET}")
    target = case["assignment"]
    print(f"Investigate Gateway {target['gateway']} listener {target['listener']} managed by {target['controller']}.")
    while True:
        key = choose("Inspect a card or submit your choices.", {**CARDS, "submit": "Submit choices"})
        if key == "submit":
            break
        show_card(case, key)
    cause = choose("Which relationship explains the ticket?", CAUSES)
    evidence = choose("Cite the decisive condition.", status_choices(case, "ticket"))
    action = choose("Choose the narrowest effective repair.", ACTIONS)
    rows, effective = assess(case, cause, evidence, action)
    for row in rows:
        report(*row)
    print(f"\n[{LABEL}] {sum(ok for _, ok, _ in rows)}/3 choices supported.")
    if effective:
        followup(case, action)
    else:
        print(f"[{LABEL}] This change leaves the route fault in place. Relaunch to try another repair.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print(f"\nClosed {LABEL}.")
