# Objective evidence

Open **Objective map**, choose **View objective evidence** on troubleshooting-05, networking-02 or storage-03, then follow a result to its source. Each detail shows direct lesson links, authored counts, study progress, unresolved findings, saved evidence, remaining scope and one next activity. Following a historical result preserves a route back to the selected objective.

## Evidence contract

The authenticated `GET /v1/objectives/{objective_id}/evidence` projects records for the signed-in owner. The response includes coverage, items, remaining scope and an optional next action. A detail item identifies its source, outcome, explanation and available versions. Its links can identify a linked run or a later resolving result. An unavailable historical link or timestamp may be null. The generated [OpenAPI contract](../packages/contracts/openapi.json) defines the fields.

| Source | Meaning in this view |
| --- | --- |
| Study | The owner marked a directly mapped lesson studied. |
| Knowledge | A quiz or final contributed answers to questions directly mapped in its saved form. Unmapped legacy questions cannot support an objective score. |
| Manifest | The local grader checked a submission against specified requirements. The static capstone finding and the final’s knowledge score use different evidence. |
| Snapshot | The result concerns the supplied case and inspected or predicted state. |
| Local render | The existing overlay exercise records actual local renderer output for cluster-06, outside these three detail pages. |
| Guided live | The bounded verifier recorded an observation for a guided run. A readback can be linked to the storage miss that motivated the run. |
| Timed live | One requirement in a saved timed submission has a finding. The overall score, assistance and attempt history provide context. Expiry without a graded submission contributes no score. |
| Cleanup | The verifier recorded cleanup status. The original submission and any eventual resolving timed submission retain their own identities. |

Opening the detail reads existing records. The next-activity control checks the current recommendation again before navigation. Starting a timed attempt, accepting remediation or switching unfinished coaching uses the existing explicit controls. Links to a single observation do not create additional demonstrations. The feature adds no storage tables, scoring rules or course-completion conditions. Private snapshots stay on the server.

## Practice a timed Service routing miss

On a graded timed result that missed Service routing, choose **Practice this Service routing miss, then retry**. Read the recorded endpoint and client-access observation. Choose to link a guided Service repair run. If you already have an unfinished Service run, the link resumes its saved step. You can keep other unfinished work or explicitly switch to guided practice.

Return to the handoff to reopen the original grade, individual guided observations, cleanup, and the first later timed submission that passed Service routing, when one exists. Open timed practical attempts when you want to resume or start a retry. The portable export continues to pair the original timed miss with its recorded timed resolution.

## Practice a timed worker-isolation miss

From a saved timed practical result that missed worker isolation, open its NetworkPolicy practice. Inspect the recorded worker connection observation and explicitly link the miss to the original NetworkPolicy exercise. Resume the current account draft. A check submitted from this practice appears with its own exact **manifest checked** result. Rechecking a previously graded draft revision can reuse that grade. Checks submitted from the ordinary exercise stay in exercise history.

Return to the timed miss to revisit its linked checks or choose a timed retry. The first later checked submission that met worker isolation is the resolving result for that source. A static manifest check does not establish live worker isolation. [Verification and walkthrough](../IMPLEMENTATION_STATUS.md#practice-this-networkpolicy-miss-then-retry)

## Export a timed finding and its resolution

On **View objective evidence**, use **Export timed evidence** to select an **Original timed miss** and its **Recorded resolving result**. The eligible result is the first later checked submission that met the same requirement. Guided practice and cleanup have separate evidence. Select **Preview JSON**, inspect the entire document, then choose **Download JSON** to save `cloudforge-cka-evidence-v1.json`. A subsequent attempt leaves an existing selection intact. After an API restart, reselect the pair and preview it again.

The export includes the enrollment’s CKA release, objective, requirement and separate miss and resolution records. Both records carry their own findings, allowlisted observations and provenance. A historical fact that was never recorded is represented by JSON `null`. The exact enrollment package revision at preview time is available separately from each timed submission’s historical package revision. The server checks the authenticated enrollment, the evidence relationship and the approved preview on download. [Schema, exclusions and verification](../IMPLEMENTATION_STATUS.md#portable-learning-evidence-export)

### Print a portfolio entry

In **Objective map → View objective evidence → Export timed evidence**, choose the **Original timed miss** and **Recorded resolving result**, then select **Preview portfolio entry**. You can open either preview directly after selecting the pair. The portfolio shows the checked requirement and each submission’s observations, assistance and revision details. “Not recorded” marks missing historical information. The later result confirms the requirement observed on that attempt. The export does not record the steps the learner took between checks.

Choose **Print / Save PDF** to open the browser’s print dialog. Select US Letter or A4, portrait, 100% scale, with browser headers and footers off. The one-page layout includes both findings. Close the preview or press Escape to return to the same selection. Opening the entry keeps it local to the signed-in session.

## Deployment rollout observations

Open **Open Deployment rollout lab** from workloads-01 in the objective map. The run records the original response, stalled revision and verified recovery separately. Open a numbered observation to revisit its original evidence. The hint and recovery choice are learner actions. The terminal verifies cleanup before a live pass. [Lab walkthrough](../labs/cka-local/rollout/README.md)

## Proposed increments

| Order | Deliverable | First acceptance check |
| --- | --- | --- |
| 4 | Curriculum change impact analysis. Today the registry loads one pinned curriculum and validates every immutable pack against it. First index curriculum manifests by revision and digest and pin each pack to its own manifest. | Replay old attempts, lessons and citations under the old manifest. Report changed, split, retired and unmapped objectives before enabling a new default. |
| 5 | Additional certification and AI engineering packs. Reuse the proven assessment and evidence surfaces where their semantics match. | Independently review a small pack against its own authoritative sources, objectives and versions. Verify that its records cannot be credited to CKA. |
| 6 | Grounded teaching assistance. Start with a learner asking why one saved observation supports a finding. | On an opted-in, sanitized example, cite the frozen observation and a pinned passage, abstain when evidence is insufficient, and preserve learner control and deterministic grading. Evaluate this teaching outcome before choosing a model, provider or orchestration framework. |

The remaining increments depend on content review, environment availability and the source-update design.
