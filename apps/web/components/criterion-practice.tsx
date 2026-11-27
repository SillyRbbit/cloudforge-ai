"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "../lib/api";
import type { CriterionPracticeView, EnrollmentAttempt } from "../lib/types";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import { calendarDate } from "./learning";
import { ScheduleControls } from "./review-schedule-controls";

export type CriterionPhase = "immediate" | "delayed";
type Props = {
  root: string; path: string; attempt: EnrollmentAttempt; question: EnrollmentAttempt["questions"][number];
  phase: CriterionPhase; checkNumber?: number; csrf: string; onSessionError: (error: unknown) => Promise<boolean>;
};
type Command = "start" | "hint" | "check" | "accept" | "reschedule" | "skip";
const labels = {
  incorrect: "Incorrect answer", first_unassisted: "First unassisted pass", assisted: "Assisted pass",
  correction: "Correction", repeat: "Repeat practice pass",
};
const reviewLabels = { offered: "Review offered", scheduled: "Scheduled", needs_repair: "Needs correction",
  completed: "Completed", skipped: "Skipped" };

export function CriterionPractice(props: Props) {
  const findingPath = "/findings/" + encodeURIComponent(props.question.id);
  const resultHref = props.root + "/attempts/" + encodeURIComponent(props.attempt.id);
  const findingHref = resultHref + findingPath;
  const path = props.path + findingPath + "/criterion-practice?phase=" + props.phase;
  const record = useSavedRecord<CriterionPracticeView>(path, props.onSessionError);
  const title = props.phase === "delayed" ? "Delayed criterion review" : "Practice the criterion I missed";
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus({ preventScroll: true }); }, []);
  return <>
    <div className="page-heading"><div><p className="eyebrow">{props.attempt.lesson_title} · Release {props.attempt.pack_revision}</p>
      <h1 tabIndex={-1} ref={heading}>{title}</h1></div></div>
    <section className="cert-card" aria-label="Original assessment finding">
      <h2>Original missed criterion</h2><p>{props.question.prompt}</p>
      <p>Submitted assessment score · {props.attempt.score} / {props.attempt.total}</p>
      <nav className="button-row" aria-label="Source evidence">
        <a href={findingHref}>Open original finding</a>
        <a href={resultHref}>Open full submitted result</a>
      </nav>
    </section>
    {record.data ? <PracticeBody {...props} path={path} findingHref={findingHref} initial={record.data} refresh={record.retry} />
      : record.error ? <p className="notice error" role="alert">{record.error} <button className="text-button" onClick={record.retry}>Reload criterion practice</button></p>
        : <p role="status">Opening your saved criterion practice…</p>}
  </>;
}

