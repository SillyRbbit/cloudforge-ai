# CloudForge API — learning catalog and study plan

This is a local owner application with eight original Kubernetes lessons and 40 original concept questions, five per lesson. It implements owner setup/sign-in, durable sessions, per-lesson completion and practice, server scoring, an objective map with explicit gaps, practice history, and an editable persisted study plan with saved review activities. It does not implement OIDC, AI, practical labs, cloud execution, or certification readiness.

The generated contract in `packages/contracts/openapi.json` describes the current API. The first two releases are documented in `docs/API_CONTRACT.md` and `docs/SLICE2_CONTRACT.md`. `cloudforge.main:app` serves them; `create_app(url=None, origins=None)` creates an isolated app for tests or deployment configuration. Importing the app does not create or initialize a database.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `CLOUDFORGE_DATABASE_URL` | SQLite file in root `.data/cloudforge.sqlite3` | Persistent application state |
| `CLOUDFORGE_ALLOWED_ORIGINS` | `http://127.0.0.1:3000,http://localhost:3000` | Exact allowed mutation origins |
| `CLOUDFORGE_COOKIE_SECURE` | `false` | Set `true` only with HTTPS; local HTTP needs `false` |
| `CLOUDFORGE_TEST_DATABASE_URL` | Unset; temporary SQLite per test | Disposable integration database, name must begin `cloudforge_test` |

`postgresql://` URLs use the psycopg 3 driver; explicit `postgresql+psycopg://` works too. Install the `postgres` extra. Never log database URLs containing credentials. The API supports PostgreSQL code paths; the repository implementation status records which database configurations were actually verified.

From the repository root after installing the backend package and dependencies:

```sh
PYTHONPATH=services/api .venv/bin/python -m cloudforge init-db
PYTHONPATH=services/api .venv/bin/python -m uvicorn cloudforge.main:app --host 127.0.0.1 --port 8000
```

`init-db` creates schema version 7 and no default owner or password. It also performs the explicit, transactional version-1-to-2 upgrade: add the lesson ID/revision to existing attempts with Service/revision-1 defaults, create the owner study-plan table, and update the schema version. Existing credentials, sessions, completions, answer snapshots, responses, scores, deadlines, and idempotency records remain intact. The version-2-to-3 migration adds owner-scoped exercise drafts and immutable checked results. The version-3-to-4 migration adds owner-scoped coaching sessions. Version 5 adds scheduled coach follow-ups. Version 6 adds per-owner, per-revision Service case progress. Version 7 adds outage checkpoint runs and immutable checked results. Repeating initialization is safe. Unknown future versions and unversioned application tables are rejected before schema changes.

SQLite uses an explicit `BEGIN IMMEDIATE` for transactional schema changes; PostgreSQL uses a transaction, an initialization advisory lock, and a schema-row lock. A failure rolls back the complete upgrade, including the added columns. Back up private data before migration and stop the application while upgrading. This is a focused versioned initializer, not a general migration framework.

The first setup transaction creates the only owner; further setup requests fail. New SQLite parent directories use mode 0700 and the database file uses mode 0600.

## Catalog, objective map, and plan

The catalog includes contexts, RBAC, Deployments, Services, storage, Pod troubleshooting and NetworkPolicy. Each lesson has five concept questions. NetworkPolicy builds on the Services lesson.

| Route | Behavior |
|---|---|
| `GET /v1/lessons` | Catalog with owner-specific completion, scores, and active attempts |
| `GET /v1/lessons/{lesson_id}` | Original lesson with sources, prerequisite IDs, and learning-outcome IDs |
| `PUT /v1/lessons/{lesson_id}/completion` | Idempotent self-reported completion |
| `GET /v1/objectives` | All 27 pinned objectives with direct lesson and distinct question counts, practice destinations, supporting material, gaps and personal activity |
| `POST /v1/attempts` | Select a lesson; omit `lesson_id` to retain the original Service default |
| `GET /v1/practice-history` | Owner-only finalized practice summaries, newest first; no grading keys |
| `POST /v1/study-plan/reviews` | Add one ten-minute review per finalized source attempt to an existing plan |
| `GET /v1/study-plan` | Read the persisted plan; never create or regenerate on read |
| `PUT /v1/study-plan` | Create or explicitly regenerate using weekly minutes, start date, and revision |
| `PATCH /v1/study-plan/entries/{entry_id}` | Edit one date or skip preference with revision conflict protection |

The original `/v1/lesson` and `/v1/lesson/completion` remain aliases for `cka-service-selectors`. Global progress preserves its old fields and reports the active pack’s lesson and question totals; the legacy lesson-completion fields still refer specifically to Services.

