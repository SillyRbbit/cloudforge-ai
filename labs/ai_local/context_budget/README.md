# What fits in the context?

An incoming engineer is late. A search has already retrieved the booth handoff log, the normal key transfer, and the exception for late relief. Which instructions will reach the answerer under an 80-word allowance?

From the repository root, compare the six fictional questions. Then inspect the handoff.

```sh
python3 -m labs.ai_local.context_budget --compare --budget 80
python3 -m labs.ai_local.context_budget --compare --budget 80 --case key-handoff
```

1. Predict which policy will preserve the exception. In the case trace, read the retrieved text first. Underline the words that establish who gets the key normally and where to put it when relief is late.
2. Start with 80 on paper. **Rank order** visits passages in the supplied retrieval order. **Shortest first** visits the same passages by ascending cost, breaking ties by original rank. Each policy includes a whole passage if it fits, deducts its cost only when included, and continues after a skip. Follow the remaining words down each trace. Which passage displaced the exception?
3. Change the budget. Find the **smallest positive budget** at which rank order preserves both key facts. Try a budget smaller than the first passage as well as one larger than 80. Explain why making room for the first passage can cause a previously included fact to disappear.
4. Inspect `--case carbon-copy` at 80 words. The engineer now needs the destination of a paper record. Which passage provides the only evidence? Use this and the handoff trace to explain how the two policies can tie across the suite but help different operators.

## Reading the evidence

The word budget is a teaching approximation. The cost is the number of whitespace-separated strings in the passage body (Python's `str.split()`). Punctuation attached to a word stays attached. The question, IDs, separators and report labels cost zero. Model tokenization and prompt overhead are outside this exercise.

The **retrieved facts** column credits a required fact when any reviewed supporting passage occurs in the supplied ranking. **Packed facts** applies the same rule to included passages. Each fact counts once per question, even when two passages establish it. The denominator is all required facts for the displayed questions. **Complete questions** counts questions with evidence for every required fact, divided by the number of displayed questions. Inspect `cue-log` for a fact that neither packer ever sees.

The fixed rankings in `questions.json` are inputs to both policies. You can audit each fact against `judgments.json` and the text in `passages.json`. These scores describe available evidence over synthetic runbooks. The lab runs offline and stops before generating an answer.
