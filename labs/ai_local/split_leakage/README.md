# Did the router already see this incident?

A booth operator and a technician can file two tickets about the same flickering lamp. Each ticket receives a unique note ID. If one ticket goes into the labeled reference set and the other becomes a test question, will checking for duplicate note IDs catch the leak?

From the repository root, compare the two reference sets on six fixed test notes:

```sh
python3 -m labs.ai_local.split_leakage --compare
python3 -m labs.ai_local.split_leakage --compare --case N01
```

1. Predict the result of checking the note IDs alone. Inspect `splits.json` for the two swaps, then look up those IDs in `notes.json`. Which IDs differ even though the incident is the same?
2. For N01, underline the words it shares with N11 and with N31. Divide the shared word count by the number of distinct words across each pair. Which neighbor wins when both are available? Which one remains after the swap? Check the team attached to each winner in `teams.json`.
3. Compare N01 with N03, whose routing stays correct, and N06, where neither reference set supplies a matching word. Which split better represents a desk receiving a genuinely new incident? How would your answer change if the desk were routing follow-ups on known incidents?

## What is held fixed?

Both runs use the same test IDs and texts, the same five shared reference notes, and the same classifier. Each of the two swaps replaces a paraphrase with an independent incident assigned to the same team. Both pools contain two Audio, three Booth hardware, and two Session software references. Team assignments are fictional reviewed dispositions. An incoming note can describe a symptom without stating the team that handled it.

Each note becomes a set of lowercase ASCII letter/digit sequences (pattern `[a-z0-9]+` after lowercasing). Punctuation separates words, repeated words count once, and inflected forms stay distinct. Among references with positive word-set Jaccard similarity, the largest exact fraction wins. Equal fractions go to the lexicographically smallest reference note ID. If all intersections are empty, the classifier abstains.

The incident audit counts distinct test incidents represented in the reference pool. Accuracy counts matching team predictions over **all six test notes**, including abstentions in the denominator. These scores describe this synthetic corpus and the chosen replacements. A deployment estimate would need representative incident groups and a larger held-out sample.