Generated schedules follow prerequisite order, assign at most one row per date, and fit a 30–600-minute budget into seven-day buckets anchored to the selected start date. Each row covers a lesson and ten-minute practice. A completed activity requires both a lesson self-report and a submitted practice attempt; an expired attempt alone does not complete the activity. Completed rows remain visible but consume no scheduling/remaining-work budget.

Manual dates and skips persist across refresh, login, and unrelated learning changes. Budget overload and prerequisite-order conflicts produce warnings without moving other entries. Regeneration deliberately replaces edits. Revisions serialize concurrent changes; stale writes return 409. Skip status is an owner preference, not mastery. Objective status `studied` means lesson self-report only; the objective map does not calculate weighted readiness.

## Saved practice reviews

Practice history returns submitted and expired attempts, with server scores and finalization times. Reading history finalizes overdue active attempts, and returns the original lesson identity with each summary. The existing owned attempt endpoint supplies the complete frozen result when a review is opened.

A review is a separate persisted plan entry identified by `source_attempt_id`; it costs ten minutes and begins incomplete. Completion of a review is an explicit self-report, independent of lesson activity completion or quiz scores. Only review entries accept `completed` changes through the plan-entry PATCH route. Review dates and skip preferences can also be edited. Duplicate review scheduling and stale plan revisions return 409; foreign attempts and entries return 404.

Regeneration preserves existing reviews, including their dates, completion, and skip preferences. Generated lesson rows account for outstanding review minutes and occupied dates. If saved review work already exceeds a weekly budget, the existing overload warning remains visible. A new start date later than any saved review is rejected instead of discarding it. Reviews do not satisfy lesson prerequisites. Sign-out and application restarts preserve both finalized results and review entries.

Scheduled reviews use the plan JSON storage introduced in schema version 2.

## Configuration exercises

The lesson and objective map expose exercise IDs and titles. Each objective reports separate lesson, question and exercise counts. The browser sends YAML and concurrency information. The backend owns the rubric, grading and stored result.

| Route | Behavior |
|---|---|
| `GET /v1/exercises/{id}` | Current task, owner’s saved draft and summaries of earlier checks |
| `PUT /v1/exercises/{id}/draft` | Save the manifest for the current task and draft revisions |
| `POST /v1/exercises/{id}/check` | Check the saved draft and return one result per checked draft revision |
| `GET /v1/exercise-results/{id}` | Read the owner’s original checked snapshot, including per-requirement feedback |

Four catalog exercises, the immediate worker variation, and the scheduled reporting and metrics-policy variations use these routes. The NetworkPolicy grader checks a single resource. The ConfigMap exercise accepts exactly one ConfigMap and one Deployment in either document order, and checks the target container’s `env[].valueFrom.configMapKeyRef` against the submitted ConfigMap. The Secret exercise follows `env[].valueFrom.secretKeyRef` and compares the effective bytes of the target key with the supplied synthetic value. The editor tells learners that their drafts and submitted YAML persist to their account. Exercise coverage belongs to the exercise’s objective. The Deployments lesson hosts the two application configuration exercises. Pack 3 also links them from the directly mapped `workloads-02` lesson via its `exercise_ids`. Publication checks these links against the exercises available in the candidate revision. Each linked exercise contributes once to objective coverage.

The reviewed definitions and exercise index live in `cloudforge/exercises/`. Keep existing numbered definitions in place when adding a new revision. Register the new file and its SHA-256 digest in the index, run `npm run content:validate` from the repository root, and restart the API. Historical results retain their original prompt, submitted text and feedback. Changing grading semantics requires a new grader revision. The check does not invoke a Kubernetes client or execute user input.

## Service troubleshooting case

`cka-service-selector-repair` uses the existing exercise draft, check and historical result routes. The Service selectors lesson hosts the case for `troubleshooting-05`. The workspace includes the fixture revision, ticket, snapshot choices, diagnosis options and the owner’s inspected evidence and hints. Saving the diagnosis and YAML together uses the existing draft revision check.

| Route | Request and result |
|---|---|
| `POST /v1/exercises/{id}/inspect` | Send `exercise_revision` and `evidence_id` to record inspection of a Service, Pods or EndpointSlice snapshot. Reopening the same snapshot counts once. |
| `POST /v1/exercises/{id}/hint` | Send `exercise_revision` and the latest failed `result_id` to request one hint based on that result. Repeating the request returns the recorded hint. |

Both routes require an authenticated owner, the expected origin and a CSRF token. A checked result freezes the ticket, snapshot evidence, chosen diagnosis, inspected IDs, hints available at check time, and outcome alongside the submitted manifest and rubric feedback. Editing a draft or requesting help afterward preserves that historical record.

## Diagnose the outage checkpoint

