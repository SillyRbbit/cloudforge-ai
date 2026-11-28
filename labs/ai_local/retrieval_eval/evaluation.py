"""Lexical retrieval and binary relevance metrics for the fictional archive."""
import json
from pathlib import Path
import re
from typing import NamedTuple


DATA = Path(__file__).resolve().parent


def records(path, fields):
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError(f"Expected a list of records in {path.name}")
    by_id = {}
    for row in rows:
        if not isinstance(row, dict) or any(not isinstance(row.get(f), str) or not row[f].strip()
                                            for f in ("id", *fields)):
            raise ValueError(f"Missing or empty record fields in {path.name}")
        key = row["id"]
        if key in by_id:
            raise ValueError(f"Duplicate ID {key} in {path.name}")
        by_id[key] = row
    return by_id


def load(directory=DATA):
    passages = records(directory / "passages.json", ("title", "body"))
    queries = records(directory / "queries.json", ("text",))
    judgments = json.loads((directory / "judgments.json").read_text(encoding="utf-8"))
    if not queries or not isinstance(judgments, dict) or queries.keys() != judgments.keys():
        raise ValueError("Each query needs a corresponding set of judgments")
    for key, relevant in judgments.items():
        if not isinstance(relevant, dict) or not relevant:
            raise ValueError(f"Query {key} needs at least one relevant passage")
        if any(not isinstance(reason, str) or not reason.strip() for reason in relevant.values()):
            raise ValueError(f"Missing judgment rationale for query {key}")
        missing = relevant.keys() - passages.keys()
        if missing:
            raise ValueError(f"Query {key} references missing passages: {', '.join(sorted(missing))}")
    return passages, queries, judgments


def tokens(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


class Hit(NamedTuple):
    id: str
    score: int
    body_terms: list
    title_terms: list


def rank(query, passages, title_weight=0):
    if title_weight < 0:
        raise ValueError("Title weight must be nonnegative")
    terms = tokens(query)
    hits = []
    for key, passage in passages.items():
        body = sorted(terms & tokens(passage["body"]))
        title = sorted(terms & tokens(passage["title"]))
        score = len(body) + title_weight * len(title)
        if score:
            hits.append(Hit(key, score, body, title))
    return sorted(hits, key=lambda hit: (-hit.score, hit.id))


def metrics(hits, relevant, k):
    if k < 1 or not relevant:
        raise ValueError("Metrics require positive k and at least one relevant passage")
    ranks = [i for i, hit in enumerate(hits[:k], start=1) if hit.id in relevant]
    return len(ranks) / len(relevant), 1 / ranks[0] if ranks else 0.0
