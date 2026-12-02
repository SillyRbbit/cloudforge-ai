"use client";

import { useState, type FormEvent } from "react";
import type { Attempt, PracticeHistoryItem, StudyPlan } from "../lib/types";
import { ReviewLessonLink, savedAnswerFilter, useRestoreQuestion } from "./question-review";
import { calendarDate } from "./learning";

function savedAt(value: string | null) {
  return value ? new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" }).format(new Date(value)) : "Date unavailable";
}

function initialReviewDate(startDate?: string) {
  const today = new Date();
  const local = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  return startDate && startDate > local ? startDate : local;
}

export function PracticeHistoryPanel({ history, busy, onOpen, onRefresh, onLessons }: {
  history: PracticeHistoryItem[]; busy: boolean; onOpen: (id: string) => void;
  onRefresh: () => Promise<void>; onLessons: () => void;
}) {
  return <>
    <div className="page-heading"><div><p className="eyebrow">YOUR LEARNING RECORD</p><h1>Practice history</h1><p className="lead">Return to the answers and explanations saved with each completed practice. Your newest results appear first.</p></div><button className="button secondary" disabled={busy} onClick={() => void onRefresh()}>Refresh history</button></div>
    <div className="history-intro"><span><strong>{history.length}</strong> saved {history.length === 1 ? "result" : "results"}</span><p>Submitted and expired practices only. A past result does not replace a practice you have in progress.</p></div>
    {history.length ? <div className="history-list">{history.map((item) => <article key={item.id} data-testid={`history-attempt-${item.id}`} aria-label={`${item.lesson_title}, ${savedAt(item.submitted_at)}`} className="history-row">
      <div className="history-row-title"><span className={`badge ${item.status === "expired" ? "amber" : "teal"}`}>{item.status === "expired" ? "Time expired" : "Submitted"}</span><h2>{item.lesson_title}</h2><p>{savedAt(item.submitted_at)}</p></div>
      <div className="history-row-score"><strong>{item.score}<span> / {item.total}</span></strong><small>correct answers</small></div>
      <button className="button secondary" disabled={busy} onClick={() => onOpen(item.id)}>Open result <span aria-hidden="true">→</span></button>
    </article>)}</div> : <section className="plan-empty"><h2>Your learning record starts with practice.</h2><p>Once you submit a practice or its time expires, its saved result will appear here.</p><button className="button primary" disabled={busy} onClick={onLessons}>Browse lessons</button></section>}
    <p className="small-note">Scores reflect this small concept bank. Repeated attempts are not independent evidence of practical skills or certification readiness.</p>
  </>;
}

