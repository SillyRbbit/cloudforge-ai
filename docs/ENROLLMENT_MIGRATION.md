# Upgrading CKA learner history to schema 20

Schema 21 adds a fixed adapter ID and revision to existing timed live practicals. A pre-upgrade attempt resolves to `cka-kubernetes-practical` revision 1. Its original fields, related event rows and deadlines carry over. The read-only comparison script below also accepts a schema-20 backup and a separately migrated schema-21 copy. [Timed practical guide](../labs/cka-local/practical/README.md)

The existing CKA URLs resolve the signed-in owner’s CNCF / CKA / v1.37 enrollment. All earlier result and activity IDs still work, including links saved in study plans, coach sessions, notes and live-lab history. The original score, server deadline, draft revision and frozen assessment form stay with the same record. An active timer continues to run during maintenance.

## What changes on disk

- Each existing owner gets one CKA enrollment. Its ID equals the former owner key so deterministic entry IDs and deep links survive. The database enforces this ID convention for the legacy edition and one enrollment per owner and edition. New owner setup creates its enrollment in the same transaction.
- Learner-owned roots now have a required foreign key to the enrollment. Composite keys and uniqueness rules use that enrollment for completions, drafts, study plans, course positions, idempotency and attempt numbering. Child answers, checked results and live events retain their parent IDs. Authentication, sessions and login limits belong to the account.
- The enrollment records the CKA pack revision available at enrollment or cutover. Historical quiz and final records get a separate nullable package revision derived from their own frozen inputs. Incomplete provenance stays unknown. Contradictory recorded provenance stops the migration. Existing fixture, grader and source revisions keep their original meaning.
- Legacy CKA entry points select the CKA edition server-side. A saved ID from a second enrollment returns 404 on those routes. The terminal verifier uses the same edition boundary. The separate certification registry, existing pack publication behavior and public CKA API shapes continue to work. Phase 4 adds [the catalog and course switching](COURSE_SWITCHING.md). An existing portable enrollment stays on its chosen release.

## Operator procedure

1. Identify the database actually used by each demo instance. Stop its web and API processes, pause terminal lab commands and acquire exclusive use of its learner database. Keep the matching application revision available for recovery.
2. Take a private backup. The [backup and recovery operator tool](BACKUP_RECOVERY.md) captures the learner database, separate certification registry and matching committed source; it refuses in-place restoration. Use SQLite’s backup facility to include committed WAL contents, or PostgreSQL’s `pg_dump -Fc` against the selected learner database. Rehearse restoring it into a separate database, check integrity and record representative historical result links before cutover.
3. Point `CLOUDFORGE_DATABASE_URL` at the restored database first. From the checkout run the following command. Run it twice to verify repeat initialization.

   ```sh
   PYTHONPATH=services/api .venv/bin/python -m cloudforge init-db
   ```

4. On SQLite, compare the original backup with the upgraded copy. This query-only check compares counts and both directions of the original column projections, maps the old owner key to enrollment, and checks enrollment attribution, integrity and foreign keys.

   ```sh
   .venv/bin/python scripts/check-enrollment-upgrade.py /path/to/before.sqlite3 /path/to/upgraded.sqlite3
   ```

   On PostgreSQL the migration runs as one transaction under the schema advisory lock and locks existing learner tables during the transfer. The two-engine migration regression compares every original column, verifies the resulting keys and constraints, injects a failure before the version change, retries, and reopens the original API URLs against a restarted engine. The API test harness requires a disposable PostgreSQL database. See the [test setup](../README.md).

5. With the intended database still quiescent, repeat the rehearsed upgrade there. Verify original records before starting the services. Sign in and reopen the historical links. For SQLite use `--after-signin` to exclude the two authentication bookkeeping tables from the post-login comparison.

Older supported schemas run their intervening migrations first. Unknown schema versions, conflicting ownership links, contradictory release identities and unsupported SQLite root definitions stop the transaction. Investigate the named record or schema object on a copy. To roll back before accepting new writes, restore the verified backup with its matching application version; keep the failed candidate for diagnosis. After accepting learner writes, preserve them and reconcile them or apply a forward repair before restoring a backup.

[Implementation and verification record](../IMPLEMENTATION_STATUS.md)
