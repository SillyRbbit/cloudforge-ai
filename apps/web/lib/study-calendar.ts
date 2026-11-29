import type { EnrollmentStudyPlan } from "./types";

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

export function buildStudyCalendar(
  entries: readonly EnrollmentStudyPlan["entries"][number][],
  lessons: readonly { id: string; title: string }[],
): string {
  const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
  const titles = new Map(lessons.map(lesson => [lesson.id, lesson.title]));
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//CloudForge AI//Study plan//EN"];
  for (const entry of entries) {
    const title = titles.get(entry.lesson_id);
    if (title === undefined) throw new Error("A saved lesson title is unavailable. Reload the course before downloading.");
    if (!entry.id || invalidTextControl.test(entry.id)) throw new Error("A saved study entry is invalid. The calendar could not be downloaded.");
    lines.push(
      "BEGIN:VEVENT",
      `UID:cloudforge-study-${encodeURIComponent(entry.id)}@cloudforge.local`,
      `DTSTAMP:${stamp}`,
      `DTSTART;VALUE=DATE:${calendarDate(entry.scheduled_date)}`,
      `SUMMARY:${escapeText(title)}`,
      "END:VEVENT",
    );
  }
  lines.push("END:VCALENDAR");
  return lines.map(foldLine).join("\r\n") + "\r\n";
}
