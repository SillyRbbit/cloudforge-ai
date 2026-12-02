# Certification catalog and course switching

The catalog now uses the searchable **CloudForge Certification Library**. Combine provider filters with a course-name or exam-code search, inspect **Lab requirements**, and distinguish **Available**, **Enrolled** and **Planned** courses. Planned entries cannot be enrolled in. [Library states, source review and lab requirements](CERTIFICATION_LIBRARY.md)

Open **Certification catalog** in the signed-in workspace. Each card shows the vendor, exam edition, published release and direct coverage. Your existing CKA enrollment appears automatically. A portable course appears when its reviewed release has been activated in the local operator registry. CKA uses the native syllabus. The [Microsoft AI-103 course](AI103_COURSE.md) covers five domains and retains both earlier pilot releases. The [Terraform Associate 004 course](TERRAFORM_COURSE.md) opens its reviewed 24-step study path through the same catalog. [Registry operator guide](CERTIFICATION_REGISTRY.md)

- **Enroll** binds your account to that edition and release. Enrollment opens an overview. You choose when to start studying, schedule a lesson or start a timed check.
- **Course overview** shows lesson progress and saved attempts. In a portable course, choose a lesson and study date to add it to the plan. Saving another date for the same lesson reschedules it.
- **Resume course** opens that enrollment’s recorded activity. When Terraform’s last activity is a finished practice, it opens the overview with the next study-path step or the study record, alongside a link to the last result. Answers, grades, attempt IDs, deadlines and study dates belong to the enrollment. A portable practice attempt has a ten-minute server deadline. Switching courses or closing the browser leaves the original deadline in effect.
- **Switch course** returns to the catalog. With an edited practice answer, study date or supported CKA editor, choose **Save and switch** or **Stay here**. A conflicting save leaves the editor open so you can review the newer version.
- Open two courses in two tabs to work in both. The selected course travels in the URL. Each portable course bookmark contains the enrollment ID and the specific lesson or attempt ID.
- CKA opens its existing course, study plan, practicals, coach and evidence views. Existing lesson, result, draft and live-lab bookmarks still work. The established CKA publication workflow controls new native CKA content. Portable enrollments keep their bound release until the learner chooses **Use release** on the catalog card. An additive update preserves the enrollment ID, saved dates, historical attempts and exact result links.

Portable releases support reading, single-select knowledge practice and exact-set multi-select practice. Lesson completion is learner-reported. Opening an earlier result reads its frozen form and original score. The AI-103 pilot uses the same portable course and assessment routes.

## Related practice across courses

In the CKA dashboard, open **Diagnose the outage**. Inspect a snapshot, choose a supporting observation and submit a check. A saved check from the original Service-selector case qualifies even if the repair missed. If you are enrolled in AI-103 release 2 or 3, open its course overview. Each release has its own reviewed mapping to the same practice and source finding. **Related practice from another course** shows how your latest qualifying CKA observation was graded, the overall checkpoint score, the assistance recorded at submission and the source versions. An older record with no recorded submission time keeps its date unknown.

**Open original checkpoint result** reopens the exact saved evidence. **Preview related practice** opens the AI-103 worked example. Both are read-only. Choose **Start practice** when ready for the AI-103 assessment. Starting or resuming follows that course’s usual attempt and deadline rules. Only an AI-103 submission or its existing expiry rules determine its score.

The reviewed overlap is checking whether a statement follows from supplied evidence. The source is a Kubernetes snapshot and the destination uses a passage and an AI reply. The recommendation requires the approved versions on both sides and a saved observation from the same account. Prior course releases, the NetworkPolicy variant and delayed outage rechecks each keep their own scope. [Review record](../packages/competencies/cka-outage-observation-to-ai103-claims-v1-reviews.json)

## HTTP contract

All routes use the existing local owner session. Mutations also check Origin and CSRF. Root-scoped lookups require the requested record and its parent enrollment to belong to the account. Foreign enrollment or attempt IDs return 404. Personal responses are uncached. The generated [OpenAPI document](../packages/contracts/openapi.json) defines request and response fields.

| Route | Behavior |
| --- | --- |
| `GET /v1/certifications` | Lists selectable active editions and the owner’s enrollment where present. An existing enrollment’s coverage uses its pinned revision. |
| `POST /v1/enrollments` | Checks the selected vendor, certification, exam version, package revision and activation generation. Repeated acceptance of the same enrollment returns its existing ID. A stale choice returns 409. |
| `POST /v1/enrollments/{id}/upgrade` | Applies the selected default release and generation to the current portable enrollment after checking lesson compatibility. Repeated requests for that release reuse the enrollment. |
| `GET /v1/enrollments/{id}/competency-connections` | Returns reviewed practice suggestions for this enrollment and account. The result includes the exact source result and destination preview. An ineligible enrollment or missing qualifying result gets an empty list. |
| `GET /v1/enrollments/{id}/progress` | Projects completion, attempt summaries and the course’s resume target. |
| `GET /v1/enrollments/{id}/lessons/{lesson_id}` | Loads the lesson inside the bound edition. Explicitly opening a lesson from the outline saves the position with `PUT /position`. `PUT /lessons/{lesson_id}/completion` records its study checkbox. |
| `GET` or `PUT /v1/enrollments/{id}/study-plan` | Reads or saves portable lesson dates. A new plan starts at revision zero. Saves compare revisions and preserve the stable per-enrollment lesson entry ID. Existing CKA plan endpoints retain budget, coach and review behavior. |
| `DELETE /v1/enrollments/{id}/study-plan/lessons/{lesson_id}?revision=N` | Removes one scheduled lesson date and returns the updated portable plan. A removal increments the revision once. An already unscheduled lesson returns the current plan. A stale revision for a scheduled lesson returns 409 so the learner can review the current date. |
| `POST /v1/enrollments/{id}/attempts` | Uses a per-enrollment idempotency key and freezes the assigned question formats, grading material and deadline. Each stored item carries its source and revision. |
| `GET /v1/enrollments/{id}/attempts/{attempt_id}` | Returns the original assignment and selected answers. Grading feedback is available after the attempt closes. |
| `PUT /v1/enrollments/{id}/attempts/{attempt_id}/responses/{item_id}` and `POST …/submit` | Validate enrollment, record ID, item or option, deadline and expected revision. The server computes the score. A late save cannot change the graded answers. |

For a multi-select question the learner receives `strategy_id`, `source_passage`, `ai_reply` and `selected_option_ids`. Save the full current set using `{option_ids, revision}`; an empty array clears the selection. After closure, `option_feedback` gives the selected and supported flags and a passage-based explanation for every choice. Single-select answers retain their original wire format.

The learner database remains at schema 20. Enrollment and lesson revision fields support positive 32-bit integers on both database backends. An activated release exceeding the learner storage range displays an availability reason. Supplemental portable activities use their declared first lesson prerequisite for grouping. Standalone questions appear under **Course practice**.

[Phase 4 verification and local demo links](../IMPLEMENTATION_STATUS.md)
