# CloudForge AI

A standalone personal learning app: sign in to your owner account, study six original CKA concept lessons, practice with 30 questions, explore a partial objective map, and return to your saved study plan and progress. This is a working starter curriculum, not the full platform or a complete certification course.

## Start

Requirements: Node.js 24 or newer, Python 3.12, and npm. The default app does not require Docker, a cloud account, an AI key or an external identity provider.

From this folder, install dependencies once:

```sh
./scripts/setup.sh
```

Start the app:

```sh
npm run dev
```

Open [CloudForge AI](http://127.0.0.1:3000). On the first visit, choose your owner display name, email and password. There is no default account or password, no email is sent, and setup closes after the first owner is created. Later visits use Sign in. Keep your password safely; account recovery is not included yet.

The launcher initializes schema version 2 or transactionally upgrades version 1 without deleting existing data, then starts the API on port 8000 and web app on port 3000. Both bind to `127.0.0.1`. Stop both with Ctrl+C. If a port is already occupied, set `CLOUDFORGE_WEB_PORT` / `CLOUDFORGE_API_PORT` before starting. Use the same hostname consistently so your browser uses the same session cookie.

## What works

- Local owner setup, password sign-in and sign-out, Argon2id password hashing, persistent sessions, CSRF/Origin checks and basic login throttling.
- Six original lessons: contexts and namespaces, RBAC, Deployments, Service selectors, storage, and Pod troubleshooting, with official documentation links.
- Self-reported completion and practice progress saved separately for each lesson.
- Five concept-practice questions per lesson, 30 total, with shuffled opaque option IDs, saved answers, refresh/resume, a ten-minute server-owned deadline and explicit submission. You can have one active attempt per lesson.
- Server-only grading keys and final scoring. Wrong/blank answers receive zero; explanations are released after submission or expiry.
- Practice history across all six lessons. Reopen a submitted or expired attempt to review its saved answers and explanations. Schedule a ten-minute follow-up for a date you choose in your study plan.
- A dashboard and lesson catalog showing actual completion, attempts and per-lesson best scores.
- A partial map of 15 original learning outcomes across the five official CKA domains. Uncovered topics remain visible; domain weights are not mastery scores.
- A deterministic study plan using your weekly time budget and start date. Adjust dates, skip or restore activities, and explicitly regenerate the schedule when needed. Conflicting edits require a refresh rather than overwriting another saved change.
- SQLite persistence by default, plus a verified PostgreSQL alternative. API contracts generate the frontend's TypeScript response types.

Lesson completion and question scores remain separate from practical evidence. Repeating the same small question bank is useful practice, not fresh evidence that you can pass CKA. The app does not execute the example commands.

## Study plan behavior

Each regular activity combines a lesson and ten minutes of concept practice. Initial schedules follow the suggested lesson order, use at most one activity per day, and fit the chosen 30–600 minute weekly budget. A week is seven days starting from your chosen plan start date. Time estimates are planning estimates, not measured study time.

A regular activity is complete only after you mark its lesson studied and submit a practice attempt for that lesson. A score of zero still records that you did the activity; an expired attempt alone does not complete it. Completed and skipped activities do not count toward remaining minutes. Manual date edits stay saved even when they create a time-budget or prerequisite warning. Regeneration replaces edited dates and skips only after explicit confirmation; it preserves lessons, answers and scores.

A follow-up review links to the original attempt. You can move, skip, or mark that review complete independently. Each finalized attempt can have one follow-up. A saved review keeps its date when you regenerate the lesson schedule.

## Data and privacy

The default database is `.data/cloudforge.sqlite3`, ignored by Git. It contains the owner password hash, session records, completions, private attempt snapshots and study plan. Back it up securely before upgrades. The easiest consistent manual copy is made after stopping the app. Do not delete it to restart the server; normal starts preserve it.

The supported version 1 → 2 upgrade adds lesson identity to existing attempts and creates the study-plan table. Old attempts retain their original Service lesson, revision, answers, score and deadline. Migration is repeatable and rejects unknown future schema versions before changing tables. A general migration framework, automatic backups and cross-database data transfer are future work.

The browser receives an opaque HttpOnly SameSite=Strict cookie. Cookies are not marked Secure for local HTTP; set `CLOUDFORGE_COOKIE_SECURE=true` only when a future HTTPS deployment is configured. This profile is for local use and is not ready for public internet deployment. OIDC, account recovery, public registration and multi-user operations are not implemented.

There is no AI provider connection, analytics service, paid resource, lab runner or Cortexa dependency. Clicking an official documentation link opens that external website. Next.js telemetry is disabled by the launcher and CI configuration.

## Verify

Backend correctness/security checks, isolated temporary SQLite files:

```sh
npm run test:api
```

Generate contracts, check TypeScript and compile the release build:

```sh
npm run contracts
npm run typecheck
npm run build
```

Install the test browser once if it is not already installed:

```sh
npx playwright install chromium
```

Run browser integration checks (stop an existing development server first, because Next.js uses one development build directory):

```sh
npm run test:e2e
```

The browser-test launcher creates a fresh disposable database under `work/`, starts loopback test ports 3001/8001, runs the tests, stops those services and removes only its generated database directory. It never resets `.data/cloudforge.sqlite3`. Test reports/traces are ignored by Git; the fixtures use synthetic accounts. Read `IMPLEMENTATION_STATUS.md` for actual verified results and limitations.

The optional PostgreSQL backend suite accepts `CLOUDFORGE_TEST_DATABASE_URL` and **resets tables** in that explicitly named disposable database. Its name must begin `cloudforge_test`. Never set that variable to personal application data. `tests/integration/test_postgres.py` uses a separately named `CLOUDFORGE_TEST_POSTGRES_URL` and requires an empty database ending `_test`; it provides an additional concurrency/persistence smoke check.

## Optional local PostgreSQL

SQLite is the simplest default. To use PostgreSQL instead, set your own `CLOUDFORGE_POSTGRES_PASSWORD`, then start the local service:

```sh
docker compose -f infra/postgres.compose.yaml up -d
```

Set `CLOUDFORGE_DATABASE_URL` to a `postgresql+psycopg://` URL for `cloudforge` on `127.0.0.1:54329` and start the app. Use the same password and URL-encode special characters. `.env.example` documents the configuration; it is a reference, not an automatically loaded secrets file. Never commit passwords or database URLs. This selects a different database; it does not migrate existing SQLite progress.

## Repository

```text
apps/web/                 Next.js interface and typed API client
services/api/cloudforge/  FastAPI routes, schemas, persistence and private content
services/api/tests/       Authorization, scoring, persistence and race tests
packages/contracts/      Generated OpenAPI and TypeScript schemas
tests/e2e/               Browser integration tests
tests/integration/       Optional real PostgreSQL check
scripts/                 Setup, launcher, code generation and isolated browser tests
infra/                   Optional local PostgreSQL service
docs/                    API contracts and architecture decisions
```

Backend, frontend and independent browser verification were implemented as parallel workstreams against `docs/API_CONTRACT.md` and the additive `docs/SLICE2_CONTRACT.md`. The coordinator owned dependencies, generated contracts, startup and integration. The full planned platform remains future work: broader reviewed content, publication/versioning workflows, OIDC, adaptive planning, grounded AI and separately isolated labs. None is represented by a simulated control in this app.
