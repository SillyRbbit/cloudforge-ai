"use client";

import { useEffect, useRef } from "react";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import type { DashboardCourse } from "../lib/types";
import { attemptUrl, catalogHref, resumeUrl } from "./certifications";

type Attempt = DashboardCourse["attempts"][number];
type Controls = { csrf: string; onSessionError: (error: unknown) => Promise<boolean> };
export type ReturnActivity = { href: string; title: string; course: string };

function enrollmentRoot(row: DashboardCourse) {
  return "#enrollments/" + encodeURIComponent(row.course.enrollment_id!);
}

function activityTitle(row: DashboardCourse, id: string | null) {
  return row.lessons.find(lesson => lesson.id === id)?.title;
}

function attemptNumber(row: DashboardCourse, attempt: Attempt) {
  const related = row.attempts.filter(item => item.lesson_id === attempt.lesson_id);
  return related.length - related.findIndex(item => item.id === attempt.id);
}

function coursePosition(row: DashboardCourse) {
  if (row.resume.kind === "final") return "Final assessment";
  if (row.resume.kind === "completion") return "Course completion";
  return activityTitle(row, row.resume.lesson_id);
}

function ContinueCourse({ row, openLesson, pending }: {
  row: DashboardCourse; openLesson: (row: DashboardCourse, id: string) => void; pending: boolean;
}) {
  const root = enrollmentRoot(row);
  const drafts = row.attempts.filter(a => a.status === "in_progress");
  const closed = row.attempts.filter(a => a.status !== "in_progress");
  const latestResult = closed.find(a => a.id === row.resume.target_id) ?? closed[0];
  const atResult = latestResult && row.resume.kind === "practice" && (
    row.resume.target_id === latestResult.id || (row.course.is_cka && row.resume.target_id === latestResult.lesson_id)
  );
  const path = row.study_path ?? [];
  const step = atResult ? path.indexOf(latestResult.lesson_id) : -1;
  const next = step >= 0 ? row.lessons.find(l => l.id === path[step + 1]) : undefined;
  const position = coursePosition(row);
  const final = row.latest_final;
  const atFinal = final && (row.resume.kind === "final" || row.resume.kind === "completion");
  return <article className="dashboard-activity" aria-label={row.course.title}>
    <h3>{row.course.title}</h3>
    {drafts.map(a => <div key={a.id} className="dashboard-action">
      <div><strong>{activityTitle(row, a.lesson_id) ?? "Practice"} · Attempt {attemptNumber(row, a)}</strong>
        <p>Deadline <time dateTime={a.deadline_at}>{new Date(a.deadline_at).toLocaleString()}</time></p></div>
      <a className="button primary" href={attemptUrl(row.course, root, a)}>Resume practice</a>
    </div>)}
    {!drafts.length && !atResult && !atFinal && <div className="dashboard-action">
      <strong>{position ?? row.course.title}</strong>
      <a className="button primary" href={resumeUrl(row, root)}>{position ? "Continue activity" : "Open course"}</a>
    </div>}
    {final && <div className="dashboard-action">
      <div><strong>Final assessment · Attempt {final.number}</strong>
        <p>{final.status === "submitted" ? `Knowledge questions · ${final.score} / ${final.total}` : "In progress"}</p></div>
      <a className="text-button" href={"/?course=cka#course/final/" + encodeURIComponent(final.id)}>
        {final.status === "submitted" ? "Review result" : "Resume final assessment"}</a>
    </div>}
    {next && <button className="button primary" disabled={pending} onClick={() => openLesson(row, next.id)}>Continue to {next.title}</button>}
    {latestResult && <div className="dashboard-action">
      <div><strong>{activityTitle(row, latestResult.lesson_id) ?? "Practice"} · Attempt {attemptNumber(row, latestResult)}</strong>
        <p>{latestResult.status === "expired" ? "Expired" : "Submitted"} · {latestResult.score} / {latestResult.total}</p></div>
      <a className="text-button" href={attemptUrl(row.course, root, latestResult)}>Review result</a>
    </div>}
  </article>;
}

