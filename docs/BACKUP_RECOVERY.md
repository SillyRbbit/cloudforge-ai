# Private backup and recovery

`scripts/backup_recovery.py` captures learner history, the separate certification registry and the exact committed application source. It works locally as an explicit operator command. It never starts services, migrates a database, overwrites an existing destination or changes the selected course. No backup of the personal demo is made by installing this feature.

## Run a synthetic SQLite recovery rehearsal

Run this from the repository root with the project’s Python dependencies installed and the committed runtime files clean.

```sh
.venv/bin/python -m scripts.rehearse_recovery
```

The command creates a private temporary learner database and registry. Through a loopback API it creates an owner, enrolls in reviewed AI-103 revision 3, submits a graded attempt and saves an answer in a second attempt. It stops its writers before creating and verifying the bundle. After restoring into a new directory it removes the source databases, starts the archived API on its own loopback socket and signs in with a fresh session.

A pass means the original owner reopened the same enrollment and pinned lesson, and both original assessment links returned the saved IDs, questions, answers, revisions and deadlines. The submitted score, total and review must match, and the draft must still be in progress. Each required stage prints its outcome. A failure exits nonzero. The temporary databases, bundle and restored files are removed when the command exits or handles an interrupt.

All four modes use the same enrollment to check coaching. The synthetic learner starts the planning coach, chooses a 30-minute weekly budget and accepts one block on a date offered by the API. After fresh sign-in the rehearsal reads the original scoped coach and study-plan links twice. The active activity, session revision and budget must match. Both views must show exactly the original block, including its ID, activity and calendar date, and the plan revision must match on each read. The command reports these as two API checks. A separate read-only query compares the stored active session ID, enrollment ID and scope, which the coach response does not expose together.

This command accepts no input paths and uses synthetic data throughout. Its default checks exercise the SQLite API using installed Python dependencies.

### Reopen the bookmarks in Chromium

Run the browser rehearsal from the same checkout.

```sh
.venv/bin/python -m scripts.rehearse_recovery --browser
```

Browser mode requires the project's installed Node dependencies and the Chromium version expected by its installed Playwright. It uses the local browser cache, including an explicitly configured `PLAYWRIGHT_BROWSERS_PATH`. A missing dependency produces a failed prerequisite check.

Before backup, the command signs in to a private production build of the source website and reads **Open result** and **Resume practice** from the synthetic enrollment’s **Saved practice** list. After restore, it builds the archived frontend with the restored API’s loopback address and checks the compiled rewrite. A fresh Chromium context signs in using the visible form. It opens each captured path and fragment at the new origin and reloads the page.

The browser checks the submitted result heading, score, total and submitted status. For the unfinished draft it checks that the original answer is visible and selected, the deadline matches and the submit control is available. It never presses that control. A separate API comparison after browsing checks the original enrollment, pinned release and both saved attempts, including their revisions, questions, answers, scores and absolute deadlines.

The command cleans up its temporary profiles, builds, bundle, databases and servers. It prints stage outcomes and exits nonzero on failure. It uses no saved login, screenshots, traces or retained browser report. These rehearsals use synthetic data. A personal backup requires its own recovery check.

Run the opt-in browser fault and cleanup tests with `.venv/bin/python -m pytest -q tests/recovery/test_browser_rehearsal.py`.

## Run a synthetic PostgreSQL recovery rehearsal

Run this from the repository root with the project’s Python dependencies (including psycopg), a local Docker Unix socket and a cached `postgres:16` image.

```sh
.venv/bin/python -m scripts.rehearse_recovery --postgres
```

The command creates a uniquely named container with a temporary data filesystem and a dynamically assigned loopback port. It uses the cached image’s own `pg_dump` and `pg_restore`. It generates a database password for this run and uses a private libpq password file for the host API. No database URL, credentials, existing database or input bundle is required. A missing prerequisite exits nonzero. The command does not pull an image.

The source API creates the same synthetic owner, AI-103 revision 3 enrollment, graded result and unfinished draft as the SQLite rehearsal. Once its writers stop, the backup CLI takes a PostgreSQL snapshot and includes the SQLite certification registry. The rehearsal verifies and extracts the bundle and imports the dump in a single transaction into a separately named database freshly created from `template0`. Database creation refuses an existing target. It drops the source database and removes its registry before starting the archived API with the restored stores.

A pass requires a fresh sign-in as the same owner, the original enrollment and pinned lesson, and both original attempt links. The submitted grade, saved draft answer, revisions and absolute deadlines must match. Stage output identifies where a failure occurred. Normal completion, failure and handled interruption clean up the run-owned container and temporary workspace. After a hard kill or an unavailable Docker daemon, an interrupted container can remain; cleanup errors identify the rehearsal container by name.

### Reopen PostgreSQL-backed bookmarks in Chromium

