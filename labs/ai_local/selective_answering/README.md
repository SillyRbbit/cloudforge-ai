# When should the booth assistant answer?

An engineer about to return a rental unit needs the right bay. A proposed answer has a score of 95. Another engineer asks for the visitor map and gets a proposed answer with a score of 12. Predict which proposal the assistant will emit, and which will actually be correct.

From the repository root, look only at the development cases first:

```sh
python3 -m labs.ai_local.selective_answering --compare --development-only
```

**Pick a cutoff.** Maximize how many questions get an answer while allowing at most one wrong answer per five emitted. The sweep considers every integer from 0 through 100. A case is answered when its score equals or exceeds the cutoff, so tied scores move together. Consecutive cutoffs with identical counts share a table row. The automatic rule requires at least one answer, compares the error fraction exactly and picks the lowest cutoff among equal-coverage qualifying choices. If none qualifies, it reports the tuned policy as unavailable.

**Freeze your choice before opening the test results.** Run the comparison, or add a third row for your own choice using `--threshold N`. For example:

```sh
python3 -m labs.ai_local.selective_answering --compare
python3 -m labs.ai_local.selective_answering --compare --threshold 83
```

Coverage counts answered questions over all questions. Selective error counts wrong answers over answered questions. When a policy answers zero questions, its selective error is N/A (0/0). Count the held-out answers and errors yourself. Did the development target hold? What happens to the denominator when a correct answer is withheld?

**Inspect the two predictions.** Find the line in the handover that supersedes the printed bay and the line that locates the map. Use `--case loan-stand` for an error the cutoff prevented. Inspection adds detail to the full comparison, so selecting a case does not change the fitted threshold or the denominators.

```sh
python3 -m labs.ai_local.selective_answering --compare --case foldback-return
python3 -m labs.ai_local.selective_answering --compare --case booth-map
```

Each split has its own fictional cases and separate reviewed labels and rationales. Scores are hand-authored synthetic ranking signals. All results come from replaying fixed proposals. A fresh evaluation of a cutoff chosen after inspecting the test outcomes would require another held-out set.
