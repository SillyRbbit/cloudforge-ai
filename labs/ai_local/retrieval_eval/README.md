# Which runbook should a learner see first?

Compare two search rankings across 11 fictional archive runbooks and six queries. This is local lexical retrieval over synthetic data. All commands run from the repository root with Python's standard library.

1. **Predict.** For “resume interrupted scan,” which passage would you open first? P01, “Interrupted scan totals,” counts paused jobs for the shift report. P02, “The blue divider,” describes how to find the last saved frame and continue the batch. Predict which passage a title boost will favor.
2. **Run the experiment.** Compare the top three results, then narrow the cutoff to the first result. Look for a negative delta on a query even when the mean rises.

   ```sh
   python3 -m labs.ai_local.retrieval_eval --compare --k 3
   python3 -m labs.ai_local.retrieval_eval --compare --k 1
   ```

3. **Inspect a ranking.** The query selector takes an ID from the comparison table. It shows matching words, scores, the cutoff and the human judgment for each retrieved passage.

   ```sh
   python3 -m labs.ai_local.retrieval_eval --query resume --k 3
   ```

4. **Change one parameter.** The default title weight is 2. Predict the scores at weight 1, then at weight 0. Check a query where title weighting helped, such as `label`. Explain which weight you would choose if the operator usually opens only the first result. Cite one gain and one loss.

   ```sh
   python3 -m labs.ai_local.retrieval_eval --query resume --k 1 --title-weight 1
   python3 -m labs.ai_local.retrieval_eval --query resume --k 1 --title-weight 0
   python3 -m labs.ai_local.retrieval_eval --query label --k 1
   ```

## How to check the numbers

The rankers lowercase each field and extract distinct runs of ASCII letters and digits (`[a-z0-9]+`). They keep common words and use exact matches. Each distinct query term found in the body adds one point. Each found in the title adds the chosen nonnegative integer weight, including when the same term also occurs in the body. The baseline sets the weight to zero. Passages with positive scores sort by descending score, then ascending passage ID.

For each query, **Recall@k** divides the number of relevant passages in the first k results by the total number judged relevant for that query. For `collision`, retrieving one of its two relevant passages gives recall ½. **RR@k** is one divided by the first relevant rank, counting from 1. It is zero if the first relevant passage falls below k or the search finds none. A shorter result list needs no padding. Mean Recall@k and MRR@k average the respective per-query scores, giving each of the six queries equal weight.

You can audit the inputs in [passages.json](passages.json), [queries.json](queries.json) and [judgments.json](judgments.json). The judgments give a reason for every relevant ID. Unlisted IDs count as nonrelevant for that query. Scoring uses only the query and passage text.

<details>
<summary>Check your prediction for “resume interrupted scan”</summary>

P01 matches `scan` in its body and `interrupted` and `scan` in its title. Its score is 1 + 2 × weight. P02 matches all three words in its body and none in its title, so it always scores 3. At weight 0, P02 wins. At weight 1 they tie and P01 wins by ID. At weight 2, P01 wins 5 to 3. Recall@3 stays at 1, but the first relevant rank moves from 1 to 2 and RR@3 drops to ½.

</details>
