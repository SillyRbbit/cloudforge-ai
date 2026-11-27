# AI-103 criterion practice

Release 3 has seven assessment forms eligible for this workflow. Each question contributes one scored finding. This audit counts 23 findings across 20 distinct official objectives. The course teaches 64 official objectives. The other module quizzes and the retained grounding assessment have their own result workflows.

| Assessment | Source item | Objective | Decision practiced |
| --- | --- | --- | --- |
| Plan and manage | check-plan-q01 | plan-09 | Calculate request capacity from a combined token budget |
| Plan and manage | check-plan-q02 | plan-16 | Recognize which changes invalidate approval |
| Generative AI and agents | check-gen-q01 | gen-04 | Distinguish grounding from relevance |
| Generative AI and agents | check-gen-q02 | gen-11 | Replay an identical tool call or reject conflicting arguments |
| Vision | check-vision-q01 | vision-13 | Convert normalized bounding boxes to pixel coordinates |
| Vision | check-vision-q02 | vision-04 | Evaluate the authorized edit and continuity across frames |
| Text analysis | check-text-q01 | text-04 | Preserve an exception or time condition in translation |
| Text analysis | check-text-q02 | text-06 | Evaluate speech adaptation against two held-out sets |
| Information extraction | check-extract-q01 | extract-04 | Trace a scanned phrase through OCR, indexing and retrieval |
| Information extraction | check-extract-q02 | extract-06 | Select the intended field with its source region |
| Cumulative | cumulative-check-q01 | plan-07 | Reconcile the endpoint and deployment inventory |
| Cumulative | cumulative-check-q02 | plan-13 | Evaluate harmful misses and false blocks against a gate |
| Cumulative | cumulative-check-q03 | gen-12 | Locate retrieval, context assembly or generation failure |
| Cumulative | cumulative-check-q04 | gen-16 | Separate text classification from a deterministic business rule |
| Cumulative | cumulative-check-q05 | vision-11 | Bound a visual claim to recorded observations |
| Cumulative | cumulative-check-q06 | text-02 | Check every public output field for personal identifiers |
| Cumulative | cumulative-check-q07 | extract-02 | Distinguish candidate retrieval from reranking |
| Cumulative | cumulative-check-q08 | extract-08 | Preserve typed values and separately citable passages |
| Integrated capstone | integrated-capstone-q01 | plan-12 | Authorize and verify the minimum required access |
| Integrated capstone | integrated-capstone-q02 | extract-06 | Use the controlling document or withhold an unverified value |
| Integrated capstone | integrated-capstone-q03 | vision-11 | Report the limits of incident footage with a coverage gap |
| Integrated capstone | integrated-capstone-q04 | text-08 | Locate and correct the source of a translation error |
| Integrated capstone | integrated-capstone-q05 | gen-11 | Require approval matching the exact proposed action |

Each source item has two revision 1 fixtures. Append `-immediate` or `-delayed` to the source item ID to identify them. The source attempt, saved question ID, phase, and check number identify a learner's exact result. The server freezes both variants at the first explicit start. A hint and an answer check require separate learner actions. Checking a different response after a miss records a new check.

The assessed-form audit uses the installed release's question prerequisites and direct-objective mappings. Independent review compared the scenarios with all 23 released prompts and verified all 46 answer keys, targeted hints and explanations. These exercises demonstrate reasoning over supplied local scenarios. The original release and lab evidence remain independently accessible.

## Get coaching from a saved recheck

Open a numbered **Delayed criterion review** result and select **Coach me after my criterion recheck**. The coach uses that particular check as evidence. You can reopen the original finding to compare the assessment score, immediate practice history, and delayed result.

After a miss, open the saved check to read its feedback before deciding whether to try again. After a fresh first unassisted pass, the coach looks for another eligible criterion with less independent evidence. Hints, corrections, and repeat passes keep their recorded labels. A subsequent assessment miss on the same released question can change the recommended action while the earlier evidence remains accessible.

Due reviews retain their place in the study plan. You can defer a due review for one coaching session, resume unfinished work, or explicitly switch to the recommendation. Opening the coach does not start a retry.

## View evidence by criterion

In the AI-103 release 3 course, select **Show my AI-103 evidence by criterion**. The view groups the seven assessment forms’ 23 scored criteria by domain. The assessment name distinguishes questions that share an objective.

Use a criterion’s links to compare the original assessment finding, a numbered immediate practice check and its delayed result. The current finding can be an unresolved miss even when an earlier delayed check earned first unassisted credit. A correction retains the hint use recorded on that check. From a delayed result you can open the coach for that exact check.

Filters narrow the evidence on screen. You can inspect a result and return without starting practice, moving a review date or switching your active coaching session.

## Assess an unassessed criterion

In **Show my AI-103 evidence by criterion**, filter to **Unassessed** and select **Assess this criterion**. The preview identifies the source assessment and shows its full length. Each domain check has two questions, the cumulative assessment has eight, and the capstone has five. Each has a ten-minute time limit.

Choose **Start assessment** when you are ready to begin the timed form. If you already have an unfinished attempt for that form, choose **Resume assessment** to continue with its saved answers and original deadline. You can inspect the evidence and preview before making either choice.

After you submit, **Open my scored finding** opens the selected question in that submission. **Return to selected criterion** opens its evidence history. The same objective can appear on two forms, each with its own findings.

## Export a criterion finding

Open **Show my AI-103 evidence by criterion** and choose **Export my AI-103 criterion evidence**. Select the scored finding from the submission you want to keep. The source assessment identifies the form when two questions share an objective. You can export the finding on its own or add one numbered delayed check from that same finding.

Choose **Preview JSON** to inspect the complete document. **Download JSON** saves the approved bytes as `cloudforge-ai103-criterion-evidence-v1.json`. To revisit the selection, bookmark its page and preview it again after restarting the app.

The file records the full assessment score and the selected question’s point separately. A delayed check carries its recorded outcome, hint use for that check and prior exposure at assignment. An unknown value appears as `null`. The file contains the result identifiers you need to distinguish submissions, including when a newer score exists.
