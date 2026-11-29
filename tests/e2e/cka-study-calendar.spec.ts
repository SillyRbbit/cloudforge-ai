import { readFile } from 'node:fs/promises';
import type { Page, TestInfo } from '@playwright/test';
import { buildStudyCalendar, serializeStudyCalendar } from '../../apps/web/lib/study-calendar';
import type { StudyPlan } from '../../apps/web/lib/types';
import { expect, test } from './coach-fixture';
import { learnerState } from './learner-database';
import { account, setupOwner } from './learner-fixture';

// Independent reader for the subset of RFC 5545 that a study-plan snapshot uses.
function decode(content: string) {
  expect(content.replaceAll('\r\n', '')).not.toMatch(/[\r\n]/);
  for (const line of content.split('\r\n')) expect(Buffer.byteLength(line)).toBeLessThanOrEqual(75);
  const unfolded = content.replace(/\r\n[ \t]/g, '');
  expect(unfolded).toMatch(/^BEGIN:VCALENDAR\r\n/);
  expect(unfolded).toMatch(/END:VCALENDAR\r\n$/);
  return Array.from(unfolded.matchAll(/BEGIN:VEVENT\r\n([\s\S]*?)END:VEVENT\r\n/g), match => {
    const props: Record<string, string> = {};
    for (const line of match[1].trimEnd().split('\r\n')) {
      const colon = line.indexOf(':');
      props[line.slice(0, colon)] = line.slice(colon + 1);
    }
    expect(props.DTSTAMP).toMatch(/^\d{8}T\d{6}Z$/);
    return {
      title: props.SUMMARY.replace(/\\([\\;,nN])/g, (_, char: string) => char.toLowerCase() === 'n' ? '\n' : char),
      uid: props.UID, start: props['DTSTART;VALUE=DATE'], end: props['DTEND;VALUE=DATE'], duration: props.DURATION,
    };
  });
}

const downloadName = 'Download study calendar (.ics)';
async function snapshot(page: Page, info: TestInfo, label: string) {
  const button = page.getByRole('button', { name: downloadName });
  await button.focus();
  await expect(button).toBeFocused();
  const [file] = await Promise.all([page.waitForEvent('download'), button.press('Enter')]);
  expect(file.suggestedFilename()).toBe('cloudforge-cka-study-plan.ics');
  const path = info.outputPath(label + '.ics');
  await file.saveAs(path);
  return readFile(path, 'utf8');
}

test('calendar encoding preserves titles, UTF-8 boundaries and all-day dates', () => {
  const title = 'Review: audio, booth; path\\B\r\n' + '音🎵'.repeat(32);
  const dates = ['2024-12-31', '2025-03-09', '2024-02-29', '0099-12-31', '9999-12-31'];
  const text = serializeStudyCalendar(dates.map((scheduled_date, index) => ({
    id: 'event-' + index, title, scheduled_date,
  })), new Date('2025-01-01T09:12:34.567-06:00'));
  expect(text).toContain('DTSTAMP:20250101T151234Z');
  expect(text).toContain('SUMMARY:Review: audio\\, booth\\; path\\\\B\\n');
  expect(text).toContain('\r\n ');
  const events = decode(text);
  expect(events.map(event => event.end)).toEqual(['20250101', '20250310', '20240301', '01000101', undefined]);
  expect(events[4].duration).toBe('P1D');
  expect(events.map(event => event.title)).toEqual(dates.map(() => title.replace('\r\n', '\n')));
});

test('an identical stored ID in CKA and Terraform has a different calendar UID', () => {
  const id = 'a026c077-ee68-4db8-9d3a-0cfabf9813d9';
  const scheduled_date = '2025-03-10';
  const title = 'Shared example';
  const [cka] = decode(serializeStudyCalendar([{ id, scheduled_date, title }], new Date()));
  const [terraform] = decode(buildStudyCalendar([{ id, scheduled_date, lesson_id: 'example' }],
    [{ id: 'example', title }]));
  expect(cka.uid).toBe(id + '@study.cloudforge.invalid');
  expect(terraform.uid).toBe('cloudforge-study-' + id + '@cloudforge.local');
  expect(cka.uid).not.toBe(terraform.uid);
});

