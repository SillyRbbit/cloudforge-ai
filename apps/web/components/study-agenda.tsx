"use client";

import { useEffect, useId, useRef, useState } from "react";
import { ApiError, request } from "../lib/api";
import { calendarEntries } from "../lib/study-calendar";
import type { CertificationCard, CertificationCatalog, CoachBlock, EnrollmentProgress, EnrollmentStudyPlan,
  FollowupView, StudyPlanResponse } from "../lib/types";
import { nextStep } from "./coach";
import { reviewTitle } from "./coach-followups";
import { delayedClaimHref } from "./delayed-claim-review";
import { calendarDate, useLocalStudyDay } from "./learning";
import styles from "./study-agenda.module.css";

export const studyAgendaHref = "/#study-agenda";

type CourseName = "CKA" | "AI-103" | "Terraform";
type Entry = {
  id: string;
  date: string;
  title: string;
  href: string;
  detail?: string;
  kind: "Lesson" | "Saved practice review" | "Delayed review" | "Coaching block";
};
type AgendaEntry = Entry & { course: CourseName; enrollment: string };
type Agenda = { entries: AgendaEntry[]; unavailable: CourseName[] };
type SessionError = (error: unknown) => Promise<boolean>;
const encode = encodeURIComponent;

function courseName(course: CertificationCard): CourseName | undefined {
  if (course.is_cka) return "CKA";
  if (course.vendor_id === "microsoft" && course.certification_id === "ai-103") return "AI-103";
  if (course.vendor_id === "hashicorp" && course.certification_id === "terraform-associate") return "Terraform";
}

function pendingReview(review: { status: string }) {
  return review.status === "scheduled" || review.status === "needs_repair";
}

async function ckaEntries(signal: AbortSignal): Promise<Entry[]> {
  const [study, followups, coaching] = await Promise.all([
    request<StudyPlanResponse>("/study-plan", { signal }),
    request<{ reviews: FollowupView[] }>("/coach/followups", { signal }),
    request<{ blocks: CoachBlock[] }>("/coach/blocks", { signal }),
  ]);
  return [
    ...calendarEntries(study.plan?.entries ?? []).map((entry): Entry => ({
      id: entry.id, date: entry.scheduled_date, title: entry.title,
      kind: entry.source_attempt_id ? "Saved practice review" : "Lesson",
      href: entry.source_attempt_id ? "#history/" + encode(entry.source_attempt_id) + "/" + encode(entry.lesson_id)
        : "#lesson/" + encode(entry.lesson_id),
    })),
    ...followups.reviews.flatMap((review): Entry[] => review.scheduled_date && pendingReview(review) ? [{
      id: review.id, date: review.scheduled_date, title: reviewTitle(review), kind: "Delayed review",
      href: "#coach-review/" + encode(review.id), detail: review.reason,
    }] : []),
    ...coaching.blocks.filter(block => block.status === "scheduled").map((block): Entry => ({
      id: block.id, date: block.scheduled_date, title: nextStep(block.activity).title, kind: "Coaching block",
      href: "#coach-block/" + encode(block.id),
    })),
  ];
}

async function portableEntries(enrollment: string, signal: AbortSignal): Promise<Entry[]> {
  const path = "/enrollments/" + encode(enrollment);
  const root = "#" + path.slice(1);
  const [plan, progress] = await Promise.all([
    request<EnrollmentStudyPlan>(path + "/study-plan", { signal }),
    request<EnrollmentProgress>(path + "/progress", { signal }),
  ]);
  const lessons = new Map(progress.lessons.map(lesson => [lesson.id, lesson]));
  return [
    ...plan.entries.flatMap((entry): Entry[] => {
      const lesson = lessons.get(entry.lesson_id);
      return lesson && !lesson.completed ? [{
        id: entry.id, date: entry.scheduled_date, title: lesson.title, kind: "Lesson",
        href: root + "/lessons/" + encode(entry.lesson_id),
      }] : [];
    }),
    ...(plan.criterion_reviews ?? []).filter(pendingReview).map((review): Entry => ({
      id: review.id, date: review.scheduled_date, title: review.title, kind: "Delayed review", href: review.href, detail: review.reason,
    })),
    ...(plan.claim_reviews ?? []).flatMap((review): Entry[] => review.scheduled_date && pendingReview(review) ? [{
      id: review.id, date: review.scheduled_date, title: "Delayed claim review", kind: "Delayed review", detail: review.reason,
      href: delayedClaimHref(enrollment, review.attempt_id, review.question_id, review.option_id),
    }] : []),
    ...(plan.coach_blocks ?? []).map((block): Entry => ({
      id: block.id, date: block.scheduled_date, title: block.activity.title, kind: "Coaching block", href: block.activity.href,
    })),
  ];
}

