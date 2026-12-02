# Private beta backup and restore rehearsal

This rehearsal starts a synthetic owner and beta learner on loopback, captures a backup, then revokes the learner on the source. It checks that a separate restore preserves both accounts’ work and that the operator can reapply the later revocation before enabling beta access. It uses SQLite and the built-in CKA release. [Backup format and recovery procedure](BACKUP_RECOVERY.md) · [Private beta access design](PRIVATE_BETA_ACCESS.md)

## Run the rehearsal

From the repository root, with the project’s Python dependencies installed and the committed runtime source clean, run:

```sh
.venv/bin/python -m scripts.rehearse_beta_restore
```

The command accepts no database, bundle, or credential arguments. It creates a private temporary workspace and chooses free loopback ports. The source API stops before the bundle is created. The restored API runs from the archived source and uses the restored database. The command supplies the two synthetic passwords and the invitation code internally and prints stage outcomes. The workspace and servers are cleaned up when the command exits or handles an interrupt.

Expect these lines and exit status 0:

```text
PASS Source owner and invited beta learner save separate results and drafts
PASS Quiescent pre-revocation backup verified
PASS Operator revokes beta access on the source after backup
PASS Separate restore preserves both accounts and their original work
PASS Beta disabled denies a restored session and fresh beta sign-in
PASS Operator reapplies revocation before enabling beta access
PASS Beta enabled still denies the revoked learner and the owner reopens original work
SQLite private beta restore passed using synthetic data.
```

The first stage uses the real invitation command. Both accounts submit a CKA attempt and save a different exercise draft. They each reopen their work and receive HTTP 404 for the other account’s attempt. Read-only SQLite comparisons check that account and enrollment IDs, saved grades, frozen answers, dates, and draft contents match after restore and after reconciliation. The restored learner’s records are checked through their enrollment while their API access is blocked.

With beta disabled, the restored pre-revocation session row is still present. Its cookie and a fresh password sign-in both receive HTTP 401. The rehearsal applies revocation to the restored database while its API is stopped, verifies the revocation marker and removal of the learner’s session rows, then restarts with beta enabled. The former cookie and password still receive HTTP 401. A fresh owner session reopens the original result and draft and receives HTTP 404 for the learner’s attempt.

## Reconcile a later revocation on a restored copy

The backup reflects the access state when it was taken. Keep the restored installation on loopback with `CLOUDFORGE_BETA_INVITES=false` until you compare the snapshot with later operator decisions. Keep the original bundle intact. Use a separate destination and the exact source restored from that bundle. [Backup restoration commands](BACKUP_RECOVERY.md#verify-and-restore-into-a-separate-directory)

To reapply a verified earlier revocation on the restored SQLite copy, stop that copy’s app and use absolute paths to the original checkout and restored application. For example, with `checkout` and `restored_app` set to those paths:

```sh
(
  cd "$restored_app/services/api" || exit 1
  CLOUDFORGE_BETA_INVITES=false \
  CLOUDFORGE_DATABASE_URL="sqlite:///$restored_app/.data/cloudforge.sqlite3" \
  "$checkout/.venv/bin/python" -m cloudforge revoke-beta-learner
)
```

Enter the affected learner’s exact email at the prompt. Expect `Beta access revoked.` or `Beta access was already revoked.` Only reopen beta access after access decisions have been reconciled on the restored copy. Verify the affected learner is denied and the owner can reopen the original work.

## Limits and follow-up

The beta flag controls sign-in and protected requests. It leaves stored sessions in place while beta is paused. Reopening a restored copy without reapplying a later revocation could therefore restore access. The operator must obtain later access decisions from a trusted record outside the bundle. The rehearsal reapplies a known decision, and it provides no reconciliation for unrelated writes made after the backup. Assessment deadlines retain their original wall-clock values.

A snapshot can also contain a still-valid recovery code captured before consumption or revocation. Follow the [beta access recovery guidance](BACKUP_RECOVERY.md#review-beta-access-after-restoring-a-backup) before reopening access. A separate rehearsal is needed to verify invalidation of the restored code and affected sessions. This rehearsal uses synthetic SQLite data and the loopback API. Browser, PostgreSQL beta restore, and live cutover are separate verification cases.

Run the integration and fault checks with:

```sh
PYTHONPATH=services/api .venv/bin/python -m pytest -q services/api/tests/test_beta_restore_rehearsal.py
```