With the same Docker prerequisites and the installed browser dependencies described above, run both flags together.

```sh
.venv/bin/python -m scripts.rehearse_recovery --postgres --browser
```

Chromium captures **Open result** and **Resume practice** from the source enrollment before backup. After the source database and registry are removed, the archived API checks its active PostgreSQL database name. The rehearsal checks the archived frontend’s compiled API rewrite, then signs in through the visible form in a fresh browser context. Each original bookmark must show the expected work on open and reload. The API then compares the pinned enrollment and both attempts with the evidence saved before backup.

Run the PostgreSQL regression suite with the command below. To run its database-only cases on a machine without Chromium, append `-k 'not postgres_browser'`.

```sh
.venv/bin/python -m pytest -q tests/recovery/test_postgres_rehearsal.py
```

### Rehearse a backup that predates a beta revocation

From the repository root, run the synthetic PostgreSQL rehearsal with the same local Docker, cached image and Python prerequisites as above.

```sh
.venv/bin/python -m scripts.rehearse_beta_postgres_restore
```

The command creates a synthetic owner and a terminal-invited beta learner. It saves a submitted result and an active draft for each in AI-103 revision 3, verifies a real backup, and then revokes the learner on the source. Next it restores the older dump and package registry and retires the disposable source database. The archived API checks that its engine is connected to the destination before serving requests.

For an operator restore, select the destination database and restored registry, and start with `CLOUDFORGE_BETA_INVITES=false`. While paused, verify that beta sign-in and a protected request from the saved beta session return 401. The pause keeps that session in the database. Reconcile access decisions made after the backup before reopening beta. For a later revocation, leave beta disabled and run the following against the restored destination from a checkout of the recorded application commit:

```sh
CLOUDFORGE_BETA_INVITES=false PYTHONPATH=services/api .venv/bin/python -m cloudforge revoke-beta-learner
```

Enter the learner's exact email at the prompt. A newly replayed revocation reports **Beta access revoked.** With libpq still pointed at the destination, confirm the query returns one row with three true values before restarting with beta enabled.

```sh
psql --no-password -X -v ON_ERROR_STOP=1 <<'SQL'
SELECT i.revoked_at IS NOT NULL AS revoked,
       i.code_hash IS NULL AS invitation_cleared,
       NOT EXISTS (SELECT 1 FROM auth_sessions s
                   WHERE s.user_id = i.redeemed_user_id) AS beta_sessions_removed
FROM beta_invitation i
WHERE i.id = 1 AND i.redeemed_user_id IS NOT NULL;
SQL
```

After the restart, the same saved beta session and a fresh beta sign-in must still return 401. The owner signs in afresh and reopens the original result and draft links. The rehearsal also compares both learners' PostgreSQL attempt rows and enrollment ownership before and after the replay, including saved answers, grades, revisions, and deadlines.

Reconciliation is an operator step. Keep a private record of later access decisions and replay them on the destination. The revocation command records the time of the replay on that installation.

## What the bundle preserves

The learner snapshot includes all tables: account credentials and sessions, enrollment pins, saved drafts, frozen private assessment forms, grades, assistance and exposure records, deadlines, study dates, coach sessions and exact result IDs. The registry snapshot includes staged content, private grading blobs, reviews, released versions and activation defaults. The Git archive contains the committed application, built-in CKA releases and their source assets, dependency locks and runbooks. Historical assessment release pins are checked as well as current enrollments.

The manifest records the application commit, schema version, release dependencies, engine, checksums and creation time. It contains no database connection string. All bundle files are private (0600) inside a private directory (0700). These permissions are **not encryption**. Keep the entire bundle on private storage and protect copies made outside this machine. It contains the server's grading keys and authentication state; never publish it as a course export or attach it to a public issue.

The archive excludes untracked and ignored files. It does **not** preserve `.env`, external operator profiles, kubeconfig, Azure credentials, external source-policy files, PostgreSQL roles/ACLs/tablespaces, dependencies, generated builds or cloud/cluster resources. Record any required custom configuration privately and separately. Do not restore old infrastructure approvals as authorization to run a practical again.

## Create a backup

Identify the exact learner database and registry configured for the running app first. Stop its web/API processes and terminal writers, and stop registry publication/activation. The command requires `--writers-stopped` as an **operator assertion**; it does not inspect or stop processes. Each database snapshot is consistent, but there is no distributed transaction across the learner store and registry. Keep both stores quiescent until the command finishes.

Use a checkout whose committed runtime source and schema match that app. Runtime edits or untracked runtime source cause refusal. The command does not stash changes or copy unfinished edits. An older schema requires the matching older application checkout; migration remains a separate, rehearsed operation.

Create a private parent directory and choose a new backup name. From the matching checkout:

