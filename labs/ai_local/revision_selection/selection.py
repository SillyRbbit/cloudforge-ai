"""Select a source passage using only its revision metadata and the incident date."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from itertools import pairwise


def calendar_date(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except (ValueError, TypeError):
        pass
    raise ValueError(f"expected a calendar date in YYYY-MM-DD form, got {value!r}")


@dataclass(frozen=True)
class Revision:
    citation: str
    procedure: str
    start: date
    end: date | None
    instruction: str

    def applies(self, incident):
        return self.start <= incident and (self.end is None or incident < self.end)


def catalog(records):
    revisions = {}
    by_procedure = {}
    for citation, row in records.items():
        start = calendar_date(row["start"])
        end = None if row["end"] is None else calendar_date(row["end"])
        if end is not None and end <= start:
            raise ValueError(f"{citation}: end must follow start")
        revision = Revision(citation, row["procedure"], start, end, row["instruction"])
        revisions[citation] = revision
        by_procedure.setdefault(revision.procedure, []).append(revision)
    for procedure, group in by_procedure.items():
        for prior, following in pairwise(sorted(group, key=lambda rev: rev.start)):
            if prior.end is None or following.start < prior.end:
                raise ValueError(f"{procedure}: overlapping revisions {prior.citation} and {following.citation}")
    return revisions


def candidates_for(case, revisions):
    ids = case["candidates"]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("expected a nonempty list of distinct candidate revisions")
    candidates = []
    for citation in ids:
        if citation not in revisions:
            raise ValueError(f"unknown candidate {citation}")
        revision = revisions[citation]
        if revision.procedure != case["procedure"]:
            raise ValueError(f"{citation} belongs to {revision.procedure}, outside {case['procedure']}")
        candidates.append(revision)
    return candidates


def latest_start(candidates, incident):
    return max(candidates, key=lambda revision: revision.start)


def effective_on_date(candidates, incident):
    return next((rev for rev in candidates if rev.applies(incident)), None)
