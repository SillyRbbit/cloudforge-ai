"""Read-only, offline CKA cluster-01 snapshot exercise."""
import argparse
from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path

LABEL = "snapshot exercise"
ROOT = Path(__file__).resolve().parent / "fixtures"
GROUP = "rbac.authorization.k8s.io"
CARDS = {"identity": "Authenticated identity", "requests": "Exact requests and recorded responses",
         "accounts": "ServiceAccounts", "roles": "Role rules", "bindings": "RoleBinding"}
DIAGNOSES = {"subject": "The binding selects the wrong ServiceAccount.",
             "verb": "The bound Role lacks the requested verb.",
             "authn": "The reporting job failed to authenticate."}
EVIDENCE = {
    "namespaces": "username identifies reporting:reader, but subjects[0] identifies inventory/reader.",
    "verbs": "subjects[0] matches reporting/reader, but rules[0].verbs contains only get.",
    "http": "Both requests use HTTP GET, so a rule containing get permits both.",
    "binding": "metadata.namespace on a RoleBinding must match the caller's namespace.",
}
REPAIRS = {
    "replace": "Replace the reader subject with reporting/reader.",
    "list": "Add only list to the dedicated inventory Role, retaining get.",
    "append": "Keep existing subjects and append reporting/reader if absent.",
    "global": "Add a cluster-wide Pod get/list grant for reporting/reader.",
}


@dataclass(frozen=True)
class Probe:
    account_namespace: str
    method: str
    namespace: str
    name: str = ""

    @property
    def verb(self):
        if self.method == "DELETE":
            return "delete"
        return "get" if self.name else "list"

    @property
    def path(self):
        collection = f"/api/v1/namespaces/{self.namespace}/pods"
        return f"{collection}/{self.name}" if self.name else collection

    @property
    def description(self):
        return f"{self.account_namespace}/reader  {self.method} {self.path}  ({self.verb})"


PROBES = (
    Probe("reporting", "GET", "inventory"),
    Probe("reporting", "GET", "inventory", "inventory-api-0"),
    Probe("inventory", "GET", "inventory"),
    Probe("inventory", "GET", "inventory", "inventory-api-0"),
    Probe("reporting", "DELETE", "inventory", "inventory-api-0"),
    Probe("reporting", "GET", "reporting"),
)
APPROVED = {1, 2}


def load_case(letter):
    return json.loads((ROOT / f"inventory-{letter}.v1.json").read_text(encoding="utf-8"))


def matches_subject(binding, account_namespace):
    return any(s["kind"] == "ServiceAccount" and s["name"] == "reader"
               and s["namespace"] == account_namespace for s in binding["subjects"])


def permits(packet, probe):
    """Evaluate the named SA subjects and literal Pod rules used by these packets."""
    for binding in packet["bindings"]:
        scope = binding["metadata"].get("namespace")
        if scope is not None and scope != probe.namespace:
            continue
        if not matches_subject(binding, probe.account_namespace):
            continue
        ref = binding["roleRef"]
        for role in packet["roles"]:
            if (ref["kind"], ref["name"]) != (role["kind"], role["metadata"]["name"]):
                continue
            if role["kind"] == "Role" and role["metadata"]["namespace"] != scope:
                continue
            if any("" in r["apiGroups"] and "pods" in r["resources"] and probe.verb in r["verbs"]
                   for r in role["rules"]):
                return True
    return False


def decisions(packet):
    return {i for i, probe in enumerate(PROBES, 1) if permits(packet, probe)}


def apply_repair(original, repair):
    packet = deepcopy(original)
    binding = packet["bindings"][0]
    role = packet["roles"][0]
    subject = {"kind": "ServiceAccount", "namespace": "reporting", "name": "reader"}
    if repair == "replace":
        binding["subjects"] = [subject]
    elif repair == "append":
        if subject not in binding["subjects"]:
            binding["subjects"].append(subject)
    elif repair == "list":
        verbs = role["rules"][0]["verbs"]
        if "list" not in verbs:
            verbs.append("list")
    elif repair == "global":
        name = "all-namespace-pod-reader"
        packet["roles"].append({"apiVersion": GROUP + "/v1", "kind": "ClusterRole",
                                "metadata": {"name": name}, "rules": [
                                    {"apiGroups": [""], "resources": ["pods"], "verbs": ["get", "list"]}]})
        packet["bindings"].append({"apiVersion": GROUP + "/v1", "kind": "ClusterRoleBinding",
                                   "metadata": {"name": name}, "subjects": [subject],
                                   "roleRef": {"apiGroup": GROUP, "kind": "ClusterRole", "name": name}})
    else:
        raise ValueError(f"Unknown repair: {repair}")
    return packet


