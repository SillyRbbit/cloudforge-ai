"""Bounded, local evaluation of one NetworkPolicy; no Kubernetes client or shell."""

from itertools import product
import math
import re
from dataclasses import dataclass, field

import yaml
from yaml.events import AliasEvent


REQUIREMENTS = ("resource", "target", "direction", "sources", "ports")
DNS_PART = re.compile(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?")
LABEL_PART = re.compile(r"[A-Za-z0-9](?:[-_.A-Za-z0-9]*[A-Za-z0-9])?")


class ManifestError(ValueError):
    """A learner-facing diagnostic without raw submitted data."""


class ManifestLoader(yaml.SafeLoader):
    """Reject ambiguous documents before constructing potentially nested objects."""

    depth = 0
    nodes = 0

    def compose_node(self, parent, index):
        event = self.peek_event()
        if isinstance(event, AliasEvent) or event.anchor or event.tag:
            raise ManifestError("Use plain YAML without anchors, aliases or explicit tags.")
        self.nodes += 1
        self.depth += 1
        if self.depth > 32 or self.nodes > 700:
            raise ManifestError("The manifest exceeds the checker's nesting or node limit.")
        try:
            return super().compose_node(parent, index)
        finally:
            self.depth -= 1

    def construct_mapping(self, node, deep=False):
        names = set()
        for key, _ in node.value:
            if key.tag != "tag:yaml.org,2002:str" or key.value in names:
                raise ManifestError("Use unique text keys without YAML merges.")
            names.add(key.value)
        return super().construct_mapping(node, deep)


def mapping(value, allowed, path):
    if not isinstance(value, dict) or set(value) - allowed:
        raise ManifestError(f"Check the mapping and supported fields under {path}.")
    return value


def sequence(value, path):
    if not isinstance(value, list):
        raise ManifestError(f"Use a list for {path}.")
    return value


def dns_name(value):
    return isinstance(value, str) and 0 < len(value) <= 253 and all(
        DNS_PART.fullmatch(part) for part in value.split(".")
    )


def label_key(key):
    if not isinstance(key, str):
        return False
    prefix, separator, name = key.rpartition("/")
    return (not separator or dns_name(prefix)) and len(name) <= 63 and bool(LABEL_PART.fullmatch(name))


def label_value(value):
    return isinstance(value, str) and len(value) <= 63 and (not value or LABEL_PART.fullmatch(value))


@dataclass
class Constraint:
    # None inside a finite set represents a missing label; allowed=None is the universe.
    allowed: set | None = None
    excluded: set = field(default_factory=set)

    def include(self, values):
        self.allowed = set(values) if self.allowed is None else self.allowed.intersection(values)

    def possibilities(self):
        return self.allowed - self.excluded if self.allowed is not None else None


def parse_selector(selector):
    """Normalize Kubernetes label expressions to independent constraints on each key."""
    selector = mapping(selector, {"matchLabels", "matchExpressions"}, "a label selector")
    constraints = {}
    labels = selector.get("matchLabels", {})
    if not isinstance(labels, dict):
        raise ManifestError("matchLabels must map label names to text values.")
    for label, expected in labels.items():
        if not label_key(label) or not label_value(expected):
            raise ManifestError("Use valid string label names and values in matchLabels.")
        constraints.setdefault(label, Constraint()).include([expected])
    for expression in sequence(selector.get("matchExpressions", []), "matchExpressions"):
        mapping(expression, {"key", "operator", "values"}, "a selector expression")
        label, operator = expression.get("key"), expression.get("operator")
        values = sequence(expression.get("values", []), "expression values")
        if not label_key(label) or not all(label_value(v) for v in values):
            raise ManifestError("Check the label key and text values in matchExpressions.")
        condition = constraints.setdefault(label, Constraint())
        if operator == "In" and values:
            condition.include(values)
        elif operator == "NotIn" and values:
            condition.excluded.update(values)
        elif operator == "Exists" and not values:
            condition.excluded.add(None)
        elif operator == "DoesNotExist" and not values:
            condition.include([None])
        else:
            raise ManifestError("Check the selector operator and its required values.")
    return constraints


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
