"use client";

import { liveLabEntry, podLabEntry, podLabTitle, rolloutLabEntry, rolloutLabTitle, storageLabEntry, storageLabTitle } from "./live-lab";
import { evidenceHash, hasObjectiveEvidence } from "./objective-evidence";
import { SnapshotEntry } from "./cka-snapshot";
import { overlayLessonId, overlayTitle } from "./overlay";

import { useEffect, useRef, useState, type FormEvent, type MouseEvent, type ReactNode } from "react";
import { serviceCaseId } from "./service-case";
import { calendarEntries, serializeStudyCalendar } from "../lib/study-calendar";
import type { CoachObjective, LessonSummary, ObjectiveMap, PlanEntry, StudyPlan } from "../lib/types";

export function safeSourceUrl(url: string) {
  try { const parsed = new URL(url); return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null; }
  catch { return null; }
}

export function localToday() {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

export function useLocalStudyDay() {
  const [today, setToday] = useState(localToday);
  useEffect(() => {
    let timer: number;
    function updateDay() {
      const now = new Date();
      setToday(localToday());
      window.clearTimeout(timer);
      const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
      timer = window.setTimeout(updateDay, midnight.getTime() - now.getTime());
    }
    updateDay();
    window.addEventListener("focus", updateDay);
    document.addEventListener("visibilitychange", updateDay);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("focus", updateDay);
      document.removeEventListener("visibilitychange", updateDay);
    };
  }, []);
  return today;
}

export function calendarDate(value: string) {
  // A plan date is a local calendar date, not a UTC timestamp.
  const [year, month, day] = value.split("-").map(Number);
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(new Date(year, month - 1, day));
}