async function readAgenda(signal: AbortSignal): Promise<Agenda> {
  const { courses } = await request<CertificationCatalog>("/certifications", { signal });
  const enrolled = courses.flatMap(card => {
    const course = courseName(card);
    return course && card.enrollment_id ? [{ course, enrollment: card.enrollment_id }] : [];
  });
  const results = await Promise.allSettled(enrolled.map(({ course, enrollment }) =>
    course === "CKA" ? ckaEntries(signal) : portableEntries(enrollment, signal)));
  const entries: AgendaEntry[] = [];
  const unavailable = new Set<CourseName>();
  for (const [index, result] of results.entries()) {
    const { course, enrollment } = enrolled[index];
    if (result.status === "fulfilled") {
      entries.push(...result.value.map(entry => ({ ...entry, course, enrollment })));
    } else {
      if (result.reason instanceof ApiError && result.reason.status === 401) throw result.reason;
      unavailable.add(course);
    }
  }
  entries.sort((a, b) => a.date.localeCompare(b.date) || a.course.localeCompare(b.course) ||
    a.title.localeCompare(b.title) || a.id.localeCompare(b.id));
  return { entries, unavailable: [...unavailable] };
}

function AgendaGroup({ title, entries, empty }: { title: string; entries: AgendaEntry[]; empty?: string }) {
  const descriptionId = useId();
  return <section className={styles.group} aria-label={title}>
    <h2>{title}</h2>
    {entries.length ? <ul>{entries.map((entry, index) => {
      const detailId = entry.detail ? descriptionId + "-" + index : undefined;
      return <li key={entry.enrollment + "/" + entry.kind + "/" + entry.id}>
        <div><a href={"/" + entry.href} aria-describedby={detailId}>{entry.title}</a>
          <p>{entry.course} · {entry.kind}</p>
          {detailId && <p id={detailId}>{entry.detail}</p>}</div>
        <time dateTime={entry.date}>{calendarDate(entry.date)}</time>
      </li>;
    })}</ul> : empty && <p>{empty}</p>}
  </section>;
}

export function StudyAgenda({ onSessionError }: { onSessionError: SessionError }) {
  const today = useLocalStudyDay();
  const heading = useRef<HTMLHeadingElement>(null);
  const [agenda, setAgenda] = useState<Agenda | null>(null);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);

  useEffect(() => { heading.current?.focus({ preventScroll: true }); }, []);
  useEffect(() => {
    const controller = new AbortController();
    setAgenda(null);
    setError("");
    readAgenda(controller.signal).then(result => {
      if (!controller.signal.aborted) setAgenda(result);
    }).catch(async (problem: unknown) => {
      if (!controller.signal.aborted && !await onSessionError(problem)) {
        setError("Your saved study agenda could not be loaded.");
      }
    });
    return () => controller.abort();
  }, [reload, onSessionError]);

  const overdue = agenda?.entries.filter(entry => entry.date < today) ?? [];
  const partial = Boolean(agenda?.unavailable.length);
  return <div className={styles.agenda}>
    <nav className="course-tools button-row" aria-label="Study agenda navigation">
      <a href="/">Dashboard</a>
      <a href="/#certifications">Certification catalog</a>
    </nav>
    <header className={styles.heading}>
      <h1 ref={heading} tabIndex={-1}>Study agenda</h1>
      <button type="button" className="button secondary" disabled={!agenda && !error}
        onClick={() => setReload(value => value + 1)}>Refresh agenda</button>
    </header>
    {error && <p className="notice error" role="alert">{error}</p>}
    {!agenda && !error && <p role="status">Loading your saved activities…</p>}
    {agenda && <>
      {partial && <p className="notice error" role="alert">
        Could not load saved activities for {agenda.unavailable.join(", ")}. Refresh the agenda to try again.
      </p>}
      <AgendaGroup title="Due today" entries={agenda.entries.filter(entry => entry.date === today)}
        empty={partial ? "No available activities due today." : "No saved activities due today."} />
      <AgendaGroup title="Upcoming" entries={agenda.entries.filter(entry => entry.date > today)}
        empty={partial ? "No available upcoming activities." : "No upcoming saved activities."} />
      {overdue.length > 0 && <AgendaGroup title="Overdue" entries={overdue} />}
    </>}
  </div>;
}
