# Certification catalog and course switching

Open **Certification catalog** in the signed-in workspace. Each card shows the vendor, exam edition, published release and direct coverage. Your existing CKA enrollment appears automatically. A portable course appears when its reviewed release has been activated in the local operator registry. CKA is the full training course. The [Microsoft AI-103 pilot](AI103_PILOT.md) adds a focused second edition. [Registry operator guide](CERTIFICATION_REGISTRY.md)

- **Enroll** binds your account to that edition and release. Enrollment opens an overview. You choose when to start studying, schedule a lesson or start a timed check.
- **Course overview** shows lesson progress and saved attempts. In a portable course, choose a lesson and study date to add it to the plan. Saving another date for the same lesson reschedules it.
- **Resume course** opens that enrollment’s recorded lesson, unfinished check or saved result. Answers, grades, attempt IDs, deadlines and study dates belong to the enrollment. A portable practice attempt has a ten-minute server deadline. Switching courses or closing the browser leaves the original deadline in effect.
- **Switch course** returns to the catalog. With an edited practice answer, study date or supported CKA editor, choose **Save and switch** or **Stay here**. A conflicting save leaves the editor open so you can review the newer version.
- Open two courses in two tabs to work in both. The selected course travels in the URL. Each portable course bookmark contains the enrollment ID and the specific lesson or attempt ID.
- CKA opens its existing course, study plan, practicals, coach and evidence views. Existing lesson, result, draft and live-lab bookmarks still work. The established CKA publication workflow controls new native CKA content. Portable enrollments keep their bound release until the learner chooses **Use release** on the catalog card. An additive update preserves the enrollment ID, saved dates, historical attempts and exact result links.

Portable releases support reading, single-select knowledge practice and exact-set multi-select practice. Lesson completion is learner-reported. Opening an earlier result reads its frozen form and original score. The AI-103 pilot uses the same portable course and assessment routes.

## HTTP contract

All routes use the existing local owner session. Mutations also check Origin and CSRF. Root-scoped lookups require the requested record and its parent enrollment to belong to the account. Foreign enrollment or attempt IDs return 404. Personal responses are uncached. The generated [OpenAPI document](../packages/contracts/openapi.json) defines request and response fields.

| Route | Behavior |
| --- | --- |
| `GET /v1/certifications` | Lists selectable active editions and the owner’s enrollment where present. An existing enrollment’s coverage uses its pinned revision. |
| `POST /v1/enrollments` | Checks the selected vendor, certification, exam version, package revision and activation generation. Repeated acceptance of the same enrollment returns its existing ID. A stale choice returns 409. |
| `POST /v1/enrollments/{id}/upgrade` | Applies the selected default release and generation to the current portable enrollment after checking lesson compatibility. Repeated requests for that release reuse the enrollment. |
| `GET /v1/enrollments/{id}/progress` | Projects completion, attempt summaries and the course’s resume target. |
| `GET /v1/enrollments/{id}/lessons/{lesson_id}` | Loads the lesson inside the bound edition. Explicitly opening a lesson from the outline saves the position with `PUT /position`. `PUT /lessons/{lesson_id}/completion` records its study checkbox. |
| `GET` or `PUT /v1/enrollments/{id}/study-plan` | Reads or saves portable lesson dates. A new plan starts at revision zero. Saves compare revisions and preserve the stable per-enrollment lesson entry ID. Existing CKA plan endpoints retain budget, coach and review behavior. |
| `POST /v1/enrollments/{id}/attempts` | Uses a per-enrollment idempotency key and freezes the assigned question formats, grading material and deadline. Each stored item carries its source and revision. |
| `GET /v1/enrollments/{id}/attempts/{attempt_id}` | Returns the original assignment and selected answers. Grading feedback is available after the attempt closes. |
| `PUT /v1/enrollments/{id}/attempts/{attempt_id}/responses/{item_id}` and `POST …/submit` | Validate enrollment, record ID, item or option, deadline and expected revision. The server computes the score. A late save cannot change the graded answers. |

For a multi-select question the learner receives `strategy_id`, `source_passage`, `ai_reply` and `selected_option_ids`. Save the full current set using `{option_ids, revision}`; an empty array clears the selection. After closure, `option_feedback` gives the selected and supported flags and a passage-based explanation for every choice. Single-select answers retain their original wire format.

The learner database remains at schema 20. Enrollment and lesson revision fields support positive 32-bit integers on both database backends. An activated release exceeding the learner storage range displays an availability reason. Supplemental portable activities use their declared first lesson prerequisite for grouping. Standalone questions appear under **Course practice**.

[Phase 4 verification and local demo links](../IMPLEMENTATION_STATUS.md)
