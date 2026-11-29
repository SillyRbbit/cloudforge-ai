"""Select whole passages, independently of evaluation labels."""
from dataclasses import dataclass


RANK_ORDER = "Rank order"
SHORTEST_FIRST = "Shortest first"
POLICIES = (RANK_ORDER, SHORTEST_FIRST)


@dataclass(frozen=True)
class Decision:
    rank: int
    passage_id: str
    cost: int
    included: bool
    remaining: int


def pack(passages, ranking, budget, policy):
    """Return every decision in scan order, retaining the original 1-based rank."""
    if type(budget) is not int or budget < 1:
        raise ValueError("budget must be a positive integer")
    candidates = []
    for rank, passage_id in enumerate(ranking, start=1):
        if passage_id not in passages:
            raise ValueError(f"unknown ranked passage: {passage_id}")
        candidates.append((rank, passage_id, len(passages[passage_id].split())))
    if policy == SHORTEST_FIRST:
        candidates.sort(key=lambda row: (row[2], row[0]))
    elif policy != RANK_ORDER:
        raise ValueError(f"unknown packing policy: {policy}")

    remaining = budget
    trace = []
    for rank, passage_id, cost in candidates:
        included = cost <= remaining
        if included:
            remaining -= cost
        trace.append(Decision(rank, passage_id, cost, included, remaining))
    return trace
