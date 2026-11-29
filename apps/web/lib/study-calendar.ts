import type { PlanEntry } from "./types";

export function calendarEntries(entries: PlanEntry[]) {
  return entries.filter(entry => entry.scheduled_date && !entry.completed && !entry.skipped);
}

function escapeText(value: string) {
  return value.replace(/\\/g, "\\\\").replace(/\r\n|[\r\n]/g, "\\n").replace(/[,;]/g, "\\$&");
}

function fold(line: string) {
  // RFC 5545 limits each physical line to 75 octets, including the continuation space.
  const encoder = new TextEncoder();
  let output = "";
  let octets = 0;
  for (const character of line) {
    const width = encoder.encode(character).length;
    if (octets + width > 75) {
      output += "\r\n ";
      octets = 1;
    }
    output += character;
    octets += width;
  }
  return output;
}

export function serializeStudyCalendar(entries: Pick<PlanEntry, "id" | "scheduled_date" | "title">[], now: Date) {
  const stamp = now.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//CloudForge//CKA Study Plan//EN"];
  for (const entry of entries) {
    const nextDay = new Date(entry.scheduled_date + "T00:00:00Z");
    nextDay.setUTCDate(nextDay.getUTCDate() + 1);
    // The API accepts 9999-12-31. Its exclusive end falls outside iCalendar's four-digit year.
    const end = entry.scheduled_date === "9999-12-31" ? "DURATION:P1D" :
      "DTEND;VALUE=DATE:" + nextDay.toISOString().slice(0, 10).replaceAll("-", "");
    // Both lesson and review entries have their own persisted, opaque UUID.
    lines.push("BEGIN:VEVENT", "UID:" + entry.id + "@study.cloudforge.invalid", "DTSTAMP:" + stamp,
      "DTSTART;VALUE=DATE:" + entry.scheduled_date.replaceAll("-", ""), end, "SUMMARY:" + escapeText(entry.title), "END:VEVENT");
  }
  lines.push("END:VCALENDAR");
  return lines.map(fold).join("\r\n") + "\r\n";
}
