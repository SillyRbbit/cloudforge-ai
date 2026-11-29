"""Run a bounded, deterministic workflow against read-only fixture tools."""
from copy import deepcopy
import re

BOOTH = "get_booth_status"
TICKET = "get_ticket_status"
STATUSES = {
    BOOTH: ("idle", "recording", "maintenance"),
    TICKET: ("queued", "review", "closed"),
}


def dispatch(responses, tool, record_id, attempt):
    """Return a fresh receipt for the specified simulated call and attempt."""
    scripted = responses[tool].get(record_id, [])
    return deepcopy(scripted[attempt - 1]) if attempt <= len(scripted) else None


def receipt_outcome(receipt, tool, record_id):
    if (not isinstance(receipt, dict) or receipt.get("record_id") != record_id
            or not isinstance(receipt.get("receipt_id"), str) or not receipt["receipt_id"]):
        return "invalid_receipt"

    outcome = receipt.get("outcome")
    if outcome in ("transient", "not_found", "failed"):
        return outcome
    if outcome != "ok" or receipt.get("status") not in STATUSES[tool]:
        return "invalid_receipt"
    if tool == BOOTH:
        ticket_id = receipt.get("ticket_id")
        if not isinstance(ticket_id, str) or re.fullmatch(r"T-[0-9]{2}", ticket_id) is None:
            return "invalid_receipt"
    return "ok"


def lookup(responses, tool, record_id, budget, calls):
    for attempt in (1, 2):
        if len(calls) >= budget:
            return None, "budget_exhausted"
        receipt = dispatch(responses, tool, record_id, attempt)
        outcome = receipt_outcome(receipt, tool, record_id)
        call = {
            "number": len(calls) + 1,
            "tool": tool,
            "record_id": record_id,
            "attempt": attempt,
            "outcome": outcome,
            "budget_remaining": budget - len(calls) - 1,
            "retry_reason": "The previous attempt returned a transient failure." if attempt == 2 else None,
            "receipt": receipt,
        }
        calls.append(call)
        if outcome == "ok":
            return call, None
        if outcome != "transient":
            return None, outcome
    return None, "retry_limit"


def claim(kind, call):
    receipt = call["receipt"]
    return {
        "kind": kind,
        "record_id": receipt["record_id"],
        "status": receipt["status"],
        "receipt_id": receipt["receipt_id"],
        "call_number": call["number"],
    }


def run(scenario, budget):
    if type(budget) is not int or budget < 0:
        raise ValueError("The budget must be a nonnegative integer.")
    calls, claims = [], []
    responses = scenario["responses"]
    tool, record_id = BOOTH, scenario["booth_id"]
    booth, stop_reason = lookup(responses, tool, record_id, budget, calls)
    if booth:
        claims.append(claim("booth", booth))
        tool, record_id = TICKET, booth["receipt"]["ticket_id"]
        ticket, stop_reason = lookup(responses, tool, record_id, budget, calls)
        if ticket:
            claims.append(claim("ticket", ticket))
    return {
        "budget": budget,
        "calls": calls,
        "claims": claims,
        "stop": {"reason": stop_reason or "completed", "tool": tool, "record_id": record_id},
    }
