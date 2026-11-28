"""Score labeled claim IDs against the fictional booth runbooks."""
import json
from pathlib import Path
from typing import NamedTuple


DATA = Path(__file__).resolve().parent
CANDIDATES = ("A", "B")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class Score(NamedTuple):
    precision: tuple
    coverage: tuple
    abstention: tuple


def pool(scores):
    def pooled_count(counts):
        numerators, denominators = zip(*counts)
        return sum(numerators), sum(denominators)

    return Score(*(pooled_count(counts) for counts in zip(*scores)))


def validate_response(response, claims, passages):
    if not isinstance(response, dict):
        raise ValueError("expected a response object")
    if set(response) == {"abstain"} and response["abstain"] is True:
        return
    if set(response) != {"claims"} or not isinstance(response["claims"], dict):
        raise ValueError("use either claims or an explicit abstention")
    for claim, citations in response["claims"].items():
        if claim not in claims:
            raise ValueError(f"unknown claim ID {claim}")
        if not isinstance(citations, list):
            raise ValueError(f"citations for {claim} must be a list")
        for passage in citations:
            if not isinstance(passage, str) or passage not in passages:
                raise ValueError(f"unknown passage ID {passage} for {claim}")


def load_case(key, question, judgment, passages, path):
    fixture = read(path)
    if set(fixture) != {"id", *CANDIDATES} or fixture["id"] != key:
        raise ValueError(f"expected case {key} with candidates A and B")
    claims = question["claims"]
    required = judgment["required"]
    support = judgment["support"]
    if (not isinstance(required, list) or len(set(required)) != len(required)
            or set(support) != set(claims) or not set(required) <= set(claims)):
        raise ValueError(f"inconsistent judgment for {key}")
    for claim, sources in support.items():
        if not isinstance(sources, dict) or (claim in required and not sources):
            raise ValueError(f"invalid support for {claim}")
        for passage, rationale in sources.items():
            if passage not in passages or not isinstance(rationale, str) or not rationale.strip():
                raise ValueError(f"invalid judgment for {claim} and {passage}")
    for candidate in CANDIDATES:
        validate_response(fixture[candidate], claims, passages)
    return fixture


def score(response, judgment):
    claims = response.get("claims", {})
    pairs = {(claim, passage) for claim, citations in claims.items() for passage in citations}
    supported = {(claim, passage) for claim, passage in pairs if passage in judgment["support"][claim]}
    required = set(judgment["required"])
    covered = required.intersection(claim for claim, _ in supported)
    correct_decision = ("claims" in response) == bool(required)
    return Score((len(supported), len(pairs)), (len(covered), len(required)), (int(correct_decision), 1))
