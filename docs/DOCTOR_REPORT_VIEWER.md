# Review a local doctor report

Open **Certification catalog → View setup guide → Review a local doctor report** for a reviewed release. In a separate project terminal, run:

```sh
npm run --silent doctor -- --json
```

Save that JSON output to a file, then select it with **Doctor JSON file**. If redirecting output, choose an unused filename rather than overwriting a report. The browser reads the selected file locally; it does not upload it, execute its text, run doctor or inspect the host. The [terminal checker](LOCAL_DOCTOR.md) remains an explicit operator command.

## Meaning and lifetime

**Imported terminal observations** cannot be authenticated by this browser. The viewer cannot establish which machine produced the report, whether its contents are accurate, or whether observations remain current. It displays the stated UTC time and warns if that time is in the future relative to the browser clock. No timestamp establishes freshness.

Counts are recomputed from validated rows. Passed, failed, advisory and not checked remain distinct. Local prerequisites are separate from optional lab-tool observations. Expand a finding for imported guidance, primitive details and reviewed documentation links. Exit 0 does not establish that the app or a practical environment works. Installed tools do not establish permissions or GPU requirements. Reports have no binding to a course release; reviewed course metadata remains authoritative for setup guidance.

Preparation notes remain self-reported. Imported rows never become learner evidence, practical-verifier results, execution approval or a course-readiness gate. Existing lab observations remain on their original run pages.

Reports exist only in component memory. **Clear report** removes the report/error and focuses the file picker. Closing the viewer or guide, filtering its course out, changing its release, leaving the catalog or refreshing discards it. Escape inside the viewer closes it and restores trigger focus; a subsequent Escape closes the guide. Pending reads cannot repopulate a cleared/closed viewer or overwrite a newer selection. No browser storage or learner database is used.

## Validation and limits

The viewer accepts the existing doctor format version 1 with `scope: "local_observations_only"`; the CLI contract is unchanged.

- Files are limited to 256 KiB, checked before reading and against UTF-8 source size during parsing.
- Reports need 1–256 checks with unique, nonempty IDs of at most 160 characters and no control characters.
- Known categories/statuses, Boolean requirement flags, summaries, guidance strings and details objects are required. Optional lab checks cannot declare themselves required.
- Summaries/guidance are limited to 2,000 characters. Documentation allows up to 16 paths of at most 256 characters each.
- `checked_at` must be a real UTC ISO date/time with up to six fractional digits. Missing, malformed and rolled-over dates are rejected; future times display a warning.
- Supplied totals must match recomputed counts. Any failed check requires exit 1; otherwise a required unchecked check requires exit 2; otherwise the code must be 0. Contradictions reject the entire report.

Additional fields and check IDs are tolerated. Unknown objects are not retained. Up to 24 primitive details per check are displayed, with keys limited to 128 characters and string values to 2,000. Nested or oversized details are omitted with a notice. These are display limits, not environmental requirements.

Imported strings render as text. Imported URLs never directly become link destinations. Documentation uses an exact allowlist in `apps/web/lib/doctor-report.ts`, pinned to reviewed commit `d898b20cd7e58d8ba0035b26ba4ff7b3889d9bad`. Unrecognized paths are omitted with a notice. GitHub links open only when selected and may require repository access.

## Verification

The parser tests use genuine CLI output from a disposable checkout and explicitly synthetic malformed, contradictory, oversized, future and malicious cases. The CLI fixture copies repository declarations, reads existing dependency metadata, uses disposable port probes and absent disposable database paths, and verifies that no files appeared.

Browser tests cover production desktop/emulated mobile layouts, keyboard/focus controls, errors, inert text/links, delayed-file races, release upgrades, unknown releases, clearing and service restarts. They check requests/storage, compare learner-table hashes excluding authentication bookkeeping, and reopen the saved assessment with its original deadline. Catalog, setup-guide and course-switching journeys supply existing regression coverage. See [actual results and limitations](../IMPLEMENTATION_STATUS.md).
