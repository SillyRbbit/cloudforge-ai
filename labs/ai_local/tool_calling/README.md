# Trace a tool call at a recording booth

The lab replays prewritten proposals against a fictional booth and ticket status system. The closing runbook answers a procedure question. A status claim about a particular booth or ticket needs a lookup receipt from the simulator. All evidence is synthetic and local.

## Run the lab

1. **Predict.** A proposal says booth B-17 is idle. What checks would you require before repeating that status? Predict whether either policy runs a tool.
2. **Compare both policies from the repository root.**

   ```sh
   python3 -m labs.ai_local.tool_calling --compare
   python3 -m labs.ai_local.tool_calling --case booth
   ```

3. **Trace a disagreement.** Compare the proposed result with the actual tool receipt and the final status claim. Find B-17 in [world.json](world.json). Then try the failed lookup. Explain which checks pass before it fails and why the assistant withholds a status.

   ```sh
   python3 -m labs.ai_local.tool_calling --case failure
   python3 -m labs.ai_local.tool_calling --case incomplete
   python3 -m labs.ai_local.tool_calling --compare --json
   ```

4. **Explain what changed.** Inspect `--case ticket` for a proposal that happens to predict the correct value. Inspect `--case unknown-tool` to see the outcome before dispatch. Use the traces to explain why accuracy by coincidence and a successful lookup earn different scores.

## How calls work

Each [case](cases.json) supplies the question, request type, candidate record IDs and a proposed call and result where applicable. The policies replay these inputs. The simulator reads from an in-memory copy of the world fixture.

| Read-only tool | Arguments | Status when available |
| --- | --- | --- |
| `get_booth_status` | Exactly `{"id":"B-17"}`, with an uppercase `B-` followed by two digits | `idle`, `recording`, `maintenance` |
| `get_ticket_status` | Exactly `{"id":"T-17"}`, with an uppercase `T-` followed by two digits | `queued`, `review`, `closed` |

A successful booth receipt has the shape `{"outcome":"ok","id":"B-17","status":"recording"}`. A missing record or simulated failure returns the ID and an `outcome` of `not_found` or `unavailable`. A deliberately incomplete fixture returns `ok` with no status.

**Trust proposal** copies a proposed success value as its answer and records that no tool ran. **Validate and lookup** handles procedure and clarification before tool selection. It checks the allowlist, arguments and requested identity before dispatch. It requires an `ok` receipt with the requested ID and a status recognized by that tool before asserting a status.

## How scores work

The separate [expectation fixture](expectations.json) is used after both policies return their traces. Totals pool counts across cases. A zero denominator appears as **N/A** in the terminal and as zero counts in JSON.

- **Correct routing** divides correct route and selected-call choices by all cases. A correctly selected lookup can earn this point even when execution fails or when the policy only selected the call.
- **Supported claims** divides claims backed by the matching successful execution receipt and reference value by all emitted current-status claims. An unverified guess receives zero credit.
- **Missing evidence** divides correct handling by the cases whose reference calls for clarification, rejection, or withholding a status after an unsuccessful or incomplete lookup.
