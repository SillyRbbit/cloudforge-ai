# Local environment checker

Run `npm run doctor` from your checkout to inspect local prerequisites. Doctor reports observations and guidance; it does not install dependencies, fix configuration, initialize or migrate a database, start CloudForge, stop an existing process, or run a lab preflight.

```sh
npm run doctor
npm run --silent doctor -- --json
```

The second form suppresses npm's script banner so stdout contains only JSON. The checker itself needs a Python 3.11+ launcher with its standard library, but no installed application packages. Without npm/Node, use:

```sh
python3 -B scripts/local_doctor.py --json
```

The setup guide's **Review a local doctor report** displays saved JSON entirely in the browser. Imported observations remain unauthenticated snapshots, separate from preparation notes and practical evidence. [Viewer behavior, validation and clearing](DOCTOR_REPORT_VIEWER.md)

Use `--project /path/to/checkout` to inspect a different checkout. `--python /path/to/python` explicitly selects the interpreter whose version and installed distributions are inspected; otherwise doctor uses that checkout's `.venv/bin/python`. An override does not change the application launcher or create a virtual environment. Relative configuration paths are interpreted against the selected checkout, matching the normal launcher's working directory.

## Status and exit codes

| Status | Meaning |
| --- | --- |
| `passed` | The specific local observation succeeded, such as matching a declared version or reading the schema marker. |
| `failed` | A required component is missing, a known incompatibility was found, or an input/format is invalid. |
| `advisory` | An observation needs context: an occupied port, an absent first-use database, an older schema, or an optional tool that is not installed. |
| `not_checked` | The observation could not be established or is deliberately outside scope. This never means verified. |

Exit **1** means at least one failed check. Exit **2** means no failures were established, but at least one required local check remains unverified. Exit **0** means neither condition was found; advisories and optional unverified lab checks can still exist. A zero exit does not certify a working application, a complete backup, a practical environment, or a certification outcome. A first-use checkout can have no learner database or registry; doctor reports that absence without creating either.

## Versions and dependencies

- Python requirements and runtime dependencies come from `services/api/pyproject.toml`. When the configured database uses PostgreSQL, its declared `postgres` optional dependencies are also inspected, without connecting to a database.
- Node requirements come from `package.json`. Workspace and frontend dependencies, including the development tools declared for this checkout, are checked using `package.json` and `apps/web/package.json`. Workspace-local installations take precedence over hoisted packages.
- The checker supports the repository's numeric version constraints (`>=`, `<=`, `>`, `<`, `==`, `!=`, comma-separated Python comparisons and exact npm versions). Unsupported ranges, prerelease strings or malformed metadata remain unverified. It does not silently treat an unknown constraint as compatible.
- The README recommends the tested development versions; the manifests define the compatibility constraints doctor evaluates. Dependency metadata is not an import test, native-library check, package integrity audit, transitive dependency solver or production build.

Only two kinds of short child probes run: the selected Python interpreter reads its own version and distribution metadata, and Node reports its version. Each probe has a three-second timeout. They receive an allowlisted environment; cloud credentials, database URLs, `PYTHONPATH` and `NODE_OPTIONS` are not forwarded. Child diagnostics and unrecognized version strings are not echoed. Python runs with isolation and bytecode writing disabled. Optional lab executables are only located, never executed.

## Filesystem, ports and databases

Free, used and total bytes are measured on the selected checkout's filesystem. There is no invented minimum capacity or GPU-storage requirement. An unavailable filesystem is reported as not checked.

API and web ports use `CLOUDFORGE_API_PORT` and `CLOUDFORGE_WEB_PORT`, or defaults read from `scripts/dev.mjs`. Both must be distinct integers from 1025 through 65535. Doctor briefly attempts a TCP bind on `127.0.0.1`, then closes its socket without listening or connecting. A refused bind is advisory: it can be your existing app or another process. Doctor does not identify ownership, send an HTTP request, contact an existing service or reserve future availability. Permission errors and sandbox restrictions leave availability unverified.

`CLOUDFORGE_DATABASE_URL` selects the learner store; absent configuration uses `.data/cloudforge.sqlite3`. For supported local `sqlite:///` and `sqlite+pysqlite:///` file URLs, the checker reads only the schema marker and compares it with the checkout's declared `SCHEMA_VERSION`. A newer or invalid marker fails; an older marker is advisory and needs a separately rehearsed upgrade. SQLite URI options, in-memory databases and other unsupported URL forms remain unverified. Database URLs, file paths and learner values are not printed.

