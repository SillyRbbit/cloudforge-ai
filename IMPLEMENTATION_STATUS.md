# Implementation status — practice history and targeted review

The History screen lists the owner's submitted and expired practices across all six lessons, newest result first. Selecting a result opens its saved choices, score and explanations. An incorrect-selection filter and an unanswered filter support targeted review. Opening an older attempt keeps a newer active attempt available.

With an existing study plan, the owner can schedule one ten-minute follow-up per finalized attempt. Each review links back to the exact result and supports editing the date, skipping, and manually marking completion. The plan counts outstanding review minutes toward the weekly budget. Schedule regeneration keeps review dates and reports a conflict if a proposed start date would exclude one. Earlier lesson entries use the same schema version 2. The history list is currently unpaginated.

## Verification for this slice

- Additional visual QA used screenshot-guided mouse and keyboard input in visible Chromium on an isolated installation. A Services practice with one correct selection, one incorrect selection and three blanks displayed 1/5 and the expected explanation. Its November 25 follow-up survived sign-out/sign-in and reopened the same result. The completed review was readable at a 390 px viewport. This check originally found that “View scheduled review” opened the top of the study plan.
- The button now brings the selected review into view and gives its card keyboard focus. A Chromium regression check reproduced zero visibility on the previous UI, then verified both reviews for the same lesson at 1440 × 900 and 390 × 844 on the updated UI. Assertions checked the exact focused row and at least 75% visibility before interacting with the plan. All 9 browser tests and the production build passed.

- All 48 backend tests passed on SQLite and in the disposable PostgreSQL 17 run. The suite includes owner isolation, answer-key privacy, expiry, duplicate and concurrent scheduling, plan revisions and persistence. One pre-existing initialization test explicitly uses SQLite in both runs.
- An independent check created a scored attempt and an edited plan with the committed version (7b1341f), stopped the API, and opened the database with this version. The new history returned the original explanations. Signing out, restarting the API again and signing back in restored the new follow-up, the score and every original plan-entry value.
- All 9 browser tests passed on a disposable account and database, including exact archived result selection during active practice, missed and unanswered filters, scheduling, sign-out/sign-in, reloading and review completion.
- Shared API types were regenerated and the final production build passed. The personal app restarted successfully on DevSSD, served its web page, and required sign-in for practice history.

## Previous release — second MVP slice

Verified locally on November 24, 2026. Scope: six CKA lessons, thirty concept questions, a partial objective map and a saved study plan in the standalone personal app. These features use the real API and database; no mock progress or simulated integrations are shown.

## Implemented and verified

| Capability | Implementation | Verification |
|---|---|---|
| Owner identity | Existing owner setup, Argon2id hashes, local sign-in/out and durable sessions retained | Session, setup race, authorization, CSRF, Origin and throttling regressions retained |
| Lessons | Contexts, RBAC, Deployments, Service selectors, storage and Pod troubleshooting | Six authenticated lessons render; original Service lesson and item definitions remain byte-for-byte unchanged |
| Practice | Five original questions per lesson; thirty total; one active attempt per lesson | All thirty correct answers scored; active projections omit keys/rationales; per-lesson idempotency and isolation checked |
| Assessment integrity | Private frozen snapshots, server scoring and ten-minute deadlines, saved answers, explicit submit | Wrong/blank answers, stale writes, expiry, concurrency and question-five early-submit regression |
| Progress | Account-scoped lesson completion, per-lesson best scores and attempts, overall completion | Browser reload and sign-out/sign-in; restarted app reads |
| Objective map | Fifteen original starter outcomes under five official CKA domains; visible uncovered topics | Domain weights, mapping integrity and not-started/in-progress/studied states checked |
| Study plan | Weekly budget, start date, suggested order, editable dates, skip/unskip and explicit regeneration | Six budget fixtures, calendar boundaries, persistence, warnings and browser confirmation |
| Plan integrity | Owner-scoped storage, revisions and serialized mutations | Competing creates and edits produce one winner; stale-tab recovery; foreign-entry access denied |
| Data upgrade | Transactional, repeatable schema version 1 → 2 migration | Original values retained; active session/attempt resumes; future versions rejected before DDL; injected failure rolls back schema and data on both engines |
| Interface and contracts | Responsive Next.js UI, generated API types and real error recovery | TypeScript, release build, eight browser journeys and visual inspection |