```sh
umask 077
mkdir -p "$HOME/CloudForgeBackups"
.venv/bin/python scripts/backup_recovery.py create \
  "$HOME/CloudForgeBackups/before-upgrade-2026-11-26" \
  --sqlite .data/cloudforge.sqlite3 \
  --registry .data/certification-packages.sqlite3 \
  --writers-stopped
```

Substitute the actual configured paths. If there is no package registry, explicitly replace `--registry ...` with `--without-registry`. An enrollment or historical attempt requiring a portable release makes that omission fail. Missing databases are never initialized. SQLite uses its backup API, including committed WAL pages, rather than copying an open database file.

For PostgreSQL, install the project's existing `postgres` dependency and compatible `pg_dump`/`pg_restore` clients separately. Configure libpq locally with `PGHOST`, `PGPORT`, `PGUSER`, a plain database name in `PGDATABASE`, and an operator-owned password file if needed. Do not put credentials in the command or shell history. Replace `--sqlite ...` with `--postgres`. The command exports a read-only repeatable-read snapshot and passes its identifier to `pg_dump`; dependency metadata and the custom-format dump use that same snapshot. PostgreSQL ownership and grants are intentionally excluded from the dump.

The destination must not already exist. Normal failures and interrupts remove only the newly created partial directory. SQLite snapshot attempts are bounded to 60 seconds and external commands to 120 seconds; a large or busy backup may need a different operator procedure. After a hard kill or power loss, a partial directory can remain: use a new name and do not rely on it unless a complete verification succeeds. The manifest is written last as the completion marker. The command checks its completed bundle before reporting success.

## Review beta access after restoring a backup

