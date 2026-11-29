# Follow a bounded agent workflow

The lab looks up a fictional recording booth and its assigned ticket. It compares a two-call budget with a three-call budget. All tool receipts are scripted in memory, and the evidence is synthetic.

## Run the exercise

1. **Predict.** The first lookup for B-17 fails transiently. Its retry returns a booth status and the ID of the assigned ticket. Predict which facts the workflow can confirm with each budget. Count the failed attempt before deciding.
2. **Compare both budgets from the repository root.**

   ```sh
   python3 -m labs.ai_local.agent_workflow --compare
   python3 -m labs.ai_local.agent_workflow --case retry
   ```

3. **Trace the receipts.** Find `retry-b2` and `retry-t1` in [scenarios.json](scenarios.json). Match the call numbers and receipts to the final claims. Explain why seeing the assigned ticket ID in a booth receipt establishes which ticket to look up.
4. **Explain the tradeoff.** Use your predicted and observed traces to account for the extra call and the added claim. Then try `--case retry-limit`. Explain why an available call slot leaves the third scripted receipt unused. Try `--case invalid-booth` to see what happens before the dependent lookup.

   ```sh
   python3 -m labs.ai_local.agent_workflow --compare --json
   ```

## Workflow rules

Both configurations follow the same steps and differ only in the total permitted calls. The fixed tools are `get_booth_status` and `get_ticket_status`. Each reads the next scripted receipt for that tool and record. A receipt identifies its record and has an outcome of `ok`, `transient`, `not_found`, or `failed`. An `ok` receipt must include a recognized status. An `ok` booth receipt must also contain a ticket ID of the form `T-NN`. The workflow checks the record ID, receipt ID, and required fields before using the result.

Every dispatch spends one call, including failures and malformed returns. A transient outcome allows one retry of that lookup if there is budget left. A second transient outcome stops at the retry limit. A terminal failure or invalid receipt stops at once. The ticket lookup first needs a valid booth receipt. After that point, exhaustion or a failed ticket lookup leaves the confirmed booth status available.

## Read the scores

The [expectations](expectations.json) are used after execution. Terminal traces and JSON include the ordered calls, remaining budget, stop reason, and references from claims to source receipts.

- **Complete answers** counts cases with both booth and ticket statuses backed by expected receipts, divided by all cases.
- **Supported claims** counts emitted statuses backed by matching successful receipts and the reference, divided by all emitted statuses. A partial answer can earn full credit on this measure.
- **Call counts match** counts cases whose actual dispatch count equals the expected count for that budget, divided by all cases. **Calls** shows the actual count.

Pooled scores add the numerators and denominators across cases. A zero denominator is displayed as **N/A** and represented by a zero count pair in JSON.
