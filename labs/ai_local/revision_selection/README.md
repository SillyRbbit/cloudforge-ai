# Which runbook applied to this incident?

Two engineers are reconstructing where a recording-booth key should have gone after a session. One incident occurred on June 30, 2025, and the other on July 1. They ask the same question and retrieve the same two passages. The sound-desk procedure ended on July 1, the day the wall-safe procedure began. Predict the correct instruction and citation for each engineer.

From the repository root, run this offline lab with Python 3.10 or later:

```sh
python3 -m labs.ai_local.revision_selection --compare
python3 -m labs.ai_local.revision_selection --compare --case key-eve
python3 -m labs.ai_local.revision_selection --compare --case key-change
```

Read the two candidate passages in each trace. For each incident, write down the revision that the latest-start policy selected, the first date it applied, and where it sends the engineer. Why would checking only that the quoted passage exists miss the historical error?

Next inspect `--compare --case cue-gap`. The console card was retired on April 10. Its replacement took effect on April 14. What evidence could an engineer cite on April 10?

## How to read the comparison

Each policy sees the same procedure-scoped candidates in the same order. **Latest start** quotes the candidate with the greatest effective start date. **Incident date** quotes the candidate whose interval contains the incident, or abstains when no candidate qualifies. A start date counts and an end date is the first excluded day. An open end covers subsequent dates. Overlapping revisions for one procedure invalidate the fixture.

- **Exact decisions** counts an exact instruction and revision ID, or a reviewed abstention, over all displayed cases.
- **Out-of-period citations** counts citations that were outside their effective interval on the incident date, over all emitted citations.
- **Correct abstentions** counts abstentions on cases where the review required abstention, over all such cases. A zero denominator displays as `N/A (0/0)`.

The passages in `revisions.json` and the retrieval results in `cases.json` are synthetic. You can audit each decision against the separate `expectations.json`. The lab quotes source text directly. Its scores measure revision selection with fixed candidates and recorded effective dates.