def grade(packet, diagnosis, evidence, after):
    if matches_subject(packet["bindings"][0], "reporting"):
        cause, fields = "verb", "verbs"
    else:
        cause, fields = "subject", "namespaces"
    if 1 not in after:
        repair_feedback = "The reporting identity still cannot list Pods in inventory."
    elif 6 in after:
        repair_feedback = "The ticket request succeeds, but probe 6 also grants Pod listing in reporting."
    elif 3 in after:
        repair_feedback = "The ticket request succeeds, but inventory/reader retains the unintended grant."
    else:
        repair_feedback = "The intended account has get and list in inventory. All four boundary probes are denied."
    return [("Failed check", diagnosis == cause, DIAGNOSES[cause]),
            ("Decisive fields", evidence == fields, EVIDENCE[fields]),
            ("Repair", after == APPROVED, repair_feedback)]


def choose(question, choices):
    print(question)
    for key, text in choices.items():
        print(f"  {key:<10} {text}")
    while True:
        answer = input("> ").strip().lower()
        if answer in choices:
            return answer
        print("Choose one of " + ", ".join(choices) + ".")


def predict():
    print("Predict which requests your proposed change would allow.")
    for i, probe in enumerate(PROBES, 1):
        print(f"  {i}. {probe.description}")
    while True:
        answer = input("Enter request numbers separated by spaces or commas, or none > ").strip().lower()
        if answer == "none":
            return set()
        tokens = answer.replace(",", " ").split()
        if tokens and all(t in {str(i) for i in range(1, len(PROBES) + 1)} for t in tokens):
            return {int(token) for token in tokens}
        print("Use the displayed request numbers, or enter none.")


def play(packet):
    print(f"\n{LABEL} | {packet['id']} revision {packet['revision']} | CKA cluster-01")
    print(packet["ticket"])
    print("Approve only Pod get and list in inventory for reporting/reader. "
          "The cards include every relevant grant for these two accounts. "
          "Only RBAC decides these requests in this packet.")
    while True:
        card = choose("Inspect in any order, or make a decision.", {**CARDS, "answer": "Make a decision"})
        if card != "answer":
            print(f"{LABEL} | {CARDS[card]}")
            print(json.dumps(packet[card], indent=2))
            continue
        diagnosis = choose("Which check failed?", DIAGNOSES)
        evidence = choose("Which exact fields establish that finding?", EVIDENCE)
        repair = choose("Choose the narrowest effective repair.", REPAIRS)
        predicted = predict()
        before = decisions(packet)
        after = decisions(apply_repair(packet, repair))
        for label, correct, text in grade(packet, diagnosis, evidence, after):
            print(f"{LABEL} | {label} | {'correct' if correct else 'revisit'} | {text}")
        print(f"{LABEL} | simulated follow-up | {REPAIRS[repair]}")
        for i, probe in enumerate(PROBES, 1):
            old, new = ("allow" if i in results else "deny" for results in (before, after))
            verdict = "correct" if (i in predicted) == (i in after) else "revisit"
            print(f"  {i}. {probe.description} | {old} -> {new} | prediction {verdict}")
        print("RoleBinding.metadata.namespace scopes the grant to resources in inventory. "
              "subjects[].namespace identifies the ServiceAccount's home namespace. "
              "A ClusterRoleBinding would extend its own grant across namespaces.")
        if choose("Continue?", {"retry": "Return to the original packet", "end": "Finish"}) == "end":
            return


def main():
    parser = argparse.ArgumentParser(description="Why can’t this ServiceAccount list Pods?")
    parser.add_argument("--case", choices=("a", "b"))
    args = parser.parse_args()
    try:
        letter = args.case or choose("Choose a snapshot exercise.", {"a": "Inventory A", "b": "Inventory B"})
        play(load_case(letter))
    except (EOFError, KeyboardInterrupt):
        print(f"\n{LABEL} closed.")


if __name__ == "__main__":
    main()