function PracticeBody({ root, path, findingHref, attempt, initial, refresh, phase, checkNumber, csrf, onSessionError }: Props & {
  findingHref: string; initial: CriterionPracticeView; refresh: () => void;
}) {
  const [view, setView] = useState(initial);
  const [answer, setAnswer] = useState("");
  const mutation = useSavedMutation(onSessionError);
  const busy = mutation.pending || mutation.conflict;
  const { item, checks, review } = view;
  const base = findingHref + "/criterion-practice/";
  const href = base + phase;
  const latest = checks.at(-1);
  const selected = checks.find(c => c.number === checkNumber);
  const delayed = phase === "delayed";
  const available = !delayed || !!review?.available;
  const hasPassed = !!latest && latest.outcome !== "incorrect";
  const checkHref = (number: number) => href + "/checks/" + number;
  function send(command: Command, fields: { answer?: string; scheduled_date?: string } = {}) {
    void mutation.run(async signal => {
      const next = await request<CriterionPracticeView>(path, { method: "POST", csrf, signal,
        body: { command, revision: view.revision, ...fields } });
      if (signal.aborted) return;
      setView(next);
      if (command === "check") {
        const recorded = next.checks.find(c => c.number === checks.length + 1 && c.answer === fields.answer);
        if (!recorded) throw new Error("Reopen your saved checks to confirm the submitted answer.");
        window.location.assign(checkHref(recorded.number));
      }
    });
  }
  if (checkNumber !== undefined && !selected) return <p role="alert">This saved criterion check is unavailable.
    {" "}<a href={href}>Open criterion practice history</a></p>;

  const schedule = review && (!selected || selected === latest);
  return <section className="panel overlay-card" aria-label={delayed ? "Delayed criterion review" : "Immediate criterion practice"}>
    <p className="eyebrow">{view.objective_id} · Local scenario practice</p>
    {!item && (available ? <>
      <p>{delayed ? "Try the same skill again with a delayed practice scenario." : "Try a short scenario for the skill behind your original miss."}</p>
      <button className="button primary" disabled={busy} onClick={() => send("start")}>
        {delayed ? "Start delayed criterion review" : "Start criterion practice"}</button>
    </> : <p>{review?.status === "scheduled" && review.scheduled_date
      ? "Start the delayed review on or after " + calendarDate(review.scheduled_date) + "."
      : "A scheduled review is required before starting delayed practice."}</p>)}
    {item && <>
      <h2>Practice scenario</h2><p>{item.scenario}</p>
      <p className="small-note">Item {item.id} · Revision {item.revision}{view.prior_exposure ? " · Previously seen" : ""}</p>
      {selected ? <section aria-label="Saved criterion result">
        <h3>{labels[selected.outcome]}</h3>
        <p>{item.prompt}</p><p>Check {selected.number} · Your answer: {item.options.find(o => o.id === selected.answer)?.text ?? selected.answer}</p>
        <p>{selected.explanation}</p>
        {selected.hint_used && <aside className="notice" aria-label="Saved practice hint">
          <strong>Hint used for this check</strong>{view.hint && <p>{view.hint}</p>}</aside>}
        <div className="button-row">
          {delayed && <a className="button secondary" href={checkHref(selected.number) + "/coach"}>Coach me after my criterion recheck</a>}
          {selected === latest && selected.outcome === "incorrect" && available && <a className="button secondary" href={href}>Try again</a>}
        </div>
      </section> : hasPassed && latest ? <p>{labels[latest.outcome]} · <a href={checkHref(latest.number)}>Open saved result</a></p>
        : available ? <>
          <form className="foundry-form" onSubmit={event => { event.preventDefault(); send("check", { answer }); }}>
            <fieldset disabled={busy}><legend>{item.prompt}</legend>
              {item.options.map(option => <label key={option.id}>
                <input type="radio" name="criterion-prediction" checked={answer === option.id}
                  onChange={() => setAnswer(option.id)} />{option.text}
              </label>)}
            </fieldset>
            <div className="button-row">
              <button className="button primary" disabled={busy || !answer}>Check my answer</button>
              {!view.hint && <button type="button" className="button secondary" disabled={busy}
                onClick={() => send("hint")}>Show targeted hint</button>}
            </div>
          </form>
          {view.hint && <aside className="notice" aria-label="Saved practice hint"><strong>Targeted hint</strong><p>{view.hint}</p></aside>}
        </> : <p>The next check opens on the scheduled review date.</p>}
    </>}
    {checks.length > 0 && <nav aria-label="Saved criterion checks"><h3>Saved checks</h3>
      <ul>{checks.map(c => <li key={c.number}><a href={checkHref(c.number)} aria-current={selected === c ? "page" : undefined}>Open check {c.number}</a>
        {" · "}{labels[c.outcome]}</li>)}</ul></nav>}
    {schedule && review && <section aria-label="Three-day criterion review">
      <h3>Three-day criterion review</h3>
      <p>{reviewLabels[review.status]}{review.scheduled_date ? <> · <time dateTime={review.scheduled_date}>{calendarDate(review.scheduled_date)}</time></>
        : review.status === "offered" && <> · Suggested for <time dateTime={review.suggested_date}>{calendarDate(review.suggested_date)}</time></>}</p>
      {(review.status === "offered" || review.status === "scheduled" || review.status === "needs_repair") &&
        <ScheduleControls key={view.revision} busy={busy} review={review}
          onChange={(_, command, date) => send(command, { scheduled_date: date })} />}
    </section>}
    <nav className="button-row" aria-label="Criterion practice navigation">
      {delayed ? <a href={base + "immediate"}>Open immediate practice</a>
        : review && review.status !== "offered" && review.status !== "skipped" && <a href={base + "delayed"}>Open delayed criterion review</a>}
      {hasPassed && <a href={root + "/lessons/" + encodeURIComponent(attempt.lesson_id)}>Open assessment for another attempt</a>}
    </nav>
    {mutation.error && <p role="alert" className="notice error">{mutation.error} <button className="text-button" onClick={refresh}>Reload criterion practice</button></p>}
  </section>;
}
