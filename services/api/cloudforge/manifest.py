"""Shared, bounded YAML parsing and Kubernetes label-selector semantics."""

from dataclasses import dataclass, field
import re

import yaml
from yaml.events import AliasEvent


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