`/v1/checkpoints/outage` lists the signed-in owner's runs. `POST /start` under that path creates or reopens the current assignment. Starting another case after completion uses the completed run's ID in `after_run_id`. Opening or completing a checkpoint leaves the learner’s coaching sessions, review queue and study-plan dates intact.

Within an assigned run, `GET /{run_id}` reopens the pinned case. `POST /{run_id}/inspect` records an inspection, `PUT /{run_id}/draft` saves the diagnosis, observation, selected resource and YAML at the expected revision, and `POST /{run_id}/check` checks a saved revision. `POST /{run_id}/hint` records help against a missed result. `GET /{run_id}/results/{result_id}` reopens the immutable submission and its three findings. All routes are owner-scoped. Mutations require the session’s CSRF token and an allowed origin.

## Coaching

The dashboard compares application configuration (`workloads-02`), NetworkPolicy (`networking-02`) and, when its case is installed, Service troubleshooting (`troubleshooting-05`). Each of the three objective-map entries works within its own objective. The account can keep an unfinished session in each scope.

| Route | Behavior |
|---|---|
| `POST /v1/coach/start` | Pass `scope` as `dashboard`, `workloads-02`, `networking-02` or `troubleshooting-05` to create or resume the session for that entry. Older clients can omit the field for the configuration coach. |
| `GET /v1/coach?scope={scope}` | Read the signed-in owner’s latest session for that entry. |
| `GET /v1/coach?session_id={id}` | Restore a bookmarked session by its exact owner-scoped ID. |
| `POST /v1/coach/session` | Send the session ID, current revision and command to refresh, request a hint, redirect, switch or end. A stale revision returns 409. |

The dashboard orders due configuration, NetworkPolicy and Service troubleshooting reviews together by scheduled date and stable review ID. Next come unresolved misses. It considers the newest checked draft for each exercise, including the Service case when installed. Each objective-map session limits its activities and reviews to its own objective. An existing dashboard or map activity stays selected until it is completed, the learner redirects, or the learner explicitly accepts a switch.

For a Service miss, the decision cites a failed requirement from the exact saved result and opens the case workspace with its saved diagnosis and latest draft. The coach and editor use the same hint record for that result. Case evidence uses `kind: manifest` and carries the case exercise ID, immutable result ID, objective, score and outcome. A Service selectors quiz is concept practice. First unassisted case checks and fresh delayed-review results keep their distinct evidence kinds and IDs.

A coach decision, an optional activity switch, and a due review can each carry an `evidence` list. Each entry identifies an account-owned result by kind, objective, immutable result ID, score, total and recorded outcome. Exercise and delayed-review IDs identify the corresponding saved viewer. A recommendation with no scored evidence can have an empty list. An unfinished activity stays primary when a higher-priority choice appears. The learner can use `switch_activity` or `switch_review` to accept an alternative.

The worker transfer task uses its own exercise ID, draft and checked results. The curated map still lists the two instructional exercises. Its coach entry provides access to the independent worker task when the source evidence supports it. Stored outcomes describe these local checks and whether a coach hint was requested.

## Scheduled coach follow-ups

Schema 5 adds one owner-scoped review per repaired manifest result. The schema-4 upgrade imports repair evidence retained by saved coach sessions. New repairs create their offer in the transaction that records the coaching outcome. The source repair ID is also the review ID. Its immutable exercise identity determines the objective and delayed task, including for reviews created before NetworkPolicy follow-ups were introduced. NetworkPolicy and Service offers cite the failed rubric item and recorded hint use. Its reason, date, first exposure, status and result links survive restarts. This table is independent of the study-plan entries used for lessons and quiz reviews.

| Route | Purpose |
|---|---|
| `GET /v1/coach/followups` | Read the signed-in account’s offers and saved reviews. |
| `GET /v1/coach/followups/{id}` | Reopen the exact review, including its date, recommendation and result IDs. |
| `POST /v1/coach/followups/{id}` | Accept, reschedule or skip with a revision. Repeating a successful scheduling choice preserves the existing date. |

The server opens the review-specific exercise on its scheduled date using the host’s local calendar. Each objective has a private template available through its scheduled review workspace. Each review has its own draft and frozen checks. Opening the task records exposure, including when the learner leaves before submitting. A first unassisted outcome requires a successful first check with no prior exposure to the same authored task through another review and a first opening on a later day than the source repair. Later passes after a failed check are recorded as repairs. The account’s existing coach outcomes, practice history and plan dates are preserved.

The Service review uses the dynamic exercise ID from the review response for workspace, inspection, hint, draft and check requests. Its case-progress record belongs to that invitation and fixture revision. A successful delayed result and its review agree on `first_unassisted`, `practice_pass`, `hinted_repair` or `unassisted_repair`. Earlier misses retain their submitted diagnosis, YAML and inspection and hint history. The dashboard can cite the exact delayed result in its next recommendation.

