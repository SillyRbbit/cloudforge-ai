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

## Proposed increments

| Order | Deliverable | First acceptance check |
| --- | --- | --- |
| 1 | Portable export of evidence the owner selects. Start with a local versioned JSON download and a preview of exactly which fields leave the app. | Export a timed requirement and its resolution. Withhold credentials, owner identifiers, private snapshots, learner YAML, marker values and machine-specific URLs. Preserve evidence type, provenance, assistance and exposure. |
| 2 | Exact-result remediation for Service or NetworkPolicy. Choose one after checking which saved failure currently loses context when navigating to practice. | Reopen the preserved miss, practice and independent retry separately, even after intervening edits or a newer resolving result. |
| 3 | Another reviewed live objective. Workloads-01 rollout and rollback is a candidate from the course guide. | Review the fixture, namespace ownership, runnable images, availability observation and cleanup before requesting any additional live execution permission. |
| 4 | Curriculum change impact analysis. Today the registry loads one pinned curriculum and validates every immutable pack against it. First index curriculum manifests by revision and digest and pin each pack to its own manifest. | Replay old attempts, lessons and citations under the old manifest. Report changed, split, retired and unmapped objectives before enabling a new default. |
| 5 | Additional certification and AI engineering packs. Reuse the proven assessment and evidence surfaces where their semantics match. | Independently review a small pack against its own authoritative sources, objectives and versions. Verify that its records cannot be credited to CKA. |
| 6 | Grounded teaching assistance. Start with a learner asking why one saved observation supports a finding. | On an opted-in, sanitized example, cite the frozen observation and a pinned passage, abstain when evidence is insufficient, and preserve learner control and deterministic grading. Evaluate this teaching outcome before choosing a model, provider or orchestration framework. |

The first increment is estimated at **2–4 focused engineering days** for field selection, local download, compatibility tests and desktop/mobile verification. Import, sharing and new infrastructure would need separate scope. The later increments depend on content review, environment availability and the source-update design.