export function SavedResultPanel({ attempt, plan, busy, conflict, onHistory, onPlan, onScheduledReview, onSchedule, onRefreshPlan }: {
  attempt: Attempt; plan: StudyPlan | null; busy: boolean; conflict: boolean;
  onHistory: () => void; onPlan: () => void; onScheduledReview: (entryId: string) => void;
  onSchedule: (id: string, date: string, revision: number) => Promise<void>;
  onRefreshPlan: () => Promise<void>;
}) {
  const [filter, setFilter] = useState(savedAnswerFilter);
  const [reviewDate, setReviewDate] = useState(() => initialReviewDate(plan?.start_date));
  useRestoreQuestion(attempt.id);
  const scheduled = plan?.entries.find((entry) => entry.source_attempt_id === attempt.id);
  const answers = attempt.questions.map((question, index) => ({ question, index, review: attempt.review?.find((item) => item.item_id === question.id) }));
  const missed = answers.filter(({ question, review }) => question.selected_option_id !== null && review?.correct === false);
  const unanswered = answers.filter(({ question }) => question.selected_option_id === null);
  const shown = filter === "missed" ? missed : filter === "unanswered" ? unanswered : answers;

  const firstReview = shown.find(item => item.review?.correct === false) ?? shown[0] ?? answers[0];

  function schedule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (plan) void onSchedule(attempt.id, reviewDate, plan.revision);
  }

  return <section data-testid={`archived-attempt-${attempt.id}`} aria-label="Saved practice result">
    <button className="text-button back-link" disabled={busy} onClick={onHistory}>← Back to history</button>
    <div className="page-heading"><div><p className="eyebrow">PRACTICE HISTORY / SAVED RESULT</p><h1>Saved practice result</h1><p className="lead">{attempt.lesson_title}</p></div><span className={`badge ${attempt.status === "expired" ? "amber" : "teal"}`}>{attempt.status === "expired" ? "Time expired" : "Submitted"}</span></div>
    <div className="result-summary"><div><div className="result-score" aria-label={`Score: ${attempt.score} out of ${attempt.total}`}>{attempt.score}<span> / {attempt.total}</span></div><p>Correct answers</p></div><div className="result-copy"><p>{savedAt(attempt.submitted_at)} · Lesson revision {attempt.lesson_revision}</p><p>These are the choices, score, and explanations saved for this attempt. Reviewing them leaves your active practice unchanged.</p>{firstReview && <ReviewLessonLink className="button secondary" href={"#lesson/" + encodeURIComponent(attempt.lesson_id)}
        question={firstReview.question.id} number={firstReview.index + 1} filter={shown.length ? filter : "all"}>Review lesson</ReviewLessonLink>} <a className="text-button" href={"#practice/" + encodeURIComponent(attempt.lesson_id)}>Open practice for this lesson</a></div></div>
    <section className="follow-up-panel" aria-labelledby="follow-up-heading"><div><h2 id="follow-up-heading">Schedule a follow-up</h2><p>A 10-minute review brings you back to this saved result. Mark the review complete yourself after revisiting it.</p></div>
      {!plan ? <div className="follow-up-action"><p>Create your study plan first, then return to this saved result to choose a review date.</p><button className="button primary" disabled={busy} onClick={onPlan}>Create study plan</button></div> : scheduled ? <div className="follow-up-action"><span className="badge teal">{scheduled.completed ? "Review complete" : scheduled.skipped ? "Review skipped" : "Review scheduled"}</span><p>{calendarDate(scheduled.scheduled_date)} · {scheduled.estimated_minutes} minutes</p><button className="button secondary" disabled={busy} onClick={() => onScheduledReview(scheduled.id)}>View scheduled review</button></div> : <form onSubmit={schedule} className="follow-up-form"><label>Review date<input type="date" required min={plan.start_date} value={reviewDate} onChange={(event) => setReviewDate(event.target.value)} disabled={busy || conflict} /></label><button className="button primary" type="submit" disabled={busy || conflict}>{busy ? "Saving…" : "Schedule follow-up"}</button></form>}
      {conflict && <div className="notice error" role="alert"><p>The plan changed or this save could not be confirmed. Refresh the saved plan before scheduling again.</p><button className="button secondary" disabled={busy} onClick={() => void onRefreshPlan()}>Refresh plan</button></div>}
    </section>
    <section aria-label="Saved answer review" className="answer-review"><div className="section-title"><h2>Review your answers</h2></div>
      <div className="answer-filters" aria-label="Filter saved answers">{([['all', 'All answers', answers.length], ['missed', 'Missed answers', missed.length], ['unanswered', 'Unanswered', unanswered.length]] as const).map(([value, label, count]) => <button key={value} className="filter-button" aria-label={label} aria-pressed={filter === value} onClick={() => setFilter(value)}>{label}<span aria-hidden="true">{count}</span></button>)}</div>
      <p className="filter-help">Missed answers shows incorrect selections. Unanswered shows questions left blank.</p>
      <div aria-live="polite" className="sr-only">Showing {shown.length} {filter === "all" ? "saved answers" : filter === "missed" ? "missed answers" : "unanswered questions"}.</div>
      {shown.length ? shown.map(({ question, index, review }) => {
        const chosen = question.options.find((option) => option.id === question.selected_option_id);
        const correct = question.options.find((option) => option.id === review?.correct_option_id);
        return <article className="review-item" tabIndex={-1} id={"review-question-" + question.id} key={question.id} data-testid={`saved-question-${question.id}`}><div className="review-heading"><span className="path-number">{String(index + 1).padStart(2, "0")}</span><h3>{question.prompt}</h3><span className={`badge ${review?.correct ? "teal" : "amber"}`}>{review?.correct ? "Correct" : chosen ? "Missed" : "Unanswered"}</span></div><dl><div><dt>Your answer</dt><dd>{chosen?.text ?? "No answer selected"}</dd></div>{correct && <div><dt>Correct answer</dt><dd>{correct.text}</dd></div>}</dl>{review ? <p className="review-explanation">{review.explanation}</p> : <p className="review-explanation">The saved explanation is unavailable.</p>}
          {review && !review.correct && <p><ReviewLessonLink href={"#lesson/" + encodeURIComponent(attempt.lesson_id)}
            question={question.id} number={index + 1} filter={filter}>Review {attempt.lesson_title}</ReviewLessonLink></p>}</article>;
      }) : <p className="review-filter-empty">{filter === "missed" ? "No incorrect selections in this attempt." : "No unanswered questions in this attempt."}</p>}
    </section>
    <p className="small-note">Review sessions are self-reported study activity. They do not change the saved score or establish practical competency.</p>
  </section>;
}
