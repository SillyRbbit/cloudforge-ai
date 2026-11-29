"""The ticket contract and its three independent scoring questions."""
from __future__ import annotations
from dataclasses import dataclass
import json
import re


FIELDS = {
    "booth_id": {"type": ["string", "null"], "pattern": "^B-[0-9]{2}$"},
    "symptom": {"enum": ["hum", "silence", "clicks", None]},
    "ticket_id": {"type": ["string", "null"], "pattern": "^T-[0-9]{3}$"},
}
SCHEMA = {
    "type": "object",
    "properties": FIELDS,
    "required": list(FIELDS),
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Observation:
    raw: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class Score:
    parsed: bool
    compliant: bool
    exact: bool
    detail: str
    values: dict | None = None


def schema_errors(ticket):
    if not isinstance(ticket, dict):
        return ["expected a ticket object"]
    errors = []
    for key in ticket.keys() - FIELDS.keys():
        errors.append(f"unexpected key {ascii(key)}")
    for key, rule in FIELDS.items():
        if key not in ticket:
            errors.append(f"missing {key}")
            continue
        value = ticket[key]
        if "enum" in rule:
            if value not in rule["enum"]:
                errors.append(f"{key} is outside the allowed categories")
        elif value is not None and (
            not isinstance(value, str) or not re.fullmatch(rule["pattern"], value)
        ):
            errors.append(f"{key} must match {rule['pattern']} or be null")
    return sorted(errors)


def evaluate(observation, expected):
    if observation.error is not None:
        return Score(False, False, False, f"runtime failure: {observation.error}")
    duplicates = []

    def unique_names(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                duplicates.append(key)
            obj[key] = value
        return obj

    def reject_constant(token):
        raise ValueError(f"{token} is outside JSON")

    try:
        ticket = json.loads(observation.raw, object_pairs_hook=unique_names, parse_constant=reject_constant)
    except (ValueError, RecursionError) as exc:
        return Score(False, False, False, f"invalid JSON: {exc}")
    if duplicates:
        names = ", ".join(ascii(name) for name in sorted(set(duplicates)))
        return Score(True, False, False, f"duplicate JSON keys: {names}")
    values = ticket if isinstance(ticket, dict) else None
    errors = schema_errors(ticket)
    if errors:
        return Score(True, False, False, ", ".join(errors), values)
    exact = ticket == expected
    return Score(True, True, exact, "exact ticket" if exact else "field mismatch", values)
