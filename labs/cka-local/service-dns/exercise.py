"""An offline CKA networking-06 exercise. All DNS evidence comes from local JSON."""

import json
from pathlib import Path


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v1"
LABEL = "snapshot exercise"
TICKET = "The reporting Pod cannot resolve the inventory Service."
LOOKUPS = {
    "short": "Short Service name via the Pod's configured resolver",
    "qualified": "Fully qualified Service name via the Pod's configured resolver",
    "direct": "Fully qualified Service name explicitly sent to cluster DNS",
}
CAUSES = {
    "name": "The application uses a short Service name from another namespace.",
    "resolver": "The Pod inherited a node resolver that cannot answer this cluster name.",
    "outage": "CoreDNS cannot answer this Service's A query from the reporting Pod.",
}
OBSERVATIONS = {
    "name": "At the same resolver, the short name fails and the fully qualified name returns the Service IP.",
    "resolver": "The same fully qualified name fails at the configured resolver and returns the Service IP at cluster DNS.",
    "ip": "The Service object lists a ClusterIP.",
}
CHANGES = {
    "qualify": "Configure the application to use the fully qualified inventory Service name.",
    "policy": "Set dnsPolicy to ClusterFirst in the client's Pod template and roll out the client.",
    "restart": "Restart CoreDNS and keep the client settings.",
}


def choose(prompt, choices):
    numbers = {str(index): key for index, key in enumerate(choices, start=1)}
    print(f"\n{prompt}")
    for index, key in numbers.items():
        print(f"  {index}. {choices[key]}")
    while True:
        answer = input("Choose a number (q to quit): ").strip().lower()
        if answer == "q":
            raise EOFError
        if answer in numbers:
            return numbers[answer]
        print(f"Enter 1 through {len(numbers)}, or q.")


def show_lookup(case, key):
    row = case["lookups"][key]
    client = case["client"]
    print(f"\n[{LABEL} · synthetic A lookup] {LOOKUPS[key]}")
    print(f"From Pod {client['namespace']}/{client['name']} | input {row['input']} | resolver {row['resolver']}")
    for name in row["qnames"]:
        print(f"  A {name} -> {row['rcode']} {' '.join(row['answers'])}".rstrip())


def inspect(case):
    choices = {
        "pod": "Client Pod and configured application name",
        "config": "Effective /etc/resolv.conf",
        "service": "Service and cluster DNS inventory",
        **LOOKUPS,
        "submit": "Make my four choices",
    }
    client = case["client"]
    service = case["service"]
    while True:
        key = choose("Which snapshot would you like to inspect?", choices)
        if key == "submit":
            return
        if key in LOOKUPS:
            show_lookup(case, key)
            continue
        print(f"\n[{LABEL} · synthetic inventory]")
        if key == "pod":
            print(f"Pod {client['namespace']}/{client['name']} | dnsPolicy: {client['dnsPolicy']}")
            print(f"hostNetwork: {str(client['hostNetwork']).lower()}")
            print("Application target:", case["lookups"][client["application_lookup"]]["input"])
        elif key == "config":
            print(f"{client['namespace']}/{client['name']} /etc/resolv.conf")
            print(*case["resolv_conf"], sep="\n")
        elif key == "service":
            print(f"Service {service['namespace']}/{service['name']} | ClusterIP {service['clusterIP']} | TCP/{service['port']}")
            print(f"Service {client['namespace']}/{service['name']}: absent")
            print(f"Cluster domain: {case['cluster_domain']} | kube-system/kube-dns: {case['cluster_dns']}")