export function LearnerDashboard({ firstName, returnActivity, csrf, onSessionError }: Controls & {
  firstName: string; returnActivity: ReturnActivity | null;
}) {
  const {data, error, retry} = useSavedRecord<DashboardCourse[]>("/dashboard/courses", onSessionError);
  const mutation = useSavedMutation(onSessionError);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (window.location.hash === "#dashboard") heading.current?.focus({ preventScroll: true }); }, []);
  useEffect(() => {
    if (!data) return;
    const deadlines = data.flatMap(row => row.attempts.filter(a => a.status === "in_progress").map(a => Date.parse(a.deadline_at) - Date.parse(row.server_now)));
    const onFocus = () => { if (!document.hidden) retry(); };
    document.addEventListener("visibilitychange", onFocus);
    const timer = deadlines.length ? window.setTimeout(retry, Math.max(1000, Math.min(...deadlines) + 250)) : undefined;
    return () => { document.removeEventListener("visibilitychange", onFocus); window.clearTimeout(timer); };
  }, [data, retry]);
  function openLesson(row: DashboardCourse, id: string) {
    const api = "/enrollments/" + encodeURIComponent(row.course.enrollment_id!);
    void mutation.run(async signal => {
      await request(api + "/position", {method: "PUT", csrf, signal, body: {lesson_id: id}});
      if (!signal.aborted) window.location.assign(row.course.is_cka ? "/?course=cka#lesson/" + encodeURIComponent(id)
        : enrollmentRoot(row) + "/lessons/" + encodeURIComponent(id));
    });
  }
  const continuing = data?.filter(row => !row.course.is_cka || row.position_saved || row.attempts.length || row.lessons_completed || row.latest_final)
    .sort((a, b) => Number(b.attempts.some(item => item.status === "in_progress")) - Number(a.attempts.some(item => item.status === "in_progress")));
  const topics = data?.flatMap(row => row.review_topics.map(topic => ({row, topic}))) ?? [];
  return <div className="learner-dashboard">
    <div className="page-heading"><h1 tabIndex={-1} ref={heading}>Keep building, {firstName}.</h1></div>
    {!data ? error ? <div role="alert">{error} <button className="text-button" onClick={retry}>Retry dashboard</button></div>
      : <p role="status">Loading your courses…</p> : <>
      <section aria-labelledby="continue-heading"><h2 id="continue-heading">Continue learning</h2>
        {returnActivity && <p><a href={returnActivity.href}>Return to {returnActivity.title}</a> · {returnActivity.course}</p>}
        {continuing?.length ? continuing.map(row => <ContinueCourse key={row.course.enrollment_id} row={row} openLesson={openLesson} pending={mutation.pending} />)
          : <div className="dashboard-activity"><p>Choose a certification to start studying.</p><a className="button primary" href={catalogHref}>Find a course</a></div>}
      </section>
      <section aria-labelledby="my-courses-heading"><h2 id="my-courses-heading">My courses</h2>
        {data.length ? <div className="cert-grid">{data.map(row => <article key={row.course.enrollment_id} className="cert-card">
          <h3>{row.course.title}</h3>
          <p>{row.lessons_completed} of {row.course.lesson_count} lessons marked studied</p>
          {(row.position_saved || row.attempts.length > 0) && coursePosition(row) && <p>Course position · {coursePosition(row)}</p>}
          <a className="button secondary" href={enrollmentRoot(row)}>Open course</a>
        </article>)}</div> : <p>Your courses will appear here after enrollment.</p>}
      </section>
      {topics.length > 0 && <section aria-labelledby="revisit-heading"><h2 id="revisit-heading">Topics to revisit</h2>
        <ul className="course-syllabus">{topics.map(({row, topic}) => {
          const a = row.attempts.find(item => item.id === topic.attempt_id)!;
          const earlier = row.attempts.filter(item => item.id !== a.id && item.lesson_id === a.lesson_id && item.status !== "in_progress");
          return <li key={a.id}><strong>{topic.title}</strong><p>{row.course.title}</p>
            {topic.objectives.length > 0 && <ul>{topic.objectives.map(objective => <li key={objective}>{objective}</li>)}</ul>}
            <div className="button-row"><a href={attemptUrl(row.course, enrollmentRoot(row), a)}>Attempt {attemptNumber(row, a)} · {a.score} / {a.total}</a>
              {topic.review_lessons.map(l => <button className="text-button" disabled={mutation.pending} key={l.id} onClick={() => openLesson(row, l.id)}>Review {l.title}</button>)}</div>
            {earlier.length > 0 && <details><summary>Earlier results for this activity</summary>
              <ul>{earlier.map(item => <li key={item.id}><a href={attemptUrl(row.course, enrollmentRoot(row), item)}>
                Attempt {attemptNumber(row, item)} · {item.score} / {item.total}
              </a></li>)}</ul>
            </details>}
          </li>;
        })}</ul></section>}
      {mutation.error && <p role="alert">{mutation.error}</p>}
    </>}
  </div>;
}
