"""Bounded, local evaluation of one NetworkPolicy; no Kubernetes client or shell."""

from dataclasses import dataclass
from itertools import product
import math

import yaml

from .manifest import (
    Constraint, ManifestError, ManifestLoader, dns_name, label_key, label_value,
    mapping, parse_selector, sequence,
)


REQUIREMENTS = ("resource", "target", "direction", "sources", "ports")
NAMESPACE_NAME = "kubernetes.io/metadata.name"


@dataclass(frozen=True)
class IngressTask:
    target_key: str
    target_value: str
    source_key: str
    source_value: str
    port: int


ORIGINAL = IngressTask("app", "api", "role", "client", 8080)
FOLLOWUP = IngressTask("component", "metrics", "caller", "collector", 9090)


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


def matches_constraints(selector, point):
    return all((condition.allowed is None or point.get(key) in condition.allowed)
               and point.get(key) not in condition.excluded for key, condition in selector.items())


def covers_required_sources(peers, task):
    """Prove equality of a union of selector conjunctions with the requested group."""
    if not peers:
        return False
    required = {("namespace", NAMESPACE_NAME): "study", ("pod", task.source_key): task.source_value}
    subsets = []
    for peer in peers:
        # A union cannot undo any extra permission granted by one of its members.
        if any(key not in peer or peer[key].possibilities() != {value} for key, value in required.items()):
            return False
        subsets.append({k: v for k, v in peer.items() if k not in required})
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
        if not any(matches_constraints(selector, point) for selector in subsets):
            return False
    return True

def parse_port(port):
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
    return protocol, number, end


def ingress_rules(ingress):
    for rule in sequence(ingress, "ingress"):
        mapping(rule, {"from", "ports"}, "an ingress rule")
        sources = sequence(rule.get("from", []), "ingress from")
        relations = [parse_peer(peer) for peer in sources] if sources else [{}]
        ports = sequence(rule.get("ports", []), "ingress ports")
        ranges = [parse_port(port) for port in ports]
        reachable = [peer for peer in relations if all(c.possibilities() != set() for c in peer.values())]
        yield reachable, ranges


@dataclass
class ParsedPolicy:
    named_network_policy: bool
    namespace: str | None
    destination_selector: dict
    policy_types: list
    has_egress_rules: bool
    ingress_rules: list


def parse_policy(document):
    """Validate the supported manifest fields once for grading or a concrete connection."""
    mapping(document, {"apiVersion", "kind", "metadata", "spec"}, "the NetworkPolicy")
    meta = mapping(document.get("metadata", {}), {"name", "namespace", "labels", "annotations"}, "metadata")
    for field_name in ("annotations", "labels"):
        values = meta.get(field_name, {})
        if not isinstance(values, dict) or not all(label_key(k) and isinstance(v, str) for k, v in values.items()):
            raise ManifestError("Use valid metadata label/annotation keys and text values.")
    if not all(label_value(value) for value in meta.get("labels", {}).values()):
        raise ManifestError("Use valid metadata label values.")
    named_policy = (document.get("apiVersion") == "networking.k8s.io/v1"
                    and document.get("kind") == "NetworkPolicy" and dns_name(meta.get("name")))
    spec = mapping(document.get("spec", {}), {"podSelector", "policyTypes", "ingress", "egress"}, "spec")
    selected = parse_selector(spec.get("podSelector", {}))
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
            parse_port(port)
    return ParsedPolicy(named_policy, meta.get("namespace"), selected, types, bool(egress),
                        list(ingress_rules(spec.get("ingress", []))))


def evaluate(document, task):
    policy = parse_policy(document)
    resource = policy.named_network_policy and policy.namespace == "study"
    selected = policy.destination_selector
    target = set(selected) == {task.target_key} and selected[task.target_key].possibilities() == {task.target_value}
    direction = policy.policy_types == ["Ingress"] if policy.policy_types else not policy.has_egress_rules
    peers, port_checks = [], []
    for reachable, ports in policy.ingress_rules:
        if reachable:
            peers.extend(reachable)
            port_checks.append(bool(ports) and all(port == ("TCP", task.port, task.port) for port in ports))
    source = covers_required_sources(peers, task)
    ports = bool(port_checks) and all(port_checks)
    return dict(zip(REQUIREMENTS, (resource, target, direction, source, ports), strict=True))


def messages(task):
    target = f"{task.target_key}={task.target_value}"
    source = f"{task.source_key}={task.source_value}"
    return {
        "resource": ("The resource type, policy name and namespace match.", "Use a named networking.k8s.io/v1 NetworkPolicy in namespace study."),
        "target": (f"The selector matches exactly the {target} destination group.", f"Select the entire {target} group and exclude other destination Pods."),
        "direction": ("This policy isolates ingress and leaves egress unchanged.", "Limit policyTypes to Ingress, or omit it and leave egress empty."),
        "sources": (f"The union of ingress peers matches the required {task.source_value} group.", f"Check every ingress rule and peer. Together they must allow the whole {source} group in study and no other source."),
        "ports": (f"Every effective ingress rule permits only TCP port {task.port}.", f"Check every effective rule: permit TCP {task.port} and remove any broader or additional ports."),
    }


def check_manifest(manifest, requirements, task=ORIGINAL):
    diagnostic = None
    try:
        if len(manifest) > 16384:
            raise ManifestError("Use a manifest of at most 16384 characters.")
        document = yaml.load(manifest, Loader=ManifestLoader)
        checks = evaluate(document, task)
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
    wording = messages(task)
    for requirement in requirements:
        identifier = requirement["id"]
        passed = diagnostic is None and checks[identifier]
        message = ("Fix the document diagnostic, then check this requirement again." if diagnostic
                   else wording[identifier][0 if passed else 1])
        feedback.append({**requirement, "passed": passed, "message": message})
    return feedback, diagnostic
