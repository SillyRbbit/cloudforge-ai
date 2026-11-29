import type { EnrollmentStudyPlan, PlanEntry } from "./types";

const invalidTextControl = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/u;
const encoder = new TextEncoder();

function escapeText(value: string): string {
  if (invalidTextControl.test(value)) {
    throw new Error("A saved lesson contains unsupported text. The calendar could not be downloaded.");
  }
  return value.replace(/\\/g, "\\\\").replace(/\r\n|\r|\n/g, "\\n").replace(/;/g, "\\;").replace(/,/g, "\\,");
}

// Each continuation's leading space counts toward its 75-octet limit.
// Iterating code points keeps UTF-8 sequences intact across physical lines.
function foldLine(value: string): string {
  const lines: string[] = [];
  let line = "";
  let octets = 0;
  for (const character of value) {
    const size = encoder.encode(character).length;
    if (octets + size > 75) {
      lines.push(line);
      line = " " + character;
      octets = 1 + size;
    } else {
      line += character;
      octets += size;
    }
  }
  lines.push(line);
  return lines.join("\r\n");
}

function calendarDate(value: string): string {
  const parsed = new Date(value + "T00:00:00Z");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000-") ||
      !Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== value) {
    throw new Error("A saved study date is invalid. The calendar could not be downloaded.");
  }
  return value.replace(/-/g, "");
}

type CalendarEvent = { uid: string; date: string; title: string };

function studyEntryId(id: string): string {
  if (!id || invalidTextControl.test(id)) {
    throw new Error("A saved study entry is invalid. The calendar could not be downloaded.");
  }
  return encodeURIComponent(id);
}

function exclusiveEnd(date: string): string {
  // The following day exceeds iCalendar's four-digit year.
  if (date === "9999-12-31") return "DURATION:P1D";
  const next = new Date(date + "T00:00:00Z");
  next.setUTCDate(next.getUTCDate() + 1);
  return "DTEND;VALUE=DATE:" + next.toISOString().slice(0, 10).replaceAll("-", "");
}

function renderCalendar(
  events: readonly CalendarEvent[], product: string, now: Date, explicitEnd: boolean,
): string {
  const stamp = now.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:" + product];
  for (const event of events) {
    lines.push("BEGIN:VEVENT", "UID:" + event.uid, "DTSTAMP:" + stamp,
      "DTSTART;VALUE=DATE:" + calendarDate(event.date));
    // Terraform's existing date-only DTSTART already denotes one day.
    if (explicitEnd) lines.push(exclusiveEnd(event.date));
    lines.push("SUMMARY:" + escapeText(event.title), "END:VEVENT");
  }
  return [...lines, "END:VCALENDAR"].map(foldLine).join("\r\n") + "\r\n";
}

export function buildStudyCalendar(
  entries: readonly EnrollmentStudyPlan["entries"][number][],
  lessons: readonly { id: string; title: string }[],
): string {
  const titles = new Map(lessons.map(lesson => [lesson.id, lesson.title]));
  const events = entries.map(entry => {
    const title = titles.get(entry.lesson_id);
    if (title === undefined) throw new Error("A saved lesson title is unavailable. Reload the course before downloading.");
    return {
      uid: "cloudforge-study-" + studyEntryId(entry.id) + "@cloudforge.local",
      date: entry.scheduled_date,
      title,
    };
  });
  return renderCalendar(events, "-//CloudForge AI//Study plan//EN", new Date(), false);
}

export function calendarEntries(entries: readonly PlanEntry[]) {
  return entries.filter(entry => entry.scheduled_date && !entry.completed && !entry.skipped);
}

export function serializeStudyCalendar(
  entries: readonly Pick<PlanEntry, "id" | "scheduled_date" | "title">[], now: Date,
): string {
  const events = entries.map(entry => ({
    // Persisted UUIDs survive rescheduling. CKA uses a separate UID namespace.
    uid: studyEntryId(entry.id) + "@study.cloudforge.invalid",
    date: entry.scheduled_date,
    title: entry.title,
  }));
  return renderCalendar(events, "-//CloudForge//CKA Study Plan//EN", now, true);
}
