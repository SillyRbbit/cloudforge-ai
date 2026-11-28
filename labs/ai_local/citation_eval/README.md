# Can the booth operator trust the citations?

A reel booth has six short runbooks. Two candidate answers, A and B, respond to each question using those runbooks. Start in the repository root. The lab runs offline with Python’s standard library.

**Predict.** A handoff question asks what to do with both the reel and its ticket. A says to seal the reel and cites the packing runbook. B gives the same packing instruction and adds the ticket-filing step with its own citation. Which scores should tie? Which should differ?

```sh
python3 -m labs.ai_local.citation_eval --compare
python3 -m labs.ai_local.citation_eval --case handoff
```

**Audit.** Read the passage next to each judgment. For a different failure, inspect `--case appeal`. Both candidates give exactly the same instruction. Which citation actually supports it? Then inspect `--case expiry` and `--case count`. Look up the requested time in the cited or supporting text. Why does abstaining succeed in one case and fail in the other?

| Measure | How to count |
| --- | --- |
| Citation precision | Divide supported claim–passage pairs by all emitted pairs. Count a repeated pair once. Two different claims citing the same passage count separately. |
| Grounded coverage | Divide required claims supplied with at least one supporting citation by all required claims. Each required claim counts once. Unanswerable questions contribute zero to both counts. |
| Abstention accuracy | Divide correct answer-or-abstain decisions by the number of questions. A question is answerable when its required-claim list is nonempty. An answer can earn this point even when its citations fail. |

Suite totals pool the counts before dividing. A zero denominator displays as `0/0 N/A`. Abstaining on an answerable question misses every required claim. A known passage cited for the wrong claim counts against precision. An unknown passage ID produces a fixture error.

**Change one citation.** In the lamp case, B cites both the outage procedure and the completed-ticket procedure for the same instruction. Predict what happens if the second citation is replaced by a repeat of the first. Run the original and edited responses side by side in your terminal history.

```sh
python3 -m labs.ai_local.citation_eval --case lamp
edit_dir=$(mktemp -d)
cp labs/ai_local/citation_eval/cases/lamp.json "$edit_dir/lamp.json"
python3 - "$edit_dir/lamp.json" <<'PY'
import json
from pathlib import Path
import sys

path = Path(sys.argv[1])
case = json.loads(path.read_text())
case["B"]["claims"]["flag"][1] = "R4"
path.write_text(json.dumps(case, indent=2) + "\n")
PY
python3 -m labs.ai_local.citation_eval --case lamp --responses "$edit_dir/lamp.json"
```

Explain which numerator or denominator moved, which metrics stayed the same, and why. Add `--compare` to the last command to see the edit’s effect on the suite totals. The override applies to the named case for that invocation.

**Evidence.** These are fixed synthetic answers. Each case’s claim IDs refer to exact wording in [questions.json](questions.json). The readable [reference judgments](judgments.json) give required claims, supporting passage IDs and rationales grounded in the [runbooks](passages.json). The scorer looks up these supplied labels. Evaluating new prose requires mapping it to reviewed claims and judging the evidence first.