At the start of a new coach session, a scheduled or unfinished delayed review is eligible on or after its scheduled date. Reviews are ordered by scheduled date and then by stable review ID. Offers, future dates, skipped reviews and completed reviews do not enter this queue. A resumed session can keep its unfinished activity and expose the due review as a choice. The due recommendation refers to the specific repaired result and its saved review ID.

The `switch_review` and `defer_review` commands take the session ID, revision and exact review ID. Deferral lives in the session state. Editing the review date uses the existing follow-up endpoint. The saved review owns its draft, targeted feedback and frozen check results. The session refers back to that evidence when recommending the next activity.

## Integrity boundaries

- Passwords are Argon2id hashes. Cookies contain random opaque tokens; only token hashes are stored. The database stores session-bound CSRF tokens. Sessions persist for 12 hours after sign-in and rotate on setup/login/logout; anonymous sessions expire in one hour.
- Every mutation checks an exact allowed Origin and the session's CSRF token, including setup and login. Login failures are generic and recorded in a durable per-client limiter: five failures in a one-minute window trigger a one-minute block. With the local Next.js proxy, the backend client is normally the loopback proxy.
- SQLite writes use `BEGIN IMMEDIATE`. PostgreSQL assessment writes lock the owner row, then the owned attempt. Initial setup and login serialize against the schema singleton row. Database uniqueness is an additional setup race guard.
- A practice start freezes pack, curriculum, lesson and item provenance, shuffled options, opaque IDs, private keys, and explanations in the database. Active API projections omit all keys and rationales. One active attempt is allowed per owner per lesson. Reusing an idempotency key for a different lesson returns 409. A ten-minute server deadline and attempt revision govern accepted answers. Wrong options, stale revisions, foreign attempts, and extra client scoring fields are rejected.
- Finalization is transactional and repeatable. Expired answer writes commit expiry before returning 409. Expiration is checked on retrieval, progress, creation, save, and submission; there is no background timer service.
- `best_score` is a raw count out of five, not a percent or a readiness score. Repeating a lesson's five concepts is not new evidence. Lesson completion is a self-report; practical evidence always remains `not_assessed`.

## Verification

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=services/api .venv/bin/python -m pytest services/api/tests -p no:cacheprovider
```

Tests cover setup races, password hashing, session rotation/revocation/expiry, CSRF and Origin rejection, no-store responses, durable login limiting, restart persistence, hidden grading data, answer validation, idempotency, exact deadlines, foreign-owner access, concurrent creation, concurrent saves, and save-versus-submit races. Added coverage verifies all 40 scoring keys, per-lesson active attempts, objective mappings, deterministic budgets, completed-activity semantics, manual edits, invalid dates, plan conflicts, and concurrent plan creation/editing. Review tests cover private history projections, automatic expiry, ownership, duplicate/concurrent scheduling, manual completion, fixed-review regeneration, and sign-out/login/restart persistence.

Migration tests construct genuine version-1 tables independently of the current ORM, retain an active and a scored attempt, compare every original record field, reuse the old session, continue the old attempt, and replay old request keys. They also verify repeat initialization, future-version rejection without mutations, and complete rollback after an injected failure following `ALTER TABLE`.

The optional PostgreSQL test URL causes the fixture to reset API tables in that explicitly selected disposable database. Never point it at personal application data. SQLite tests use separate temporary files.

## Content provenance

The lessons and questions are original teaching material, checked against official Kubernetes documentation on November 24, 2026. The five domain weights and the 27 paraphrased objectives follow page 2 of the pinned official CKA v1.37 curriculum. The stable objective identifiers are local to CloudForge. The release index records a digest for each numbered pack. Practice attempts created before pack provenance was captured keep their original private snapshots.

- [Service](https://kubernetes.io/docs/concepts/services-networking/service/)
- [EndpointSlices](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/)
- [Debug Services](https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/)
- [Organizing cluster access](https://kubernetes.io/docs/concepts/configuration/organize-cluster-access-kubeconfig/)
- [RBAC authorization](https://kubernetes.io/docs/reference/access-authn-authz/rbac/)
- [Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- [Persistent volumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/)
- [Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/)
- [CNCF CKA domains](https://www.cncf.io/training/certification/cka/)
- [CNCF CKA v1.37 curriculum at the verified commit](https://github.com/cncf/curriculum/blob/f5ab45e0ed85cb38a23252a71eb05891e513da66/CKA_Curriculum_v1.37.pdf)
- [Kubernetes Network Policies](https://kubernetes.io/docs/concepts/services-networking/network-policies/)

The sample YAML is instructional content; this application does not run it.