test('calendar downloads keep the saved Monday until Tuesday is saved', async ({ page, coachApp }, info) => {
  const { url, databasePath } = coachApp;
  const monday = '2025-03-10', tuesday = '2025-03-11';
  const { save, read } = account(page, url);
  await setupOwner(page, url);
  const nav = page.getByRole('button', { name: 'Study plan', exact: true });
  await nav.click();
  const button = page.getByRole('button', { name: downloadName });
  await expect(button).toHaveCount(0);

  const { plan: initial }: { plan: StudyPlan } = await save('put', '/study-plan', {
    start_date: monday, weekly_minutes: 120, revision: null,
  });
  const [first, skip, complete] = initial.entries;
  const quiz = await save('post', '/attempts', { lesson_id: complete.lesson_id }, { 'Idempotency-Key': crypto.randomUUID() });
  await save('post', '/attempts/' + quiz.id + '/submit', {});
  await save('put', '/lessons/' + complete.lesson_id + '/completion', { completed: true });
  const { plan: skipped } = await save('patch', '/study-plan/entries/' + skip.id, { revision: initial.revision, skipped: true });
  const { plan }: { plan: StudyPlan } = await save('post', '/study-plan/reviews', {
    revision: skipped.revision, attempt_id: quiz.id, scheduled_date: monday,
  });
  expect(plan.entries.find(entry => entry.id === complete.id)?.completed).toBe(true);
  const expected = plan.entries.filter(entry => !entry.skipped && !entry.completed);
  const session = await read('/auth/session');
  await page.reload();
  await nav.click();
  const row = page.getByTestId('plan-entry-' + first.lesson_id);
  const date = row.getByLabel('Scheduled date for ' + first.title, { exact: true });
  await expect(date).toHaveValue(monday);
  await date.fill(tuesday);
  await expect(button).toHaveAccessibleDescription(new RegExp((expected.length - 1) + ' saved lessons and 1 review'));
  const apiWrites: string[] = [];
  page.on('request', req => {
    if (new URL(req.url()).pathname.startsWith('/api/') && req.method() !== 'GET') apiWrites.push(req.method());
  });
  const state = learnerState(databasePath);
  const beforeFile = await snapshot(page, info, 'before-save');
  const before = decode(beforeFile);
  expect(before.map(event => [event.title, event.start])).toEqual(expected.map(entry =>
    [entry.title, entry.scheduled_date.replaceAll('-', '')]));
  expect(new Set(before.map(event => event.uid)).size).toBe(expected.length);
  expect(before.filter(event => event.start === '20250310')).toHaveLength(2);
  for (const privateValue of [quiz.id, session.user.id, session.user.email, session.csrf_token, url]) {
    expect(beforeFile).not.toContain(privateValue);
  }
  await expect(date).toHaveValue(tuesday);
  expect(apiWrites).toEqual([]);
  expect(learnerState(databasePath)).toBe(state);

  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/study-plan/entries/' + first.id, async route => { await hold; await route.continue(); }, { times: 1 });
  await row.getByRole('button', { name: 'Save date' }).click();
  try { await expect(button).toBeDisabled(); } finally { release(); }
  await expect(button).toBeEnabled();
  const savedState = learnerState(databasePath);
  await page.setViewportSize({ width: 390, height: 844 });
  await button.scrollIntoViewIfNeeded();
  await expect(button).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const after = decode(await snapshot(page, info, 'after-save'));
  expect(after).toEqual(before.map(event => event.title === first.title ? { ...event, start: '20250311', end: '20250312' } : event));
  expect(apiWrites).toEqual(['PATCH']);
  expect(learnerState(databasePath)).toBe(savedState);

  // A competing save puts this tab behind the server and disables stale downloads.
  let latest: StudyPlan = (await read('/study-plan')).plan;
  for (const entry of expected) {
    latest = (await save('patch', '/study-plan/entries/' + entry.id, { revision: latest.revision, skipped: true })).plan;
  }
  await date.fill(monday);
  await row.getByRole('button', { name: 'Save date' }).click();
  await expect(page.getByText('This plan changed elsewhere or a save could not be confirmed.', { exact: false })).toBeVisible();
  await expect(button).toBeDisabled();
  await page.getByRole('button', { name: 'Refresh plan' }).click();
  await expect(button).toHaveAccessibleDescription(/0 saved lessons and 0 reviews/);
  await expect(button).toBeDisabled();
});
