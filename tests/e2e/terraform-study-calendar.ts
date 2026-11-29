import { type Page, type TestInfo } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { expect } from './coach-fixture';

export const calendarAction = (page: Page) => page.getByRole('button', { name: 'Download study calendar (.ics)', exact: true });
type ScheduledLesson = { id: string; title: string; date: string };

const textValue = (value: string) => value.replace(/\\/g, '\\\\').replace(/\r\n|\r|\n/g, '\\n').replace(/;/g, '\\;').replace(/,/g, '\\,');

/** Inspect the real browser download, independently of the app's serializer. */
export async function downloadStudyCalendar(page: Page, info: TestInfo, name: string,
  lessons: ScheduledLesson[], enrollmentId: string, previous: Record<string, string> = {}) {
  const action = calendarAction(page);
  await expect(action).toBeEnabled();
  const requests: string[] = [];
  const onRequest = (request: { url(): string; method(): string }) => {
    if (/^https?:/.test(request.url())) requests.push(request.method() + ' ' + request.url());
  };
  page.on('request', onRequest);
  const path = info.outputPath(name + '.ics');
  try {
    await action.focus();
    const pending = page.waitForEvent('download');
    await page.keyboard.press('Enter');
    const file = await pending;
    expect(file.suggestedFilename()).toBe('terraform-associate-004-study-plan.ics');
    expect(await file.failure()).toBeNull();
    await file.saveAs(path);
    await expect(action).toBeFocused();
    expect(requests, 'Downloading a saved plan needs no API, tracking, or other HTTP request').toEqual([]);
  } finally {
    page.off('request', onRequest);
  }
  await info.attach(name, { path, contentType: 'text/calendar' });
  const bytes = readFileSync(path);
  const source = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  expect(source.endsWith('\r\n')).toBe(true);
  expect(source.replace(/\r\n/g, '')).not.toMatch(/[\r\n]/);
  const physicalLines = source.slice(0, -2).split('\r\n');
  for (const line of physicalLines) {
    expect(Buffer.byteLength(line, 'utf8'), 'Each folded content line is at most 75 UTF-8 octets').toBeLessThanOrEqual(75);
    expect(line).not.toContain('\uFFFD');
  }
  const lines = source.replace(/\r\n[ \t]/g, '').trimEnd().split('\r\n');
  expect(lines[0]).toBe('BEGIN:VCALENDAR');
  expect(lines.at(-1)).toBe('END:VCALENDAR');
  expect(lines.filter(line => line === 'VERSION:2.0')).toHaveLength(1);
  expect(lines.filter(line => line.startsWith('PRODID:'))).toHaveLength(1);
  const events: Record<string, string>[] = [];
  let event: Record<string, string> | null = null;
  for (const line of lines.slice(1, -1)) {
    if (line === 'BEGIN:VEVENT') {
      expect(event).toBeNull();
      event = {};
    } else if (line === 'END:VEVENT') {
      expect(event).not.toBeNull();
      events.push(event!);
      event = null;
    } else if (event) {
      const colon = line.indexOf(':');
      expect(colon).toBeGreaterThan(0);
      const key = line.slice(0, colon);
      expect(event).not.toHaveProperty(key);
      event[key] = line.slice(colon + 1);
    } else {
      expect(line).toMatch(/^(VERSION:2\.0|PRODID:.+|CALSCALE:GREGORIAN)$/);
    }
  }
  expect(event).toBeNull();
  expect(events).toHaveLength(lessons.length);
  expect(new Set(events.map(item => item.UID)).size).toBe(lessons.length);
  const uids: Record<string, string> = {};
  for (const lesson of lessons) {
    const matches = events.filter(item => item.SUMMARY === textValue(lesson.title));
    expect(matches, 'Exactly one event preserves the escaped syllabus title').toHaveLength(1);
    const item = matches[0];
    // A DATE without DTEND or DURATION is one all-day event; no timezone conversion.
    expect(Object.keys(item).sort()).toEqual(['DTSTAMP', 'DTSTART;VALUE=DATE', 'SUMMARY', 'UID']);
    expect(item['DTSTART;VALUE=DATE']).toBe(lesson.date.replace(/-/g, ''));
    expect(item.DTSTAMP).toMatch(/^\d{8}T\d{6}Z$/);
    expect(item.UID).toMatch(/^[^\s,;]{32,}$/);
    expect(item.UID).not.toContain(enrollmentId);
    expect(item.UID).not.toContain(lesson.id);
    if (previous[lesson.id]) expect(item.UID).toBe(previous[lesson.id]);
    uids[lesson.id] = item.UID;
  }
  return uids;
}
