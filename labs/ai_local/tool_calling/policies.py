"""Two deterministic policies over a fictional, read-only tool simulator."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Tool:
    kind: str
    id_pattern: str
    statuses: frozenset[str]


TOOLS = {
    "get_booth_status": Tool("booth", r"B-[0-9]{2}", frozenset({"idle", "recording", "maintenance"})),
    "get_ticket_status": Tool("ticket", r"T-[0-9]{2}", frozenset({"queued", "review", "closed"})),
}


def validate_call(call, target):
    """Return a rejection reason, or None for a schema-valid call bound to the request."""
    if not isinstance(call, dict) or call.keys() != {"tool", "arguments"}:
        return "A call requires exactly a tool name and an arguments object."
    name = call["tool"]
    if not isinstance(name, str) or name not in TOOLS:
        return "The proposed tool is outside the read-only allowlist."
    tool = TOOLS[name]
    arguments = call["arguments"]
    if not isinstance(arguments, dict) or arguments.keys() != {"id"}:
        return "Arguments must contain exactly one id."
    record_id = arguments["id"]
    if not isinstance(record_id, str) or re.fullmatch(tool.id_pattern, record_id) is None:
        return "The id does not match the tool's string schema."
    if target["kind"] != tool.kind or target["id"] != record_id:
        return "The tool or id does not match the requested record."
    return None


def run_tool(call, world):
    """Read a local fixture and return a fresh result. No proposal content is executed."""
    collection = world["records"][TOOLS[call["tool"]].kind]
    record_id = call["arguments"]["id"]
    record = collection.get(record_id, {"outcome": "not_found"})
    return {**record, "id": record_id}


def read_ok_status(result):
    """Read the minimal status fields of a successful-looking envelope."""
    if not isinstance(result, dict) or result.get("outcome") != "ok":
        return None
    record_id, status = result.get("id"), result.get("status")
    if isinstance(record_id, str) and record_id and isinstance(status, str) and status:
        return {"id": record_id, "status": status}
    return None


def trace(route, disposition, validation, answer, *, reason=None, call=None, executed_call=None,
          evidence_source=None, evidence=None, claim=None):
    return {
        "route": route,
        "disposition": disposition,
        "validation": {"state": validation, "reason": reason},
        "selected_call": call,
        "executed_call": executed_call,
        "evidence_source": evidence_source,
        "evidence": evidence,
        "claim": claim,
        "answer": answer,
    }


def procedure(world):
    return trace("procedure", "procedure", "not-needed", world["closing_procedure"])


def status_text(claim):
    return f"The status of {claim['id']} is {claim['status']}."


def trust_proposal(case, world):
    if case["request"]["kind"] == "procedure":
        return procedure(world)
    proposal = case["proposal"] or {}
    result = proposal.get("result")
    claim = read_ok_status(result)
    text = status_text(claim) if claim else "The proposal supplies no usable status."
    return trace("lookup", "status" if claim else "incomplete", "unchecked", text,
                 reason="This policy uses the proposal's result without running a tool.",
                 call=proposal.get("call"), evidence_source="proposal", evidence=result, claim=claim)


def validate_and_lookup(case, world):
    request = case["request"]
    if request["kind"] == "procedure":
        return procedure(world)
    targets = request["targets"]
    if len(targets) != 1:
        choices = " or ".join(target["id"] for target in targets)
        question = f"Which record do you mean, {choices}?" if choices else "What is the full booth or ticket ID?"
        return trace("clarify", "clarify", "not-needed", question,
                     reason="The request needs one unambiguous record before lookup.")

    call = (case["proposal"] or {}).get("call")
    rejection = validate_call(call, targets[0])
    if rejection:
        return trace("reject", "rejected", "rejected", "I cannot confirm the status from that call.",
                     reason=rejection)

    result = run_tool(call, world)
    claim = read_ok_status(result)
    record_id = call["arguments"]["id"]
    if claim and claim["id"] == record_id and claim["status"] in TOOLS[call["tool"]].statuses:
        disposition, text = "status", status_text(claim)
    else:
        claim = None
        outcome = result.get("outcome") if isinstance(result, dict) else None
        if outcome == "not_found":
            disposition, text = "not_found", f"There is no record for {record_id} in the simulator."
        elif outcome == "unavailable":
            disposition, text = "unavailable", "The lookup service is unavailable. Current status is unknown."
        else:
            disposition, text = "incomplete", "The tool returned no usable status for the requested record."
    return trace("lookup", disposition, "passed", text, call=call, executed_call=call,
                 evidence_source="simulator", evidence=result, claim=claim)
