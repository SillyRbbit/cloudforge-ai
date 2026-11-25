"""Compare a submitted ingress policy with one reviewed set of ordinary Pod connections."""
import hashlib
import json
from pathlib import Path

import yaml

from . import network_policy, result_explanations
from .manifest import ManifestError, ManifestLoader, dns_name, label_key, label_value
from .schemas import NetworkPolicyComparison

EXERCISE = "cka-network-policy-ingress"
SNAPSHOT_ID = "study-api-ingress"
REVISION = 1
SNAPSHOT = Path(__file__).with_name("exercises") / "connection-snapshots" / "ingress-v1.json"
DIGEST = "0453bab1b588147669688f61e03716629b334c918dda788eb672bbb0a0e91c3f"


def load_snapshot():
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("The reviewed ingress comparison snapshot changed within revision 1")
    data = json.loads(raw)
    if data["id"] != SNAPSHOT_ID or data["revision"] != REVISION:
        raise ValueError("Unexpected ingress comparison snapshot identity")
    namespaces, pods = data["namespaces"], data["pods"]
    for name, labels in namespaces.items():
        if (not dns_name(name) or labels.get(network_policy.NAMESPACE_NAME) != name
                or any(not label_key(k) or not label_value(v) for k, v in labels.items())):
            raise ValueError("Invalid namespace in the ingress comparison snapshot")
    for name, pod in pods.items():
        if (not dns_name(name) or pod["namespace"] not in namespaces
                or any(not label_key(k) or not label_value(v) for k, v in pod["labels"].items())):
            raise ValueError("Invalid Pod in the ingress comparison snapshot")
    seen = set()
    for c in data["connections"]:
        identity = (c["source"], c["destination"], c["protocol"], c["port"])
        dest = pods[c["destination"]]
        if (identity in seen or c["source"] not in pods or c["source"] == c["destination"]
                or dest["namespace"] != "study" or dest["labels"].get("app") != "api"
                or c["protocol"] not in ("TCP", "UDP", "SCTP") or type(c["port"]) != int or not 1 <= c["port"] <= 65535):
            raise ValueError("Invalid candidate in the ingress comparison snapshot")
        seen.add(identity)
    if not seen:
        raise ValueError("No connections in the ingress comparison snapshot")
    return data


def eligible(result):
    if result.exercise_id != EXERCISE or (result.exercise_revision, result.grader_revision) != (1, 1):
        return False
    checks = {row["id"]: row["passed"] for row in result.snapshot["feedback"]}
    return (checks.get("target") is True and checks.get("direction") is True
            and (checks.get("sources") is False or checks.get("ports") is False))


def model_connection(snapshot, candidate, rules):
    def endpoint(name):
        pod = snapshot["pods"][name]
        return {"name": name, **pod, "namespace_labels": snapshot["namespaces"][pod["namespace"]]}

    src, dst = endpoint(candidate["source"]), endpoint(candidate["destination"])
    protocol, port = candidate["protocol"], candidate["port"]
    task = network_policy.ORIGINAL
    expected = (src["namespace"] == "study" and src["labels"].get(task.source_key) == task.source_value
                and protocol == "TCP" and port == task.port)
    labels = {("pod", key): value for key, value in src["labels"].items()}
    labels.update({("namespace", key): value for key, value in src["namespace_labels"].items()})
    matching_rule = None
    any_source = False
    for number, (peers, ranges) in enumerate(rules, 1):
        if not any(network_policy.matches_constraints(peer, labels) for peer in peers):
            continue
        any_source = True
        if not ranges or any(proto == protocol and (start is None or start <= port <= end)
                             for proto, start, end in ranges):
            matching_rule = number
            break
    allowed = matching_rule is not None
    if allowed == expected:
        return None
    connection = {"source": src, "destination": dst, "protocol": protocol, "port": port,
                  "expected": "allow" if expected else "deny", "submitted": "allow" if allowed else "deny"}
    source = f'{src["namespace"]}/{src["name"]}'
    if allowed:
        reason = (f"Ingress rule {matching_rule} admits {source} on {protocol} {port}, "
                  "while the task permits only study Pods with role=client on TCP 8080.")
    elif any_source:
        reason = (f"The task permits {source} on {protocol} {port}, but none of the ingress rules "
                  "that match this source also permit its protocol and port.")
    else:
        reason = f"The task permits {source} on {protocol} {port}, but no ingress rule selects this source."
    return connection, reason


def compare(result):
    identity = {"result_id": result.id, "exercise_id": result.exercise_id, "draft_revision": result.draft_revision,
                "snapshot_id": SNAPSHOT_ID, "snapshot_revision": REVISION}

    def insufficient(reason):
        return NetworkPolicyComparison(**identity, status="insufficient_evidence", explanation=reason, citation=None, connection=None)

    try:
        snapshot = load_snapshot()
        citation = result_explanations.load_connection_passage()
    except (OSError, ValueError):
        return insufficient("The reviewed connection snapshot or its pinned Kubernetes passage is unavailable.")
    try:
        manifest = result.snapshot.get("manifest")
        if not isinstance(manifest, str) or len(manifest) > 16384:
            return insufficient("The saved result has no supported NetworkPolicy YAML to compare.")
        doc = yaml.load(manifest, Loader=ManifestLoader)
        checks = network_policy.evaluate(doc, network_policy.ORIGINAL)
        saved = {row["id"]: row["passed"] for row in result.snapshot["feedback"]}
        if checks != saved or result.snapshot.get("diagnostic"):
            return insufficient("The saved findings and the submitted NetworkPolicy cannot be reconciled.")
        if not checks["resource"]:
            return insufficient("The submitted resource does not identify a named NetworkPolicy in the snapshot's study namespace.")
        rules = list(network_policy.ingress_rules(doc["spec"].get("ingress", [])))
    except (ManifestError, yaml.YAMLError, ValueError, OverflowError):
        return insufficient("The saved NetworkPolicy could not be evaluated with the original local grader.")
    # Candidate order is part of the digested snapshot revision.
    for candidate in snapshot["connections"]:
        difference = model_connection(snapshot, candidate, rules)
        if difference:
            connection, reason = difference
            return NetworkPolicyComparison(**identity, status="demonstrated", connection=connection,
                                           explanation=reason, citation=citation)
    return insufficient("All candidate connections in this snapshot agree with the task, so none demonstrates the saved miss.")
