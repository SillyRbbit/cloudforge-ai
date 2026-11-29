"use client";

import { useEffect, useId, useState, type ReactNode } from "react";
import { ApiError, request } from "../lib/api";
import { useCourseDraftSave } from "../lib/course-switch";
import { buildStudyCalendar } from "../lib/study-calendar";
import type { EnrollmentStudyPlan } from "../lib/types";
import { PlannedCoachBlocks } from "./ai103-course-coach";
import { delayedClaimHref } from "./delayed-claim-review";
import { calendarDate, localToday } from "./learning";

type Props = {
  enrollmentId: string;
  csrf: string;
  lessons: { id: string; title: string }[];
  onDirty?: (dirty: boolean) => void;
  onOpenLesson: (lessonId: string) => void;
  refreshVersion?: number;
  onDateSaved?: () => void;
  allowSavedStudyActions?: boolean;
};

type StudyDate = EnrollmentStudyPlan["entries"][number];

function StudyAgenda({ entries, lessons, renderEntry }: {
  entries: StudyDate[];
  lessons: Props["lessons"];
  renderEntry: (entry: StudyDate) => ReactNode;
}) {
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

  const order = new Map(lessons.map((lesson, index) => [lesson.id, index]));
  const groups: Record<"Today" | "Upcoming" | "Earlier", StudyDate[]> = { Today: [], Upcoming: [], Earlier: [] };
  for (const entry of entries) {
    const day = entry.scheduled_date;
    const group = day === today ? "Today" : day > today ? "Upcoming" : "Earlier";
    groups[group].push(entry);
  }
  return <>{Object.entries(groups).map(([name, items]) => {
    if (!items.length) return null;
    items.sort((a, b) => {
      const days = a.scheduled_date.localeCompare(b.scheduled_date);
      if (days) return name === "Earlier" ? -days : days;
      return (order.get(a.lesson_id) ?? lessons.length) - (order.get(b.lesson_id) ?? lessons.length);
    });
    return <section key={name} aria-label={name}>
      <h3>{name}</h3>
      <ul>{items.map(renderEntry)}</ul>
    </section>;
  })}</>;
}

export function EnrollmentPlan(props: Props) {
  return <LessonDates key={props.enrollmentId} {...props} />;
}

