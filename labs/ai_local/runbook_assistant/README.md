# Trace an offline runbook answer

You maintain a fictional recording booth. The assistant retrieves runbook passages, quotes qualifying sentences, and cites their sources. Compare two configurations, then explain why a passage that looks like a good search result can produce the wrong answer.

## Run the experiment

1. **Predict.** Read the first two entries in [passages.json](passages.json). For “What should I do to resume an interrupted recording?”, predict which passage wins on body matches and which wins when titles carry weight.
2. **Run the baseline and comparison from the repository root.**

   ```sh
   python3 -m labs.ai_local.runbook_assistant --config body-only --case resume --k 3
   python3 -m labs.ai_local.runbook_assistant --compare --k 3
   python3 -m labs.ai_local.runbook_assistant --case resume --k 3
   ```

3. **Change only the title weight.** Keep `k` and the sentence threshold fixed. Predict the two scores for `resume` at weight 1, then try it. Compare `resume` with `label` or `tone` to find one gain and one tradeoff.

   ```sh
   python3 -m labs.ai_local.runbook_assistant --case resume --k 3 --title-weight 1
   python3 -m labs.ai_local.runbook_assistant --case label --k 3
   python3 -m labs.ai_local.runbook_assistant --compare --k 3 --json > runbook-evaluation.json
   ```

4. **Write a short portfolio note.** Include the command, title weights, the two ranked passage IDs and one quoted sentence from each configuration. Explain which citation earned credit, why, and how the per-question results differ from the pooled result. Save the JSON report alongside your note. For a closer look at the limits, inspect `--case alarm`, `--case disposal`, and `--case retention`.

## How the pipeline works

The lab uses only Python's standard library. It lowercases words, extracts distinct ASCII letter and digit runs, and drops a fixed [set of common query words](pipeline.py). Each distinct query term found in the body earns one point. Each found in the title earns the title weight. A term in both earns both contributions. Positive scores sort from highest to lowest, then by ascending passage ID. Both configurations use the top `k` results.

A sentence qualifies when its own text matches at least two distinct query terms. The assistant selects the highest-ranked passage with a qualifying sentence and quotes all qualifying sentences from that passage in source order. It abstains if the top `k` contain no qualifying sentence. This lexical threshold measures word overlap. The `retention` case shows that a sentence can meet the threshold and still fail to answer the question.

## How to read the scores

The separate [reference judgments](judgments.json) label relevant passages, required sentences and exactly which citations support each question. The labels are consulted after extraction. Each stable sentence ID identifies the passage and its sentence number.

| Score | Numerator and denominator |
| --- | --- |
| Recall@k | Judged relevant passages in the top `k` divided by all judged relevant passages for the question. |
| Citation precision | Supported emitted sentence–passage pairs divided by all emitted pairs. A quote from a real passage can still fail the question's support judgment. |
| Grounded coverage | Required sentences supplied with a supporting citation divided by all required sentences. The one-passage rule can miss a required step even when retrieval found both passages. |
| Answer decision | A correct answer-or-abstain decision divided by one per question. Answering an answerable question earns this point even if the answer's citations fail. |

Totals pool the numerators and denominators across questions. A zero denominator displays as **N/A** and is represented by the zero count pair in JSON. The JSON contains the configuration, rankings, selected citations, judgments, counts and any decreases between defined case scores. The evidence is deterministic extractive QA over synthetic data.