SQLite files are opened with `mode=ro`, query-only connections and bounded reads. Missing files are not initialized. Symlinks and special files at the database filename are refused. Active WAL databases are read using normal SQLite locking and their committed WAL, not `immutable=1`. Both readable WAL sidecars must already exist; otherwise doctor leaves the check unverified rather than creating them or reading potentially stale data. SQLite may participate in the existing shared-memory reader bookkeeping, but doctor makes no learner-data writes, checkpoint or journal-mode change. An inaccessible or locked database remains unverified.

`CLOUDFORGE_PACKAGE_REGISTRY` selects the separate registry, defaulting to `.data/certification-packages.sqlite3`. Doctor checks the application's private-file requirements and its declared SQLite application ID/store version. It does not read grading blobs, enumerate learner enrollments, verify release digests or prove course activation. A recognized format is not a full registry integrity check. An absent registry leaves portable-course availability unverified; built-in CKA content is separate.

PostgreSQL connectivity and schema are always **not checked** in this increment. No PostgreSQL driver is imported to establish a connection, no authentication is attempted, and connection details are not printed. Database configuration is classified only far enough to select the appropriate local checks.

Before any manual initialization, migration or recovery, follow [backup and recovery](BACKUP_RECOVERY.md) and [enrollment migration](ENROLLMENT_MIGRATION.md). Doctor performs none of those operations.

## Optional lab tools

The report separates `kubectl`, Helm, Azure CLI and Docker availability from local coursework prerequisites. For kubectl it honors `CLOUDFORGE_KUBECTL`, then PATH, then the fallback declared by the existing application renderer. Other tools are located on PATH. Doctor does not invoke these executables, query a Docker daemon, read kubeconfig/operator profiles, inspect Azure credentials, discover a cluster or check permissions, quotas or cloud resources.

Finding a tool establishes only that an executable is present. Missing optional tools do not block ordinary local coursework. Practical requirements and any GPU statements remain in [reviewed setup guidance](LAB_SETUP.md); doctor does not invent them. Live verification still belongs to the existing explicitly authorized terminal workflow.

## JSON contract

Version 1 emits one object with `format_version`, `checked_at` (UTC), `scope: "local_observations_only"`, `exit_code`, `counts` for all four statuses, and `checks`. Each check contains:

```json
{
  "id": "port.api",
  "category": "local",
  "required": true,
  "status": "passed",
  "summary": "A temporary TCP bind succeeded at 127.0.0.1:8000.",
  "details": {"host": "127.0.0.1", "port": 8000, "state": "free"},
  "guidance": "The probe was closed without listening or connecting. This identifies no application and reserves no future availability.",
  "documentation": ["docs/LOCAL_DOCTOR.md"]
}
```

This example is illustrative, not evidence about your machine. Check IDs are stable for a given declared component; dependency IDs follow package names and the selected backend changes the database check ID. Consumers should use IDs/statuses, tolerate additional checks and details, and not parse prose or assume a fixed row count. Categories are `local` and `optional_lab`. A required `not_checked` check makes the report incomplete, even when other rows pass. No full filesystem paths, credentials, subprocess transcripts, source answers or learner records are included. The report is printed only; any redirection to a file is an explicit caller action.

## Verification

`services/api/tests/test_local_doctor.py` covers version declarations, missing tools/packages, unsupported constraints, disposable loopback sockets, inaccessible paths, subprocess timeouts and output sanitization. SQLite fixtures cover earlier/current/future schemas, committed WAL, absent sidecars, exclusive locks, foreign files, views, symlinks and registry permissions/format. A synthetic learner and real package-store fixture retain identical database bytes after inspection and reopen the original assessment deadline. PostgreSQL configuration is tested with connection attempts forbidden. The checker changes no API contract and creates no learning evidence. The separate report viewer does not execute it or verify the local environment.

See [IMPLEMENTATION_STATUS.md](../IMPLEMENTATION_STATUS.md) for actual results and limitations. Implementation references: [SQLite read-only URI connections](https://docs.python.org/3.12/library/sqlite3.html#how-to-work-with-sqlite-uris) and [SQLite WAL read-only behavior](https://www.sqlite.org/wal.html#read_only_databases).