export function LessonLibrary({ lessons, busy, onOpen, courseAvailable }: {
  lessons: LessonSummary[]; busy: boolean; courseAvailable: boolean; onOpen: (id: string, practice?: boolean) => void;
}) {
  return <>
    <div className="page-heading"><div><p className="eyebrow">LEARNING CENTER / CKA</p><h1>A foundation, one concept at a time.</h1><p className="lead">{lessons.length} short lessons across {new Set(lessons.map((lesson) => lesson.domain_id)).size} Kubernetes domains. Study in the suggested order or choose a topic to revisit.</p></div><span className="badge">{courseAvailable ? "Course lessons" : "Partial curriculum"}</span></div>
    <div className="catalog-summary"><span><strong>{lessons.filter((lesson) => lesson.completed).length}</strong> of {lessons.length} lessons studied</span><span>{lessons.reduce((sum, lesson) => sum + lesson.question_count, 0)} concept questions</span><span>Lesson quizzes assess knowledge</span></div>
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

function followObjectiveEvidence(event: MouseEvent<HTMLAnchorElement>) {
  if (event.defaultPrevented || event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const oldURL = window.location.href;
  const newURL = event.currentTarget.href;
  if (oldURL === newURL) return;
  event.preventDefault();
  // Update Next's URL and notify the workspace's existing fragment router.
  window.history.pushState(null, "", newURL);
  window.dispatchEvent(new HashChangeEvent("hashchange", { oldURL, newURL }));
}

export function ObjectiveMapPanel({ focusObjective, map, lessons, busy, operatorLabs, onOpen, onExercise, onOverlay, onCoach, onLiveLab, onStorageLab, onRolloutLab, onPodLab }: {
  focusObjective: string | null; map: ObjectiveMap; lessons: LessonSummary[]; busy: boolean; operatorLabs: boolean; onOpen: (id: string, practice?: boolean) => void; onExercise: (id: string) => void; onOverlay: () => void; onLiveLab: () => void; onStorageLab: () => void; onRolloutLab: () => void; onPodLab: () => void; onCoach?: (objective: CoachObjective) => void;
}) {
  const returnEntry = useRef<HTMLAnchorElement>(null);
  useEffect(() => { if (focusObjective) returnEntry.current?.focus(); }, [focusObjective]);
  const source = safeSourceUrl(map.source_url);
  const domainHeadings = useRef(new Map<string, HTMLHeadingElement>());
  const coverageLabels = { lesson_and_practice: "Lesson + practice", lesson_only: "Lesson only", practice_only: "Practice only", exercise_only: "Exercise only", gap: "Gap" };
  const progressLabels = { not_covered: "No lesson progress", not_started: "Not started", in_progress: "In progress", studied: "Studied" };
  const objectives = map.domains.flatMap((domain) => domain.objectives);
  const gaps = objectives.filter((objective) => objective.coverage === "gap").length;

  const hasOverlay = (item: typeof objectives[number]) => item.id === "cluster-06" && item.lesson_ids.includes(overlayLessonId);
  const fullyMapped = objectives.length > 0 && objectives.every(item => item.lesson_count > 0 && item.question_count > 0);

  function jumpToDomain(id: string) {
    const heading = domainHeadings.current.get(id);
    heading?.scrollIntoView({ block: "start", behavior: "auto" });
    heading?.focus({ preventScroll: true });
  }

  return <>
    <div className="page-heading"><div><p className="eyebrow">CERTIFICATION CENTER / OBJECTIVE MAP</p><h1>{map.title}</h1><p className="lead">{map.scope}</p></div><span className={'badge ' + (fullyMapped ? "teal" : "amber")}>{fullyMapped ? "All objectives have lessons and practice" : "Partial content coverage"}</span></div>
    <section className="objective-source" aria-labelledby="curriculum-source-title"><div><h2 id="curriculum-source-title">Pinned CKA curriculum</h2><dl className="curriculum-metadata"><div><dt>Curriculum:</dt><dd>{map.curriculum_revision}</dd></div><div><dt>Content pack:</dt><dd>revision {map.pack_revision}</dd></div><div><dt>Source checked:</dt><dd>{map.verified_on}</dd></div></dl><p>Each label paraphrases one bullet on page 2 of the official curriculum.</p></div>{source && <a href={source} target="_blank" rel="noopener noreferrer">View pinned official curriculum<span aria-hidden="true"> ↗</span><span className="sr-only"> (opens in a new tab)</span></a>}</section>
    <div className="coverage-summary" aria-label="Authored curriculum coverage"><div><strong>{objectives.length}</strong><span>official objectives</span></div><div><strong>{objectives.length - gaps}</strong><span>with lessons or questions</span></div><div><strong>{gaps}</strong><span>lesson and question gaps</span></div><div><strong>{objectives.filter(objective => objective.exercise_count > 0 || hasOverlay(objective)).length}</strong><span>with exercises or cases</span></div></div>
    <p className="coverage-explanation">A lesson or question can map to several objectives. Supporting material is listed separately.</p>
    <nav className="objective-domain-nav" aria-label="Objective domains">{map.domains.map((domain) => <button key={domain.id} className="text-button" onClick={() => jumpToDomain(domain.id)}>{domain.title}</button>)}</nav>
    <div className="objective-domains">{map.domains.map((domain) => <section key={domain.id} className="objective-domain" aria-labelledby={`domain-${domain.id}`}>
      <div className="objective-domain-heading"><h2 id={`domain-${domain.id}`} tabIndex={-1} ref={(node) => { if (node) domainHeadings.current.set(domain.id, node); else domainHeadings.current.delete(domain.id); }}>{domain.title}</h2><span className="badge">{domain.weight_percent}% exam weight</span></div>
      <ul>{domain.objectives.map((objective) => {
        const coverage = objective.coverage === "gap" && objective.exercise_count > 0 ? "exercise_only" : objective.coverage;
        const isCase = objective.exercises.some((exercise) => exercise.id === serviceCaseId);
        const coachObjective = objective.id === "workloads-02" || objective.id === "networking-02"
          || (objective.id === "troubleshooting-05" && isCase) ? objective.id : null;
        return <li key={objective.id} data-testid={`objective-${objective.id}`}>
          <div className="objective-outcome"><h3>{objective.title}</h3><span className={`badge ${coverage === "gap" ? "amber" : ""}`} data-testid={`coverage-${objective.id}`}>{coverageLabels[coverage]}</span></div>
          {hasObjectiveEvidence(objective.id) && <a className="text-button" ref={focusObjective === objective.id ? returnEntry : undefined}
            data-testid={`objective-evidence-${objective.id}`} href={evidenceHash(objective.id)} onClick={followObjectiveEvidence}>View objective evidence</a>}
          <div className="objective-evidence"><div className="authored-coverage" aria-label="Direct authored content"><span className="evidence-label">Direct authored content</span><p><strong>{objective.lesson_count}</strong> {objective.lesson_count === 1 ? "lesson" : "lessons"}<span aria-hidden="true"> · </span><strong>{objective.question_count}</strong> {objective.question_count === 1 ? "question" : "questions"}</p></div><div className="learner-evidence" aria-label="Your learning progress"><span className="evidence-label">Your learning</span>{objective.total_lessons > 0 ? <><p>{objective.completed_lessons} / {objective.total_lessons} directly mapped lessons studied</p><span className={`learning-status ${objective.status === "studied" ? "teal-text" : ""}`}>{progressLabels[objective.status]}</span></> : <p>No linked lesson to study</p>}</div></div>
          <div className="objective-exercise" aria-label={isCase ? "Troubleshooting case coverage" : "Configuration exercise coverage"}><p><strong>{objective.exercise_count}</strong> {isCase ? "troubleshooting case" : `configuration ${objective.exercise_count === 1 ? "exercise" : "exercises"}`}</p>{objective.exercises.map((exercise) => <button key={exercise.id} className="text-button" data-testid={`objective-exercise-${objective.id}-${exercise.id}`} onClick={() => onExercise(exercise.id)} disabled={busy}>Open {exercise.id === serviceCaseId ? "case" : "exercise"}: {exercise.title} <span aria-hidden="true">→</span></button>)}</div>
          {map.pack_revision >= 4 && <SnapshotEntry surface="objective" id={objective.id} />}
          {hasOverlay(objective) && <div className="objective-exercise" aria-label="Local render exercise coverage">
            <p><strong>1</strong> local render exercise</p>
            <button className="text-button" onClick={onOverlay} disabled={busy}>{overlayTitle} <span aria-hidden="true">→</span></button>
          </div>}
          {operatorLabs && map.pack_revision >= 4 && ["workloads-02", "networking-02", "troubleshooting-05"].includes(objective.id) && <div className="objective-exercise" aria-label="Live cluster lab">
            <p>Live lab · Repair the reporting Service</p><button className="text-button" onClick={onLiveLab} disabled={busy}>{liveLabEntry}</button>
          </div>}
          {operatorLabs && map.pack_revision >= 4 && objective.id === "workloads-04" && <div className="objective-exercise" aria-label="Pod incident lab coverage">
            <p>Guided lab · {podLabTitle}</p><button className="text-button" onClick={onPodLab} disabled={busy}>{podLabEntry}</button>
          </div>}
          {operatorLabs && map.pack_revision >= 4 && objective.id === "workloads-01" && <div className="objective-exercise" aria-label="Deployment rollout lab coverage">
            <p>Guided lab · {rolloutLabTitle}</p><button className="text-button" onClick={onRolloutLab} disabled={busy}>{rolloutLabEntry}</button>
          </div>}
          {operatorLabs && map.pack_revision >= 4 && objective.id === "storage-03" && <div className="objective-exercise" aria-label="Live storage lab coverage">
            <p>Live lab · {storageLabTitle}</p><button className="text-button" onClick={onStorageLab} disabled={busy}>{storageLabEntry}</button>
          </div>}
          {objective.coverage === "gap" && <p className="uncovered-note">No authored lesson or practice question is directly mapped to this objective yet.</p>}
          {(objective.lesson_ids.length > 0 || objective.practice_lesson_ids.length > 0) && <div className="objective-mapped-lessons" aria-label="Mapped learning activities">{Array.from(new Set([...objective.lesson_ids, ...objective.practice_lesson_ids])).map((id) => {
            const linked = lessons.find((lesson) => lesson.id === id);
            const hasLesson = objective.lesson_ids.includes(id);
            return <div key={id}>{hasLesson && <button className="text-button" data-testid={`objective-lesson-${objective.id}-${id}`} aria-label={`Open ${linked?.title ?? id}`} disabled={busy} onClick={() => onOpen(id)}>{linked?.title ?? id} <span aria-hidden="true">→</span></button>}{objective.practice_lesson_ids.includes(id) && <button className="text-button" data-testid={`objective-practice-${objective.id}-${id}`} aria-label={`Practice ${linked?.title ?? id}`} disabled={busy} onClick={() => onOpen(id, true)}>{hasLesson ? "Practice" : `Practice: ${linked?.title ?? id}`} <span aria-hidden="true">→</span></button>}</div>;
          })}{objective.practice_lesson_ids.length > 0 && <p className="mapped-practice-note">Practice opens the lesson’s full question set.</p>}</div>}
          {coachObjective && onCoach && <button className="text-button coach-map-entry" data-testid={`objective-coach-${coachObjective}`} aria-label={`Coach my next 15 minutes on ${objective.title}`} disabled={busy} onClick={() => onCoach(coachObjective)}>Coach my next 15 minutes <span aria-hidden="true">→</span></button>}
          {(objective.supporting_lesson_ids.length > 0 || objective.supporting_question_count > 0) && <div className="objective-foundations" aria-label="Supporting material"><span className="evidence-label">Supporting material</span><p>{new Set(objective.supporting_lesson_ids).size} foundational {new Set(objective.supporting_lesson_ids).size === 1 ? "lesson" : "lessons"} · {objective.supporting_question_count} supporting {objective.supporting_question_count === 1 ? "question" : "questions"}. This material supports prerequisites and does not count as direct coverage.</p><div>{objective.supporting_lesson_ids.map((id) => { const linked = lessons.find((lesson) => lesson.id === id); return <button key={id} className="text-button" data-testid={`objective-supporting-lesson-${objective.id}-${id}`} aria-label={`Open foundation: ${linked?.title ?? id}`} disabled={busy} onClick={() => onOpen(id)}>{linked?.title ?? id} <span aria-hidden="true">→</span></button>; })}</div></div>}
        </li>;
      })}</ul>
    </section>)}</div>
    <p className="small-note">Domain weights come from the official exam. “Studied” records a lesson you marked complete. Local manifest checks and snapshot cases record practical results separately.</p>
  </>;
}

export function StudyPlanPanel({ plan, lessonCount, focusRequest, refreshKey, busy, conflict, coachReviews, onGenerate, onEdit, onRefresh, onOpen, onArchive }: {
  plan: StudyPlan | null; lessonCount: number; focusRequest: { entryId: string; sequence: number } | null; refreshKey: number; busy: boolean; conflict: boolean;
  coachReviews?: ReactNode;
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

  const scheduled = calendarEntries(plan?.entries ?? []);
  const reviews = scheduled.filter(entry => entry.source_attempt_id).length;
  const lessons = scheduled.length - reviews;

  function downloadCalendar() {
    const file = new Blob([serializeStudyCalendar(scheduled, new Date())], { type: "text/calendar;charset=utf-8" });
    const url = URL.createObjectURL(file);
    const link = document.createElement("a");
    link.href = url;
    link.download = "cloudforge-cka-study-plan.ics";
    document.body.append(link);
    try {
      link.click();
    } finally {
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  }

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
    {coachReviews}
    <section className="plan-settings" aria-labelledby="plan-settings-heading"><div><h2 id="plan-settings-heading">Your study rhythm</h2><p>Your weekly budget covers lesson and practice time, scheduled reviews, and planned coach activities. Each coach block reserves 15 minutes.</p></div>
      <form onSubmit={submitSettings} className="plan-settings-form"><label>Weekly study time (minutes)<input type="number" min={30} max={600} step={1} required value={weeklyMinutes} onChange={(event) => { setWeeklyMinutes(Number(event.target.value)); setConfirm(false); }} disabled={busy || conflict} /></label><label>Plan start date<input type="date" required value={startDate} onChange={(event) => { setStartDate(event.target.value); setConfirm(false); }} disabled={busy || conflict} /></label><button type="submit" className="button primary" disabled={busy || conflict}>{busy ? "Saving…" : plan ? "Regenerate plan" : "Create study plan"}</button></form>
      {confirm && plan && <div className="regeneration-confirm" role="alert"><h3>Replace your current schedule?</h3><p>Regenerating schedules {lessonCount} lessons using {weeklyMinutes} minutes per week from {calendarDate(startDate)}. It replaces manually edited lesson dates and skipped lesson choices. Scheduled reviews keep their dates, skipped choices, and completion. Lesson completion and past practice results are kept.</p><div className="button-row"><button type="button" className="button primary" disabled={busy || conflict} onClick={() => void onGenerate(weeklyMinutes, startDate, plan.revision)}>Confirm regeneration</button><button type="button" className="button secondary" disabled={busy} onClick={() => setConfirm(false)}>Cancel</button></div></div>}
    </section>
    {conflict && <div className="notice error" role="alert"><p>This plan changed elsewhere or a save could not be confirmed. Refresh the saved plan before editing again. Refreshing replaces the unsaved dates shown here.</p><button className="button secondary" disabled={busy} onClick={() => void onRefresh()}>Refresh plan</button></div>}
    {plan ? <>
      <div className="plan-overview"><span>{plan.entries.filter((entry) => !entry.source_attempt_id).length} lesson activities</span><span>{plan.entries.filter((entry) => !!entry.source_attempt_id).length} review sessions</span><span><strong>{plan.remaining_minutes}</strong> min remaining</span><span>{plan.weekly_minutes} min each week</span><span>From {calendarDate(plan.start_date)}</span>{!conflict && <button className="text-button" disabled={busy} onClick={() => void onRefresh()}>Refresh plan</button>}</div>
      <div className="button-row">
        <button type="button" className="button secondary" aria-describedby="calendar-scope"
          disabled={busy || conflict || !scheduled.length} onClick={downloadCalendar}>Download study calendar (.ics)</button>
      </div>
      <p id="calendar-scope" className="small-note">Snapshot of {lessons} saved {lessons === 1 ? "lesson" : "lessons"} and {reviews} {reviews === 1 ? "review" : "reviews"}.
        Includes overdue dates. Skipped and completed entries are excluded. Your calendar app handles repeat imports.</p>
      {plan.warnings.length > 0 && <aside className="plan-warnings" aria-label="Schedule warnings"><h2>Check your schedule</h2><ul>{plan.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul><p>Your chosen dates have been kept.</p></aside>}
      <div className="plan-entries">{plan.entries.map((entry, index) => <article key={entry.id} tabIndex={-1} ref={(node) => { if (node) entryRefs.current.set(entry.id, node); else entryRefs.current.delete(entry.id); }} className={`plan-entry ${entry.skipped ? "skipped" : ""}`} data-testid={entry.source_attempt_id ? `plan-review-${entry.source_attempt_id}` : `plan-entry-${entry.lesson_id}`} aria-label={entry.title}>
        <div className="plan-entry-heading"><span className="path-number">{String(index + 1).padStart(2, "0")}</span><div><h2>{entry.title}</h2><p>{entry.estimated_minutes} min · {entry.source_attempt_id ? "Review session" : "Lesson and concept practice"}</p></div><span className={`badge ${entry.completed ? "teal" : ""}`}>{entry.completed ? entry.source_attempt_id ? "Review complete" : "Activity complete" : entry.skipped ? "Skipped" : "Planned"}</span></div>
        <div className="plan-entry-controls"><form onSubmit={(event) => saveDate(event, entry)}><label><span className="sr-only">Scheduled date for {entry.title}</span><input aria-label={`Scheduled date for ${entry.title}`} type="date" min={plan.start_date} required value={dates[entry.id] ?? entry.scheduled_date} onChange={(event) => setDates((current) => ({ ...current, [entry.id]: event.target.value }))} disabled={busy || conflict} /></label><button type="submit" className="button secondary" disabled={busy || conflict || (dates[entry.id] ?? entry.scheduled_date) === entry.scheduled_date}>Save date</button></form><div className="button-row"><button className="text-button" disabled={busy || conflict} onClick={() => void onEdit(entry.id, { skipped: !entry.skipped }, plan.revision)}>{entry.skipped ? "Include in plan" : "Skip"}</button>{entry.source_attempt_id ? <><button className="text-button" disabled={busy || conflict} onClick={() => void onEdit(entry.id, { completed: !entry.completed }, plan.revision)}>{entry.completed ? "Reopen review" : "Mark review complete"}</button><button className="text-button" disabled={busy} onClick={() => onArchive(entry.source_attempt_id!)}>Open saved result</button></> : <button className="text-button" disabled={busy} onClick={() => onOpen(entry.lesson_id)}>Open lesson →</button>}</div></div>
      </article>)}</div>
      <p className="small-note">A lesson activity is complete after its lesson is marked studied and a practice is submitted. An expired practice alone does not complete it. Review sessions are marked complete by you and do not change the original practice result. This is a study checklist, not a skills or readiness assessment. Weeks are seven-day periods starting on the plan start date.</p>
    </> : <section className="plan-empty"><h2>Schedule your CKA lessons.</h2><p>Choose your weekly study time and start date to schedule {lessonCount} lesson activities. Your plan is created only when you select “Create study plan.”</p></section>}
  </>;
}