A restored database uses the password hashes, sessions, beta revocation state, and recovery code digests from its snapshot. An unexpired recovery code in that snapshot may work in the restored installation. Compare the snapshot with subsequent access changes before reopening beta access. With the restored installation isolated, reapply any later revocation and use the [terminal recovery command](../README.md#recover-an-active-beta-learners-password) to replace a pending code. If the learner changed their password after the snapshot, have them complete a fresh reset before reopening access.

## List backups and verify one

From the repository root, supply the directory containing your backups. Use its physical path (on macOS, for example, `/private/tmp`).

```sh
.venv/bin/python -m scripts.backup_inventory "$HOME/CloudForgeBackups"
.venv/bin/python -m scripts.backup_inventory "$HOME/CloudForgeBackups" --verify before-upgrade --json
```

Listing examines direct child directories for a CloudForge manifest or a recognized bundle member such as `application.tar` or `learner.dump`. A malformed or unreadable completion manifest is also reported. Unrecognizable empty directories have no completion or payload marker. The command reads at most 1 MiB of manifest data plus one overflow-detection byte per candidate. It sorts usable dates newest first in UTC, then shows undated candidates. Every listing says **integrity not checked**. The displayed engine, commit and registry flag come from the manifest.

Pass a single child name to verify that bundle. The command checks ownership, permissions, links and file names before copying the bundle into private scratch space and running the existing integrity verifier. Allow space for one copy in `TMPDIR` (default `/tmp`). The copy is removed on return. PostgreSQL dump verification requires a compatible local `pg_restore`. A successful result describes bundle integrity. Use a recovery rehearsal to establish sign-in and continuity of saved work.

Either command accepts `--json`. Version 1 returns `version`, a `bundles` array and a nullable `error`. Each row includes `name`, `created_at`, `engine`, `application_commit`, `registry`, `metadata`, `integrity` and a diagnostic `detail`. Missing or unusable display fields are null. Metadata states are `listed`, `incomplete`, `invalid`, `unsupported` and `inaccessible`. Integrity states are `not_checked`, `verified`, `failed` and `unavailable`. A completed listing exits zero even with incomplete candidates. A directory error or unsuccessful explicit check exits nonzero.

## Verify and restore into a separate directory

```sh
.venv/bin/python scripts/backup_recovery.py verify \
  "$HOME/CloudForgeBackups/before-upgrade-2026-11-26"

.venv/bin/python scripts/backup_recovery.py restore \
  "$HOME/CloudForgeBackups/before-upgrade-2026-11-26" \
  /private/tmp/cloudforge-recovery-rehearsal
```

Choose a new destination on your platform with an existing parent directory. Verification checks the exact file inventory, private permissions, checksums, archive safety and application revision, schema agreement, SQLite integrity/foreign keys, registry blob digests and referenced course releases. PostgreSQL verification additionally reads the dump's table of contents with `pg_restore`. Checksums detect damage; they do not authenticate a bundle from someone else. Only restore your own trusted backups.

Restoration first copies and re-verifies the bundle, then extracts only regular files and directories. Links, special files, traversal paths and embedded data/configuration directories are rejected. The destination contains:

```text
backup/                         retained, verified bundle
application/                    matching committed source, without Git metadata
  .data/cloudforge.sqlite3       SQLite learner copy, when applicable
  .data/learner.dump             PostgreSQL dump, when applicable
  .data/certification-packages.sqlite3  registry, when included
```

The command does not load PostgreSQL data into a server. For a PostgreSQL rehearsal, use a new, uniquely named local database and compatible PostgreSQL tools. After configuring libpq for the intended disposable server, the following fails if the database already exists and does not use `--clean`:

```sh
set -eu
createdb --no-password --template=template0 cloudforge_recovery_rehearsal_20261126
pg_restore --no-password --single-transaction --exit-on-error --no-owner --no-acl \
  --dbname=cloudforge_recovery_rehearsal_20261126 \
  < /private/tmp/cloudforge-recovery-rehearsal/application/.data/learner.dump
```

This is an explicit operator step, not an automatic side effect of browsing or verifying a backup. Use a private database URL for this new database when starting the restored app. Do not point it at the original learner database.

## Invalidate restored sessions before starting the API

Keep the restored API stopped. Configure `CLOUDFORGE_DATABASE_URL` for the restored learner database and run the command from a checkout that includes it. Supply the matching absolute SQLite filename or PostgreSQL database name as the final argument.

```sh
# SQLite example with the restored file from the extraction step.
restore_db=/private/tmp/cloudforge-recovery-rehearsal/application/.data/cloudforge.sqlite3
CLOUDFORGE_DATABASE_URL="sqlite:///$restore_db" PYTHONPATH=services/api \
  .venv/bin/python -m cloudforge invalidate-restored-sessions "$restore_db"

# PostgreSQL example after setting CLOUDFORGE_DATABASE_URL privately for the destination.
PYTHONPATH=services/api .venv/bin/python -m cloudforge invalidate-restored-sessions \
  cloudforge_recovery_rehearsal_20261126
```

The command prints the number of session rows it removed, including anonymous and expired sessions. A repeat invocation before starting the API reports zero. Everyone signs in afresh using their existing credentials. The command preserves saved work, accounts, and invitation and revocation state.

Keep beta disabled during restore verification. Replay access decisions made after the backup, including later learner revocations, before reopening beta. Reconcile any outstanding invitations separately with the existing operator commands. Start the API with beta disabled, verify an old session is denied, and use a fresh owner sign-in to reopen the original saved work. [Beta operator commands](../README.md#invite-a-second-learner-locally)

## Rehearse application recovery

**Bundle integrity checked** does not mean **application recovery verified**. Restore into the separate destination, review the recorded commit, and install dependencies from its lockfiles using the normal setup instructions. The restored source is an archive, not a Git checkout; obtain a checkout of the recorded commit before using it as the source for a later backup.

Before starting a rehearsal, explicitly set `CLOUDFORGE_DATABASE_URL` to the restored learner copy and `CLOUDFORGE_PACKAGE_REGISTRY` to the restored registry path. If the bundle has no registry, use an absent path inside the restored `.data` directory. Clear any inherited configuration pointing at the personal app. Use separate free `CLOUDFORGE_WEB_PORT` and `CLOUDFORGE_API_PORT` values and matching origins. Never reuse the other session's build directory, ports or database.

In that disposable copy, sign in and reopen representative **original** links: a submitted grade, saved draft, enrollment, historical course release, active coach session and study-plan date. Confirm the same IDs, frozen questions, assistance labels, scores and deadlines. Record the bundle commit, restore destination, checks performed and actual result privately. Opening the app may update sign-in bookkeeping or expire elapsed assessments. Deadlines retain their original wall-clock values; backup and restore do not pause timers.

Keep the original bundle unchanged. In-place recovery and live cutover are not automated. Preserve any writes made since the backup before deciding how to reconcile them. Follow [enrollment migration and recovery](ENROLLMENT_MIGRATION.md) for a separately rehearsed schema upgrade. Automated scheduling, encryption, off-device replication, retention pruning and SQLite↔PostgreSQL conversion are not implemented.

## Verification development

`npm run test:api` includes disposable SQLite roundtrips and refusal cases. The additional PostgreSQL test requires **two empty, dedicated databases**, client tools on `PATH`, `CLOUDFORGE_BACKUP_TEST_POSTGRES_URL` and `CLOUDFORGE_BACKUP_TEST_POSTGRES_RESTORE_DB`. Both names must start with `cloudforge_test_backup`; the test refuses existing tables and does not delete them. It compares every table after a real dump/restore and reopens an exact assessment link. Hosted CI skips this optional case unless configured; record real PostgreSQL rehearsal results separately.

Implementation references: [Python SQLite backup API](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Connection.backup), [PostgreSQL 16 pg_dump and exported snapshots](https://www.postgresql.org/docs/16/app-pgdump.html), [PostgreSQL 16 pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html).
