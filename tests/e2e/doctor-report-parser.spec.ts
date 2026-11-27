import { test, expect } from '@playwright/test';
import { DoctorReportError, MAX_REPORT_BYTES, MAX_REPORT_CHECKS, parseDoctorReport } from '../../apps/web/lib/doctor-report';
import { genuineDoctorReport, syntheticDoctorReport } from './doctor-report-fixture';

test('parses genuine disposable doctor output without changing its observations', () => {
  const source = genuineDoctorReport();
  const original = JSON.parse(source);
  const parsed = parseDoctorReport(source);
  expect(parsed.checkedAt).toBe(original.checked_at);
  expect(parsed.counts).toEqual(original.counts);
  expect(parsed.exitCode).toBe(original.exit_code);
  expect(parsed.checks.map(check => check.id)).toEqual(original.checks.map((check: { id: string }) => check.id));
  expect(parsed.checks.find(check => check.id === 'database.sqlite')?.status).toBe('advisory');
  expect(parsed.checks.find(check => check.id === 'lab.environment')?.status).toBe('not_checked');
});

const invalidCases: [string, (value: any) => void, RegExp][] = [
  ['unsupported format', value => value.format_version = 2, /Unsupported report format/],
  ['missing format', value => delete value.format_version, /Unsupported report format/],
  ['wrong scope', value => value.scope = 'verified_cloud', /local observations only/],
  ['missing timestamp', value => delete value.checked_at, /valid UTC observation time/],
  ['timestamp type', value => value.checked_at = 42, /valid UTC observation time/],
  ['missing timezone', value => value.checked_at = '2026-01-15T12:30:45', /valid UTC observation time/],
  ['rolled-over date', value => value.checked_at = '2026-02-30T12:30:45Z', /invalid observation date/],
  ['invalid hour', value => value.checked_at = '2026-01-15T24:30:45Z', /invalid observation date/],
  ['missing checks', value => delete value.checks, /between 1 and 256/],
  ['empty checks', value => value.checks = [], /between 1 and 256/],
  ['excessive checks', value => value.checks = Array(MAX_REPORT_CHECKS + 1).fill(value.checks[0]), /between 1 and 256/],
  ['duplicate IDs', value => value.checks[1].id = value.checks[0].id, /duplicate check IDs/],
  ['oversized ID', value => value.checks[0].id = 'x'.repeat(161), /160 characters/],
  ['control in ID', value => value.checks[0].id = 'check\u0000hidden', /control characters/],
  ['invalid status', value => value.checks[0].status = 'verified', /unsupported status/],
  ['invalid category', value => value.checks[0].category = 'cloud', /unsupported category/],
  ['invalid requirement', value => value.checks[0].required = 'true', /requirement flag/],
  ['required optional check', value => value.checks[1].required = true, /Optional lab checks/],
  ['oversized summary', value => value.checks[0].summary = 'x'.repeat(2001), /2,000 characters/],
  ['missing guidance', value => delete value.checks[0].guidance, /summary and guidance/],
  ['non-object details', value => value.checks[0].details = [], /details object/],
  ['wrong docs type', value => value.checks[0].documentation = 'https://example.com', /documentation list/],
  ['oversized docs list', value => value.checks[0].documentation = Array(17).fill('docs/LOCAL_DOCTOR.md'), /documentation list/],
  ['missing totals', value => delete value.counts, /totals do not match/],
  ['contradictory totals', value => value.counts.failed = 4, /totals do not match/],
  ['string totals', value => value.counts.passed = '1', /totals do not match/],
  ['contradictory exit', value => value.exit_code = 2, /exit code does not match/],
];
for (const [name, mutate, message] of invalidCases) test(`rejects ${name} without partial success`, () => {
  const value = syntheticDoctorReport(); mutate(value);
  expect(() => parseDoctorReport(JSON.stringify(value))).toThrow(message);
});

test('rejects malformed JSON, non-objects and oversized UTF-8 input', () => {
  for (const source of ['{', 'null', '[]', 'true']) expect(() => parseDoctorReport(source)).toThrow(DoctorReportError);
  const value = { ...syntheticDoctorReport(), extra: '界'.repeat(MAX_REPORT_BYTES / 2) };
  expect(() => parseDoctorReport(JSON.stringify(value))).toThrow(/256 KiB/);
});

test('accepts additive checks and fields, recomputes counts, and handles all exit codes', () => {
  const value = syntheticDoctorReport();
  value.checks[0].id = 'future.component';
  Object.assign(value, { future_metadata: { arbitrary: true } });
  Object.assign(value.checks[0], { future_field: 'ignored' });
  value.checks[0].status = 'advisory'; value.counts.passed = 0; value.counts.advisory = 1;
  expect(parseDoctorReport(JSON.stringify(value)).counts.advisory).toBe(1);
  value.checks[0].status = 'not_checked'; value.counts.advisory = 0; value.counts.not_checked = 2; value.exit_code = 2;
  expect(parseDoctorReport(JSON.stringify(value)).exitCode).toBe(2);
  value.checks[0].status = 'failed'; value.counts.not_checked = 1; value.counts.failed = 1; value.exit_code = 1;
  expect(parseDoctorReport(JSON.stringify(value)).exitCode).toBe(1);
  expect(parseDoctorReport(JSON.stringify(value)).checks[0].id).toBe('future.component');
});

test('flags future timestamps without authenticating old or recent observations', () => {
  const value = syntheticDoctorReport();
  const time = Date.parse(value.checked_at);
  expect(parseDoctorReport(JSON.stringify(value), time - 1).future).toBe(true);
  expect(parseDoctorReport(JSON.stringify(value), time).future).toBe(false);
  expect(parseDoctorReport(JSON.stringify(value), time + 365 * 86400_000).checkedAt).toBe(value.checked_at);
  value.checked_at = '2024-02-29T00:00:00Z';
  expect(parseDoctorReport(JSON.stringify(value)).checkedAt).toBe(value.checked_at);
});

test('never follows imported paths and bounds display details without retaining unknown objects', () => {
  const value = syntheticDoctorReport();
  value.checks[0].documentation = ['javascript:alert(1)', '//example.com', 'file:///etc/passwd', '__proto__',
    'docs/../README.md', 'docs/LOCAL_DOCTOR.md', 'docs/LOCAL_DOCTOR.md'];
  Object.assign(value.checks[0].details, { nested: { secret: 'ignored' }, huge: 'x'.repeat(2001), nil: null, yes: true });
  const parsed = parseDoctorReport(JSON.stringify(value));
  expect(parsed.checks[0].documentation).toEqual([{ label: 'Local doctor instructions',
    href: 'https://github.com/SillyRbbit/cloudforge-ai/blob/d898b20cd7e58d8ba0035b26ba4ff7b3889d9bad/docs/LOCAL_DOCTOR.md' }]);
  expect(parsed.checks[0]).toMatchObject({ omittedLinks: true, omittedDetails: true });
  expect(JSON.stringify(parsed)).not.toContain('secret');
  value.checks[0].details = Object.fromEntries(Array.from({ length: 30 }, (_, i) => ['key' + i, 'value']));
  expect(parseDoctorReport(JSON.stringify(value)).checks[0].details).toHaveLength(24);
});
