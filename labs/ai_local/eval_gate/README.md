# Decide whether to release a candidate

A runbook assistant gets better at some questions after a ranking change. Its pooled grounded coverage rises from **3/6 to 4/6**. Predict whether you would ship the candidate if the same change breaks the answer to “What should I do to resume an interrupted recording?”

Run both demos from the repository root.

```sh
python3 -m labs.ai_local.eval_gate --demo
python3 -m labs.ai_local.eval_gate --demo passing
```

The first command intentionally returns exit 1. It shows the original checkpoint instruction and the candidate's shift-tally quote. The second fixture preserves the resume answer and has the same pooled gain. Use `--json` to inspect the counts and evidence behind each finding. Explain what you'd need to see from a new candidate before releasing it.

## Rules and exit codes

1. Pooled grounded coverage must stay level or improve. The gate sums supported required claims and all required claims across cases before comparing.
2. Grounded coverage must stay level or improve for each case with required claims.
3. On an unanswerable case where the baseline correctly abstained, the candidate must also abstain.

Coverage is a fraction of required claims supplied with a supporting citation. The gate compares exact fractions. A case with no required claims has `0/0` coverage and still participates in the abstention rule. Pooled coverage is `0/0 N/A` when the entire suite has no required claims. The coverage rules then have no scored coverage to compare.

| Exit | Meaning |
| --- | --- |
| 0 | Candidate passes all rules. |
| 1 | Valid report with at least one blocking finding. |
| 2 | Invalid input or comparison. |

## Use a saved comparison report

Export from a checkout with the runbook assistant available. Save the report at a path accessible from your gate checkout. [Runbook assistant walkthrough](https://github.com/SillyRbbit/cloudforge-ai/blob/704290c1f77eceec513ff2cfa16eabb8dca0a3db/labs/ai_local/runbook_assistant/README.md)

```sh
python3 -m labs.ai_local.runbook_assistant --compare --k 3 --json > runbook-evaluation.json
python3 -m labs.ai_local.eval_gate --report runbook-evaluation.json --baseline body-only --candidate title-weighted
```

The gate reads two configurations from one runbook report with a shared reference judgment for each unique case ID. Different configuration settings are allowed. Each selected configuration must have a result for every listed case. The gate checks the coverage and abstention counts against the extracts and reference labels. It validates the shape and totals of recall and citation precision counts. The supplied report stays unchanged.

Both demos use local synthetic data and work with Python's standard library. Their evidence is limited to the listed cases and supplied labels.