function LessonDates({ enrollmentId, csrf, lessons, onDirty, onOpenLesson, refreshVersion, onDateSaved, allowSavedStudyActions = false }: Props) {
  const savedDateDescriptionId = useId();
  const calendarDescriptionId = useId();
  const path = `/enrollments/${encodeURIComponent(enrollmentId)}/study-plan`;
  const [plan, setPlan] = useState<EnrollmentStudyPlan | null>(null);
  const [lessonId, setLessonId] = useState(lessons[0]?.id ?? "");
  const [editedDate, setEditedDate] = useState<string | null>(null);
  const storedDate = plan?.entries.find(entry => entry.lesson_id === lessonId)?.scheduled_date ?? "";
  const selectedTitle = lessons.find(lesson => lesson.id === lessonId)?.title ?? lessonId;
  const date = editedDate ?? storedDate;
  const dirty = Boolean(editedDate) && editedDate !== storedDate;
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    request<EnrollmentStudyPlan>(path, { signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setPlan(value);
    }).catch((error: Error) => {
      if (!controller.signal.aborted) setNotice(error.message);
    });
    return () => controller.abort();
  }, [path, reload, refreshVersion]);

  useEffect(() => {
    onDirty?.(dirty);
    return () => onDirty?.(false);
  }, [dirty, onDirty]);

  async function save() {
    if (!plan || !dirty || busy) return false;
    setBusy(true);
    try {
      setPlan(await request<EnrollmentStudyPlan>(path, {
        method: "PUT", csrf, body: { lesson_id: lessonId, scheduled_date: date, revision: plan.revision },
      }));
      setEditedDate(null);
      setNotice("Study date saved.");
      onDateSaved?.();
      return true;
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Your date could not be saved.");
      if (error instanceof ApiError && error.status === 409) {
        setPlan(null);
        setReload(value => value + 1);
      }
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function removeDate() {
    if (!allowSavedStudyActions || !plan || !storedDate || busy) return;
    setBusy(true);
    setNotice("");
    try {
      setPlan(await request<EnrollmentStudyPlan>(`${path}/lessons/${encodeURIComponent(lessonId)}?revision=${plan.revision}`, {
        method: "DELETE", csrf,
      }));
      setEditedDate(null);
      setNotice(`Study date removed for ${selectedTitle}.`);
      onDateSaved?.();
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        setPlan(null);
        setEditedDate(null);
        setReload(value => value + 1);
        setNotice("Study dates changed. Review the updated saved date and select Remove study date again if you still want to remove it.");
      } else {
        setNotice(error instanceof Error ? error.message : "Your study date could not be removed.");
      }
    } finally {
      setBusy(false);
    }
  }

  function downloadCalendar() {
    if (!allowSavedStudyActions || !plan?.entries.length || busy) return;
    try {
      const calendar = buildStudyCalendar(plan.entries, lessons);
      const href = URL.createObjectURL(new Blob([calendar], { type: "text/calendar;charset=utf-8" }));
      const anchor = document.createElement("a");
      try {
        anchor.href = href;
        anchor.download = "terraform-associate-004-study-plan.ics";
        anchor.hidden = true;
        document.body.append(anchor);
        anchor.click();
        setNotice("Study calendar download requested.");
      } finally {
        anchor.remove();
        window.setTimeout(() => URL.revokeObjectURL(href), 1000);
      }
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Your study calendar could not be downloaded.");
    }
  }

  useCourseDraftSave(dirty && !busy && plan ? save : null);

  function renderEntry(entry: StudyDate) {
    return <li key={entry.id}>
      <a href={`#enrollments/${encodeURIComponent(enrollmentId)}/lessons/${encodeURIComponent(entry.lesson_id)}`}
        onClick={event => {
          if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          onOpenLesson(entry.lesson_id);
        }}>
        {lessons.find(lesson => lesson.id === entry.lesson_id)?.title ?? entry.lesson_id}
      </a>{" · "}<time dateTime={entry.scheduled_date}>{calendarDate(entry.scheduled_date)}</time>
    </li>;
  }

  const claimReviews = plan?.claim_reviews ?? [];
  if (lessons.length === 0) return null;
  return <section className="panel overlay-card" aria-label="Course study plan">
    <h2>Course study plan</h2>
    <PlannedCoachBlocks blocks={plan?.coach_blocks ?? []} />
    {!!plan?.criterion_reviews?.length && <section aria-label="Criterion reviews"><h3>Criterion reviews</h3>
      <ul className="ai103-blocks">{plan.criterion_reviews.map(review => <li key={review.id}>
        <strong>{review.title}</strong>
        <p><time dateTime={review.scheduled_date}>{calendarDate(review.scheduled_date)}</time> · {review.status === "completed" ? "Completed" :
          review.status === "needs_repair" ? "Needs correction" : review.available ? "Ready to start" : "Scheduled"}</p>
        <p>{review.reason}</p>
        <div className="button-row"><a href={review.href}>Open delayed criterion review</a>
          <a href={review.evidence_href}>Open supporting result</a></div>
      </li>)}</ul></section>}
    {plan && (plan.entries.length === 0 ? <p>No lessons scheduled.</p>
      : allowSavedStudyActions ? <StudyAgenda entries={plan.entries} lessons={lessons} renderEntry={renderEntry} />
      : <ul>{plan.entries.map(renderEntry)}</ul>)}
    {allowSavedStudyActions && plan && plan.entries.length > 0 && <div>
      <p id={calendarDescriptionId}>This file is a snapshot of your saved study dates. Download it again after you move or remove a date. Manage previously imported events in your calendar app.</p>
      <button type="button" className="text-button" aria-describedby={calendarDescriptionId} disabled={busy} onClick={downloadCalendar}>Download study calendar (.ics)</button>
    </div>}
    {claimReviews.length > 0 && <div><h3>Claim reviews</h3><ul>
      {claimReviews.map(review => <li key={review.id}>
        <a href={delayedClaimHref(enrollmentId, review.attempt_id, review.question_id, review.option_id)}>Open delayed claim review</a>
        {review.scheduled_date && <> · <time dateTime={review.scheduled_date}>{calendarDate(review.scheduled_date)}</time></>}
        {" · "}{review.status === "completed" ? "Completed" : review.status === "needs_repair" ? "Needs correction" : review.available ? "Ready to start" : "Scheduled"}
      </li>)}
    </ul></div>}
    <form onSubmit={event => { event.preventDefault(); void save(); }}>
      <fieldset disabled={busy || !plan}>
        <label>Lesson to schedule<select value={lessonId} onChange={event => {
          setLessonId(event.target.value);
          setEditedDate(null);
          setNotice("");
        }}>{lessons.map(lesson => <option key={lesson.id} value={lesson.id}>{lesson.title}</option>)}</select></label>
        <label>Study date<input required type="date" value={date} onChange={event => { setEditedDate(event.target.value); setNotice(""); }} /></label>
      </fieldset>
      <button type="submit" className="button secondary" disabled={busy || !dirty || !plan}>Save study date</button>
    </form>
    {allowSavedStudyActions && plan && storedDate && <section aria-label="Selected saved study date">
      <p id={savedDateDescriptionId}>Saved study date for <strong>{selectedTitle}</strong>: <time dateTime={storedDate}>{calendarDate(storedDate)}</time>.</p>
      <button type="button" className="text-button" aria-describedby={savedDateDescriptionId} disabled={busy} onClick={() => void removeDate()}>Remove study date</button>
    </section>}
    {notice && <p role="status">{notice}</p>}
    {!plan && notice && <button type="button" className="text-button" onClick={() => setReload(value => value + 1)}>Reload study dates</button>}
  </section>;
}
