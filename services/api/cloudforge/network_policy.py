"""Bounded, local evaluation of one NetworkPolicy; no Kubernetes client or shell."""

from itertools import product
import math

import yaml

from .manifest import (
    Constraint, ManifestError, ManifestLoader, dns_name, label_key, label_value,
    mapping, parse_selector, sequence,
)


REQUIREMENTS = ("resource", "target", "direction", "sources", "ports")
NAMESPACE_NAME = "kubernetes.io/metadata.name"
SOURCE = {("namespace", NAMESPACE_NAME): "study", ("pod", "role"): "client"}


def parse_peer(peer):
    mapping(peer, {"podSelector", "namespaceSelector"}, "a policy peer (use label selectors)")
    if not peer:
        raise ManifestError("Specify a podSelector or namespaceSelector in each policy peer.")
    namespace = parse_selector(peer["namespaceSelector"]) if "namespaceSelector" in peer else {
        NAMESPACE_NAME: Constraint(allowed={"study"})
    }
    # Kubernetes supplies the immutable namespace-name label on every Namespace.
    namespace.setdefault(NAMESPACE_NAME, Constraint()).excluded.add(None)
    pods = parse_selector(peer.get("podSelector", {}))
    return {**{("namespace", key): value for key, value in namespace.items()},
            **{("pod", key): value for key, value in pods.items()}}


def covers_required_clients(peers):
    """Prove equality of a union of selector conjunctions with the requested group."""
    if not peers:
        return False
    subsets = []
    for peer in peers:
        # A union cannot undo any extra permission granted by one of its members.
        if any(key not in peer or peer[key].possibilities() != {value} for key, value in SOURCE.items()):
            return False
        subsets.append({k: v for k, v in peer.items() if k not in SOURCE})
    if any(not selector for selector in subsets):
        return True

    # Selectors only distinguish values they name, missing labels, and all other values.
    # Namespace labels and Pod labels are separate dimensions even when keys coincide.
    other_value = object()
    domains = {}
    for selector in subsets:
        for key, condition in selector.items():
            domain = domains.setdefault(key, {None, other_value})
            domain.update(condition.allowed or ())
            domain.update(condition.excluded)
    if math.prod(map(len, domains.values())) > 4096:
        raise ManifestError("This selector union is too complex for the local checker. Simplify the peer selectors.")
    for combination in product(*domains.values()):
        point = dict(zip(domains, combination, strict=True))
        if not any(all((condition.allowed is None or point[key] in condition.allowed)
                       and point[key] not in condition.excluded for key, condition in selector.items())
                   for selector in subsets):
            return False
    return True

def only_required_port(port):
    mapping(port, {"port", "endPort", "protocol"}, "an ingress port")
    number = port.get("port")
    end = port.get("endPort", number)
    protocol = port.get("protocol", "TCP")
    if "port" in port and (type(number) is not int or not 1 <= number <= 65535):
        raise ManifestError("Use numeric ports from 1 to 65535 in this exercise.")
    if "endPort" in port and (type(end) is not int or number is None or not number <= end <= 65535):
        raise ManifestError("Specify a valid numeric port range.")
    if protocol not in ("TCP", "UDP", "SCTP"):
        raise ManifestError("Check the network protocol on each ingress port.")
    return protocol == "TCP" and number == end == 8080


def evaluate(document):
    mapping(document, {"apiVersion", "kind", "metadata", "spec"}, "the NetworkPolicy")
    meta = mapping(document.get("metadata", {}), {"name", "namespace", "labels", "annotations"}, "metadata")
    for field_name in ("annotations", "labels"):
        values = meta.get(field_name, {})
        if not isinstance(values, dict) or not all(label_key(k) and isinstance(v, str) for k, v in values.items()):
            raise ManifestError("Use valid metadata label/annotation keys and text values.")
    if not all(label_value(value) for value in meta.get("labels", {}).values()):
        raise ManifestError("Use valid metadata label values.")
    resource = (document.get("apiVersion") == "networking.k8s.io/v1"
                and document.get("kind") == "NetworkPolicy" and dns_name(meta.get("name"))
                and meta.get("namespace") == "study")
    spec = mapping(document.get("spec", {}), {"podSelector", "policyTypes", "ingress", "egress"}, "spec")
    selected = parse_selector(spec.get("podSelector", {}))
    target = set(selected) == {"app"} and selected["app"].possibilities() == {"api"}
    egress = sequence(spec.get("egress", []), "egress")
    types = sequence(spec.get("policyTypes", []), "policyTypes")
    if not all(t in ("Ingress", "Egress") for t in types) or len(set(types)) != len(types):
        raise ManifestError("Use unique Ingress or Egress entries in policyTypes.")
    # Kubernetes defaults policyTypes to Ingress, plus Egress only when an egress rule exists.
    for rule in egress:
        mapping(rule, {"to", "ports"}, "an egress rule")
        for peer in sequence(rule.get("to", []), "egress to"):
            parse_peer(peer)
        for port in sequence(rule.get("ports", []), "egress ports"):
            only_required_port(port)
    direction = types == ["Ingress"] if types else not egress
    peers, port_checks = [], []
    for rule in sequence(spec.get("ingress", []), "ingress"):
        mapping(rule, {"from", "ports"}, "an ingress rule")
        sources = sequence(rule.get("from", []), "ingress from")
        relations = [parse_peer(peer) for peer in sources] if sources else [{}]
        ports = sequence(rule.get("ports", []), "ingress ports")
        checks = [only_required_port(port) for port in ports]
        reachable = [peer for peer in relations if all(c.possibilities() != set() for c in peer.values())]
        if reachable:
            peers.extend(reachable)
            # Missing/empty ports allow all ports and protocols.
            port_checks.append(bool(checks) and all(checks))
    source = covers_required_clients(peers)
    ports = bool(port_checks) and all(port_checks)
    return dict(zip(REQUIREMENTS, (resource, target, direction, source, ports), strict=True))


FEEDBACK = {
    "resource": ("The resource type, policy name and namespace match.", "Use a named networking.k8s.io/v1 NetworkPolicy in namespace study."),
    "target": ("The selector matches exactly the app=api destination group.", "Select the entire app=api group and exclude other destination Pods."),
    "direction": ("This policy isolates ingress and leaves egress unchanged.", "Limit policyTypes to Ingress, or omit it and leave egress empty."),
    "sources": ("The union of ingress peers matches the required client group.", "Check every ingress rule and peer. Together they must allow the whole role=client group in study and no other source."),
    "ports": ("Every effective ingress rule permits only TCP port 8080.", "Check every effective rule: permit TCP 8080 and remove any broader or additional ports."),
}


def check_manifest(manifest, requirements):
    diagnostic = None
    try:
        if len(manifest) > 16384:
            raise ManifestError("Use a manifest of at most 16384 characters.")
        document = yaml.load(manifest, Loader=ManifestLoader)
        checks = evaluate(document)
    except ManifestError as exc:
        diagnostic = str(exc)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        diagnostic = f"YAML could not be read as one policy document{location}."
    except (ValueError, OverflowError):
        # SafeLoader can reject a timestamp or unusually long numeric scalar.
        diagnostic = "The YAML contains an invalid scalar value."
    feedback = []
    for requirement in requirements:
        identifier = requirement["id"]
        passed = diagnostic is None and checks[identifier]
        message = ("Fix the document diagnostic, then check this requirement again." if diagnostic
                   else FEEDBACK[identifier][0 if passed else 1])
        feedback.append({**requirement, "passed": passed, "message": message})
    return feedback, diagnostic