def assess(case, lookup, cause, observation, change):
    rows = case["lookups"]
    client = case["client"]
    service = case["service"]
    original = rows[client["application_lookup"]]
    selected = rows[lookup]
    absolute = rows["qualified"]
    short = rows["short"]
    direct = rows["direct"]
    ip = service["clusterIP"]
    resolves = selected["answers"] == [ip]
    namespace_case = absolute["answers"] == [ip]
    finding = "name" if namespace_case else "resolver"

    if namespace_case:
        diagnosis = (f"The application asks for {original['input']} from namespace {client['namespace']}. "
                     f"Its search list omits {service['namespace']}.svc.{case['cluster_domain']}.")
        comparison = (f"{short['resolver']} returned {short['rcode']} for the short lookup "
                      f"and {ip} for {absolute['input']}")
    else:
        diagnosis = (f"The application already uses {original['input']} The client's {client['dnsPolicy']} "
                     f"policy selects the node resolver {original['resolver']}.")
        comparison = (f"For {absolute['input']} the Pod received {absolute['rcode']} from "
                      f"{absolute['resolver']} and {ip} from {direct['resolver']}.")

    if resolves:
        if namespace_case:
            diagnostic = f"You kept the resolver at {original['resolver']} and changed the query to the absolute name."
        else:
            diagnostic = f"You kept the absolute name and changed the resolver from {original['resolver']} to {selected['resolver']}."
    else:
        diagnostic = (f"{selected['resolver']} returned {selected['rcode']} for {selected['input']}. "
                      "Compare the failing lookup to one that returns the inventory ClusterIP.")
    if cause == "outage":
        diagnosis = f"Cluster DNS at {direct['resolver']} returned {ip} to this Pod for this record. " + diagnosis
    if observation == "ip":
        comparison = "The inventory gives the expected address. It takes two lookup transcripts to isolate the fault. " + comparison

    if change == "qualify":
        repair_ok = namespace_case
        repair = (f"Keeping {absolute['resolver']} and using {absolute['input']} gives "
                  f"{ip if repair_ok else absolute['rcode']} in the configured-resolver transcript.")
    elif change == "policy":
        repair_ok = not namespace_case
        if repair_ok:
            repair = (f"With ClusterFirst, the replacement client would use {direct['resolver']}. "
                      f"The same Pod's direct lookup already shows {ip} for the unchanged application name.")
        else:
            repair = (f"The client already uses ClusterFirst. Its short lookup still receives "
                      f"{short['rcode']} at {short['resolver']}.")
    else:
        repair_ok = False
        repair = (f"The direct lookup already returned {ip}. Restarting CoreDNS leaves "
                  "the failing application name and resolver combination in place.")
    return [
        ("Diagnostic lookup", resolves, diagnostic),
        ("Diagnosis", cause == finding, diagnosis),
        ("Decisive observation", observation == finding, comparison),
        ("Smallest effective change", repair_ok, repair),
    ]


def main():
    print(f"Why can’t this Pod resolve the Service? · CKA networking-06 · {LABEL}")
    print("All transcripts are synthetic. You can inspect any card more than once.")
    key = choose("Choose a case", {"quay": "Quay", "ridge": "Ridge"})
    case = json.loads((FIXTURES / f"{key}.json").read_text(encoding="utf-8"))
    print(f"\n{case['id'].title()} · revision {case['revision']} · {LABEL}\n{TICKET}")
    print("Recorded application lookup from the affected Pod:")
    show_lookup(case, case["client"]["application_lookup"])
    inspect(case)
    lookup = choose("Which additional lookup would isolate one variable and return the expected ClusterIP?", LOOKUPS)
    show_lookup(case, lookup)
    cause = choose("What explains the application lookup failure?", CAUSES)
    observation = choose("Which observation isolates that cause?", OBSERVATIONS)
    change = choose("What is the smallest effective change?", CHANGES)
    results = assess(case, lookup, cause, observation, change)
    for title, supported, feedback in results:
        print(f"\n[{LABEL}] {title} — {'supported' if supported else 'revisit'}\n{feedback}")
    print(f"\n[{LABEL}] {sum(ok for _, ok, _ in results)}/4 choices supported.")
    print(f"The successful A lookup returned the Service ClusterIP. To verify application access, "
          f"the reporting Pod would need to connect on TCP/{case['service']['port']} and receive "
          "the expected application response. This packet contains DNS observations only.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print(f"\nClosed {LABEL}.")
