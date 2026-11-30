"""Integer-millisecond simulation of one FIFO inference worker."""
from dataclasses import dataclass


SETUP_MS = 4
BATCH_LIMIT = 4


@dataclass(frozen=True)
class Request:
    id: str
    arrival: int
    work: int


@dataclass(frozen=True)
class Batch:
    members: tuple
    start: int
    finish: int
    reason: str


def simulate(requests, window_ms=None):
    """None selects immediate single dispatch. Zero allows batching arrivals already waiting."""
    if window_ms is not None and (type(window_ms) is not int or window_ms < 0):
        raise ValueError("window must be a nonnegative integer")
    # Stable sorting preserves fixture order for simultaneous arrivals.
    queue = sorted(requests, key=lambda r: r.arrival)
    batches = []
    available = 0
    first = 0
    while first < len(queue):
        size = 1 if window_ms is None else BATCH_LIMIT
        candidates = queue[first:first + size]
        oldest = candidates[0].arrival
        if window_ms is None:
            eligible = oldest
            reason = "single request"
        else:
            deadline = oldest + window_ms
            if len(candidates) == BATCH_LIMIT and candidates[-1].arrival <= deadline:
                eligible = candidates[-1].arrival
                reason = "four waiting"
            else:
                eligible = deadline
                reason = "oldest deadline"

        start = max(available, eligible)
        members = tuple(r for r in candidates if r.arrival <= start)
        if start > eligible:
            reason += f" at {eligible} (worker busy until {start})"
        finish = start + SETUP_MS + max(r.work for r in members)
        batches.append(Batch(members, start, finish, reason))
        first += len(members)
        available = finish
    return batches