## Recorded checks

- **39 backend tests passed on SQLite**, in 4.13 seconds.
- The same **39-test suite passed with PostgreSQL** selected for shared database fixtures. Thirty-eight tests exercised PostgreSQL; one explicit fresh-initialization test deliberately uses a separate SQLite database.
- **8 browser tests passed** in 8.3 seconds through `npm run test:e2e`, using a fresh disposable database. These cover prior security/scoring journeys, second-lesson practice persistence, objective coverage, saved plan dates/skips, competing tab edits, explicit regeneration and layouts from 320 to 1440 pixels.
- `npm run contracts`, TypeScript checking and `npm run build` passed. Next.js 16.4.6 compiled the release build.
- Independent upgrade checks used the archived first-slice implementation to create genuine old-schema records. On SQLite and PostgreSQL, two successive upgrades preserved every original account, session, completion, answer snapshot, response, score, deadline and idempotency value.
- The actual personal SQLite database was backed up privately, upgraded twice, and compared against hashes of every original column. All original values were unchanged. No owner account or test learning data was seeded into that database.
- The normal app was restarted on loopback ports 3000/8000. Web, API health and session checks returned HTTP 200; the installation still awaits its first owner setup.
- Desktop catalog, objective map and study-plan screenshots, plus the mobile study plan, were captured during real browser journeys and inspected. Test artifacts remain in ignored `work/` and test-result directories.
- The disposable PostgreSQL 17 container and temporary credentials were removed after verification. No new runtime dependencies were added for this slice.

The browser runner stops its own services and removes only its generated temporary database. It never resets the personal database. Backend PostgreSQL tests reset tables only in an explicitly selected disposable database whose name begins `cloudforge_test`.

## Content and completion boundaries

This is a partial starter pack, not the complete CKA curriculum or an exam simulation. Domain names and weights follow the official CKA source; individual learning outcomes and practice items are original CloudForge content. Lessons link to official Kubernetes documentation. The original Service lesson and existing attempts retain their identities and revisions.

“Studied” means self-reported lesson completion. A plan activity becomes complete only when its lesson is marked studied and a practice has been submitted. A zero score still records participation; expiry alone does not complete the activity. Neither status establishes practical competency. Repeated questions are not independent readiness evidence.

Initial schedules use one activity per day, fit the weekly budget and follow the suggested order. Weeks are seven-day periods anchored to the start date. Completed activities cost zero in scheduling and remaining-work totals. Manual changes stay saved even when they cause budget or prerequisite warnings. Regeneration requires explicit confirmation and preserves lessons and assessment records.

## Remaining limitations and proposed work

- One local owner; no OIDC, email verification, password recovery, public signup or public deployment hardening. Services bind to loopback; the local HTTP cookie intentionally does not use Secure.
- Six short lessons and thirty fixed concept items. Broader reviewed coverage, editorial publication, content retirement and an adaptive item bank remain proposed.
- A partial objective map using original starter outcomes, not a complete exam blueprint. It does not calculate practical mastery or predict certification success.
- A deterministic activity schedule. Adaptive recommendations, calendar sync, reminders, measured study time and AI planning are not implemented.
- AI tutoring, retrieval, labs, cloud execution, spending controls and Cortexa reuse are not implemented or simulated.
- Only the explicit version 1 → 2 upgrade is supported. A general migration framework, automated backup/restore, export/delete workflows and cross-database data transfer remain future work.
- Attempt expiry is enforced on relevant API access; there is no background finalization worker.
- Local verification used macOS, Python 3.12.1, Node 26.3.0, Chromium 149, SQLite and PostgreSQL 17. This is not a full screen-reader/WCAG audit. The authored GitHub Actions workflow has not run on hosted CI.
- TestClient emits an upstream `httpx` deprecation warning; tests pass. No dependency change was made solely to silence it.

## Parallel workstreams

Backend owned `services/api`; frontend owned `apps/web`; independent verification owned `tests/e2e`. The coordinator owned shared contracts, generated types, documentation, integration, private backup, independent upgrade checks and PostgreSQL verification. Work followed `docs/SLICE2_CONTRACT.md` while preserving legacy API aliases. No remote repository, pull request or public deployment was created.
