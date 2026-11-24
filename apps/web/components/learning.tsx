"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { LessonSummary, ObjectiveMap, PlanEntry, StudyPlan } from "../lib/types";

export function safeSourceUrl(url: string) {
  try { const parsed = new URL(url); return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null; }
  catch { return null; }
}

function localToday() {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

export function calendarDate(value: string) {
  // A plan date is a local calendar date, not a UTC timestamp.
  const [year, month, day] = value.split("-").map(Number);
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(new Date(year, month - 1, day));
}

export function LessonLibrary({ lessons, busy, onOpen }: {
  lessons: LessonSummary[]; busy: boolean; onOpen: (id: string, practice?: boolean) => void;
}) {
  return <>
    <div className="page-heading"><div><p className="eyebrow">LEARNING CENTER / CKA STARTER</p><h1>A foundation, one concept at a time.</h1><p className="lead">Six short lessons across five Kubernetes domains. Study in the suggested order or choose a topic to revisit.</p></div><span className="badge">Partial curriculum</span></div>
    <div className="catalog-summary"><span><strong>{lessons.filter((lesson) => lesson.completed).length}</strong> of {lessons.length} lessons studied</span><span>{lessons.reduce((sum, lesson) => sum + lesson.question_count, 0)} concept questions</span><span>Practical skills not assessed</span></div>
    <div className="lesson-catalog">{lessons.map((lesson, index) => <article key={lesson.id} className="lesson-card" data-testid={`lesson-${lesson.id}`} aria-label={lesson.title}>
      <div className="lesson-card-top"><span className="path-number">{String(index + 1).padStart(2, "0")}</span><span className={`badge ${lesson.completed ? "teal" : ""}`}>{lesson.completed ? "Studied" : lesson.active_attempt_id ? "Practice in progress" : "Not started"}</span></div>
      <p className="eyebrow">{lesson.domain}</p><h2>{lesson.title}</h2><p>{lesson.subtitle}</p>
      <div className="lesson-card-meta"><span>{lesson.minutes} min lesson</span><span>{lesson.question_count} questions</span><span>Best: {lesson.best_score === null ? "Not assessed" : `${lesson.best_score} / ${lesson.question_count}`}</span></div>
      {lesson.prerequisite_ids.length > 0 && <p className="prerequisite-note">Suggested first: {lesson.prerequisite_ids.map((id) => lessons.find((item) => item.id === id)?.title ?? id).join(", ")}</p>}
      <div className="button-row"><button className="button primary" disabled={busy} onClick={() => onOpen(lesson.id)}>Open lesson <span aria-hidden="true">→</span></button><button className="text-button" disabled={busy} onClick={() => onOpen(lesson.id, true)}>{lesson.active_attempt_id ? "Resume practice" : "Start practice"}</button></div>
    </article>)}</div>
    <p className="small-note">Studied means you marked the lesson complete. Knowledge practice and repeated scores do not establish practical competency or CKA exam readiness.</p>
  </>;
}

export function ObjectiveMapPanel({ map, lessons, busy, onOpen }: {
  map: ObjectiveMap; lessons: LessonSummary[]; busy: boolean; onOpen: (id: string) => void;
}) {
  const source = safeSourceUrl(map.source_url);
  const labels = { not_covered: "Not covered", not_started: "Not started", in_progress: "In progress", studied: "Studied" };
  return <>
    <div className="page-heading"><div><p className="eyebrow">CERTIFICATION CENTER / OBJECTIVE MAP</p><h1>{map.title}</h1><p className="lead">{map.scope}</p></div><span className="badge amber">Partial coverage</span></div>
    <div className="objective-source"><div><strong>Original starter learning outcomes</strong><p>These outcomes summarize this learning pack. Domain weights describe the official exam, not your mastery.</p></div>{source && <a href={source} target="_blank" rel="noopener noreferrer">Full official curriculum ↗<span className="sr-only"> (opens in a new tab)</span></a>}</div>
    <div className="objective-domains">{map.domains.map((domain) => <section key={domain.id} className="objective-domain" aria-labelledby={`domain-${domain.id}`}>
      <div className="objective-domain-heading"><h2 id={`domain-${domain.id}`}>{domain.title}</h2><span className="badge">{domain.weight_percent}% exam weight</span></div>
      <ul>{domain.objectives.map((objective) => <li key={objective.id}>
        <div className="objective-outcome"><h3>{objective.title}</h3><span className={`badge ${objective.status === "studied" ? "teal" : objective.status === "not_covered" ? "amber" : ""}`}>{labels[objective.status]}</span></div>
        {objective.lesson_ids.length > 0 ? <div className="objective-lessons"><span>{objective.completed_lessons} / {objective.total_lessons} linked lessons studied</span>{objective.lesson_ids.map((id) => <button key={id} className="text-button" disabled={busy} onClick={() => onOpen(id)}>{lessons.find((lesson) => lesson.id === id)?.title ?? id} →</button>)}</div> : <p className="uncovered-note">No lesson is available for this outcome in the starter pack.</p>}
      </li>)}</ul>
    </section>)}</div>
    <p className="small-note">Vendor source checked {map.verified_on}. “Studied” records lesson completion only. This map does not measure practical readiness or show the full exam blueprint.</p>
  </>;
}

export function StudyPlanPanel({ plan, focusRequest, refreshKey, busy, conflict, onGenerate, onEdit, onRefresh, onOpen, onArchive }: {
  plan: StudyPlan | null; focusRequest: { entryId: string; sequence: number } | null; refreshKey: number; busy: boolean; conflict: boolean;
  onGenerate: (weeklyMinutes: number, startDate: string, revision: number | null) => Promise<void>;
  onEdit: (id: string, changes: { scheduled_date?: string; skipped?: boolean; completed?: boolean }, revision: number) => Promise<void>;
  onRefresh: () => Promise<void>; onOpen: (id: string) => void; onArchive: (id: string) => void;
}) {
  const [weeklyMinutes, setWeeklyMinutes] = useState(plan?.weekly_minutes ?? 120);
  const [startDate, setStartDate] = useState(plan?.start_date ?? "");
  const [dates, setDates] = useState<Record<string, string>>({});
  const [confirm, setConfirm] = useState(false);
  const entryRefs = useRef(new Map<string, HTMLElement>());
  const focusedSequence = useRef<number | null>(null);
  useEffect(() => {
    if (!focusRequest || focusedSequence.current === focusRequest.sequence) return;
    const entry = entryRefs.current.get(focusRequest.entryId);
    if (!entry) return;
    // Wait for the exact entry to be committed; later saves must not steal focus.
    focusedSequence.current = focusRequest.sequence;
    entry.scrollIntoView({ block: "center", behavior: "auto" });
    entry.focus({ preventScroll: true });
  }, [focusRequest, plan]);
  useEffect(() => {
    setWeeklyMinutes(plan?.weekly_minutes ?? 120);
    setStartDate(plan?.start_date ?? localToday());
    setDates(Object.fromEntries((plan?.entries ?? []).map((entry) => [entry.id, entry.scheduled_date])));
    setConfirm(false);
    // Only a persisted plan revision resets drafts; unrelated progress refreshes preserve unsaved edits.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plan?.revision, refreshKey]);

  function submitSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (plan) setConfirm(true);
    else void onGenerate(weeklyMinutes, startDate, null);
  }

  function saveDate(event: FormEvent<HTMLFormElement>, entry: PlanEntry) {
    event.preventDefault();
    if (plan) void onEdit(entry.id, { scheduled_date: dates[entry.id] ?? entry.scheduled_date }, plan.revision);
  }

  return <>
    <div className="page-heading"><div><p className="eyebrow">YOUR STUDY PLAN</p><h1>Make room for steady progress.</h1><p className="lead">Fit a lesson and its practice into your week. Move a session or skip it when your plans change.</p></div><span className="badge">Saved to your account</span></div>
    <section className="plan-settings" aria-labelledby="plan-settings-heading"><div><h2 id="plan-settings-heading">Your study rhythm</h2><p>Weekly time includes the lesson and a 10-minute practice. Creating a plan schedules up to one activity per day.</p></div>
      <form onSubmit={submitSettings} className="plan-settings-form"><label>Weekly study time (minutes)<input type="number" min={30} max={600} step={1} required value={weeklyMinutes} onChange={(event) => { setWeeklyMinutes(Number(event.target.value)); setConfirm(false); }} disabled={busy || conflict} /></label><label>Plan start date<input type="date" required value={startDate} onChange={(event) => { setStartDate(event.target.value); setConfirm(false); }} disabled={busy || conflict} /></label><button type="submit" className="button primary" disabled={busy || conflict}>{busy ? "Saving…" : plan ? "Regenerate plan" : "Create study plan"}</button></form>
      {confirm && plan && <div className="regeneration-confirm" role="alert"><h3>Replace your current schedule?</h3><p>Regenerating uses {weeklyMinutes} minutes per week from {calendarDate(startDate)}. It replaces manually edited lesson dates and skipped lesson choices. Scheduled reviews keep their dates, skipped choices, and completion. Lesson completion and past practice results are kept.</p><div className="button-row"><button type="button" className="button primary" disabled={busy || conflict} onClick={() => void onGenerate(weeklyMinutes, startDate, plan.revision)}>Confirm regeneration</button><button type="button" className="button secondary" disabled={busy} onClick={() => setConfirm(false)}>Cancel</button></div></div>}
    </section>
    {conflict && <div className="notice error" role="alert"><p>This plan changed elsewhere or a save could not be confirmed. Refresh the saved plan before editing again. Refreshing replaces the unsaved dates shown here.</p><button className="button secondary" disabled={busy} onClick={() => void onRefresh()}>Refresh plan</button></div>}
    {plan ? <>
      <div className="plan-overview"><span><strong>{plan.remaining_minutes}</strong> min remaining</span><span>{plan.weekly_minutes} min each week</span><span>From {calendarDate(plan.start_date)}</span>{!conflict && <button className="text-button" disabled={busy} onClick={() => void onRefresh()}>Refresh plan</button>}</div>
      {plan.warnings.length > 0 && <aside className="plan-warnings" aria-label="Schedule warnings"><h2>Check your schedule</h2><ul>{plan.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul><p>Your chosen dates have been kept.</p></aside>}
      <div className="plan-entries">{plan.entries.map((entry, index) => <article key={entry.id} tabIndex={-1} ref={(node) => { if (node) entryRefs.current.set(entry.id, node); else entryRefs.current.delete(entry.id); }} className={`plan-entry ${entry.skipped ? "skipped" : ""}`} data-testid={entry.source_attempt_id ? `plan-review-${entry.source_attempt_id}` : `plan-entry-${entry.lesson_id}`} aria-label={entry.title}>
        <div className="plan-entry-heading"><span className="path-number">{String(index + 1).padStart(2, "0")}</span><div><h2>{entry.title}</h2><p>{entry.estimated_minutes} min · {entry.source_attempt_id ? "Review session" : "Lesson and concept practice"}</p></div><span className={`badge ${entry.completed ? "teal" : ""}`}>{entry.completed ? entry.source_attempt_id ? "Review complete" : "Activity complete" : entry.skipped ? "Skipped" : "Planned"}</span></div>
        <div className="plan-entry-controls"><form onSubmit={(event) => saveDate(event, entry)}><label><span className="sr-only">Scheduled date for {entry.title}</span><input aria-label={`Scheduled date for ${entry.title}`} type="date" min={plan.start_date} required value={dates[entry.id] ?? entry.scheduled_date} onChange={(event) => setDates((current) => ({ ...current, [entry.id]: event.target.value }))} disabled={busy || conflict} /></label><button type="submit" className="button secondary" disabled={busy || conflict || (dates[entry.id] ?? entry.scheduled_date) === entry.scheduled_date}>Save date</button></form><div className="button-row"><button className="text-button" disabled={busy || conflict} onClick={() => void onEdit(entry.id, { skipped: !entry.skipped }, plan.revision)}>{entry.skipped ? "Include in plan" : "Skip"}</button>{entry.source_attempt_id ? <><button className="text-button" disabled={busy || conflict} onClick={() => void onEdit(entry.id, { completed: !entry.completed }, plan.revision)}>{entry.completed ? "Reopen review" : "Mark review complete"}</button><button className="text-button" disabled={busy} onClick={() => onArchive(entry.source_attempt_id!)}>Open saved result</button></> : <button className="text-button" disabled={busy} onClick={() => onOpen(entry.lesson_id)}>Open lesson →</button>}</div></div>
      </article>)}</div>
      <p className="small-note">A lesson activity is complete after its lesson is marked studied and a practice is submitted. An expired practice alone does not complete it. Review sessions are marked complete by you and do not change the original practice result. This is a study checklist, not a skills or readiness assessment. Weeks are seven-day periods starting on the plan start date.</p>
    </> : <section className="plan-empty"><h2>A manageable path through the starter pack.</h2><p>Choose your weekly study time and start date to create six scheduled activities. Your plan is created only when you select “Create study plan.”</p></section>}
  </>;
}
