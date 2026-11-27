"use client";

import { useEffect, useState } from "react";
import { ApiError, request } from "../lib/api";
import type { CoachScope, FollowupView, ScheduledReviewEntry } from "../lib/types";
import { calendarDate, localToday } from "./learning";
import { CheckedManifest, ExerciseEditor } from "./exercise";
import { delayedClaimHref } from "./delayed-claim-review";
import { ScheduleControls } from "./review-schedule-controls";
import { OutageRecheck } from "./checkpoint";

export type FollowupRoute = { id: string; screen: "detail" | "exercise" | "result"; resultId?: string };
type Surface = "coach" | "dashboard" | "plan" | "detail" | "checkpoint";
type Command = "accept" | "reschedule" | "skip";


const reviewTitles: Record<FollowupView["objective_id"], string> = {
  "networking-02": "Delayed NetworkPolicy review",
  "workloads-02": "Delayed configuration review",
  "troubleshooting-05": "Delayed Service troubleshooting review",
};

export function reviewTitle(review: Pick<FollowupView, "kind" | "objective_id">) {
  return review.kind === "outage" ? "Diagnose the outage recheck" : reviewTitles[review.objective_id];
}

const statuses: Record<FollowupView["status"], string> = {
  offered: "Offered", skipped: "Skipped", scheduled: "Scheduled", needs_repair: "Needs repair", completed: "Completed",
};
const followupOutcomes: Record<NonNullable<FollowupView["outcome"]>, string> = {
  first_unassisted: "First delayed check passed without a coach hint.",
  after_repair: "Follow-up passed after a repair.",
  hinted_repair: "Follow-up passed after repair with a hint.",
  unassisted_repair: "Follow-up passed after repair without a hint.",
  practice_pass: "Practice check passed.",
};

export function reviewOutcomeLabel(kind: FollowupView["kind"], outcome: NonNullable<FollowupView["outcome"]>) {
  if (kind === "outage" && outcome === "practice_pass") return "Repeat practice pass.";
  return followupOutcomes[outcome];
}

function ReviewEvidence({ review }: { review: FollowupView }) {
  return <p data-testid="followup-evidence">{review.reason}</p>;
}

function ReviewOutcome({ review }: { review: FollowupView }) {
  return <>
    {review.outcome && <p className="delayed-outcome" data-testid="followup-outcome">{reviewOutcomeLabel(review.kind, review.outcome)}</p>}
    {review.recommendation && <p data-testid="followup-recommendation">{review.recommendation}</p>}
  </>;
}

type Props = {
  surface: Surface;
  ckaAvailable?: boolean;
  route?: FollowupRoute;
  coachRevision?: number;
  scope?: CoachScope;
  sourceResultId?: string;
  onScheduleChanged?: () => void;
  csrf: string;
  onOpen: (route: FollowupRoute) => void;
  onPlan: () => void;
  onCoach?: () => void;
  currentActivity?: boolean;
  onSessionError: (error: unknown) => Promise<boolean>;
  onDraftChange: (dirty: boolean) => void;
};

export function CoachFollowups({ surface, ckaAvailable = true, route, coachRevision, scope = "dashboard", sourceResultId, csrf, onOpen, onPlan, onCoach, currentActivity, onScheduleChanged, onSessionError, onDraftChange }: Props) {
  const [reviews, setReviews] = useState<FollowupView[]>([]);
  const [scheduledClaims, setScheduledClaims] = useState<ScheduledReviewEntry[]>([]);
  const [claimsError, setClaimsError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [reload, setReload] = useState(0);
  const detail = surface === "detail";
  const id = route?.id ?? sourceResultId;

  useEffect(() => {
    if (surface !== "dashboard") return;
    const controller = new AbortController();
    setClaimsError("");
    request<{ reviews: ScheduledReviewEntry[] }>("/dashboard/scheduled-reviews", { signal: controller.signal })
      .then(data => {
        if (!controller.signal.aborted) setScheduledClaims(data.reviews.filter(review => review.kind === "ai103_claim"));
      }).catch(async (problem: unknown) => {
        if (!controller.signal.aborted && !await onSessionError(problem)) {
          setClaimsError(problem instanceof Error ? problem.message : "Scheduled claim reviews could not be loaded.");
        }
      });
    return () => controller.abort();
  }, [surface, reload, onSessionError]);

  useEffect(() => {
    if (!ckaAvailable) {
      setReviews([]);
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    const opts = { signal: controller.signal };
    setLoading(true);
    setError("");
    const task = (detail || surface === "checkpoint") && id
      ? request<FollowupView>(`/coach/followups/${encodeURIComponent(id)}`, opts).then((review) => [review])
      : request<{ reviews: FollowupView[] }>("/coach/followups", opts).then((data) => data.reviews);
    task.then((items) => {
      if (!controller.signal.aborted) setReviews(items);
    }).catch(async (problem: unknown) => {
      if (controller.signal.aborted) return;
      if (surface === "checkpoint" && problem instanceof ApiError && problem.status === 404) {
        setReviews([]);
      } else if (!await onSessionError(problem)) {
        setError(problem instanceof Error ? problem.message : "Your coach reviews could not be loaded.");
      }
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [surface, id, route?.screen, route?.resultId, coachRevision, reload, detail, ckaAvailable, onSessionError]);

  // An open schedule can become due while the learner is away from this tab.
  useEffect(() => {
    if (route?.screen === "exercise" || route?.screen === "result") return;
    let day = localToday();
    let timer: number;
    function checkDay() {
      const now = new Date();
      const current = localToday();
      if (current !== day) {
        day = current;
        setReload((value) => value + 1);
      }
      window.clearTimeout(timer);
      const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
      timer = window.setTimeout(checkDay, midnight.getTime() - now.getTime() + 50);
    }
    checkDay();
    window.addEventListener("focus", checkDay);
    document.addEventListener("visibilitychange", checkDay);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("focus", checkDay);
      document.removeEventListener("visibilitychange", checkDay);
    };
  }, [route?.screen]);

  async function change(review: FollowupView, command: Command, date?: string) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const saved = await request<FollowupView>(`/coach/followups/${encodeURIComponent(review.id)}`, {
        method: "POST", csrf, body: { revision: review.revision, command, ...(date ? { scheduled_date: date } : {}) },
      });
      setReviews((items) => items.map((item) => item.id === saved.id ? saved : item));
      onScheduleChanged?.();
      setNotice(saved.status === "skipped" ? "Coach follow-up skipped." : `Coach follow-up scheduled for ${calendarDate(saved.scheduled_date!)}.`);
    } catch (problem) {
      if (!await onSessionError(problem)) {
        setError(problem instanceof Error ? problem.message : "Your review could not be saved.");
        if (problem instanceof ApiError && problem.status === 409) {
          setNotice("This review changed elsewhere. Check its saved date before editing again.");
          setReload((value) => value + 1);
        }
      }
    } finally { setBusy(false); }
  }

  const feedback = <>
    {notice && <p className="notice success" role="status">{notice}</p>}
    {(error || claimsError) && <div className="notice error" role="alert">{error || claimsError} <button className="text-button" onClick={() => setReload((value) => value + 1)}>Reload reviews</button></div>}
  </>;
  if (detail && route) {
    const review = reviews.find((item) => item.id === route.id);
    if (loading || !review) return <>{feedback}{loading && <p role="status">Opening your coach review…</p>}
      {!loading && <button className="text-button" onClick={onCoach ?? onPlan}>{onCoach ? "Return to coach" : "Back to study plan"}</button>}</>;
    const toDetail = () => onOpen({ id: review.id, screen: "detail" });
    const toExercise = () => onOpen({ id: review.id, screen: "exercise" });
    const toResult = (resultId: string) => {
      if (route.screen === "exercise") onScheduleChanged?.();
      onOpen({ id: review.id, screen: "result", resultId });
    };
    const canWork = review.available && (review.status === "scheduled" || review.status === "needs_repair");
    const workButton = canWork && <button className="button primary" data-testid="followup-enter" onClick={toExercise}>
      {review.status === "needs_repair" ? "Repair saved draft" : "Start delayed check"}</button>;
    const coachReturn = onCoach && <button className="text-button" data-testid="coach-return" onClick={onCoach}>
      {currentActivity && review.status === "completed" ? "Next coach activity" : "Return to coach"} →
    </button>;
    const outage = review.kind === "outage";
    if (outage && ((route.screen === "exercise" && (canWork || review.status === "completed"))
      || (route.screen === "result" && route.resultId))) return <>
      {feedback}
      <nav className="button-row back-link" aria-label="Outage recheck navigation">
        <button className="text-button" data-testid="followup-back" onClick={toDetail}>← Back to coach review</button>
        {coachReturn}
      </nav>
      {route.screen === "exercise" && review.recommendation && <p className="coach-activity" data-testid="followup-recommendation">{review.recommendation}</p>}
      <OutageRecheck key={review.id + "/" + route.screen + "/" + (route.resultId ?? "")} reviewId={review.id}
        runId={review.run_id} resultId={route.resultId} csrf={csrf}
        onOpen={(target) => target.resultId ? toResult(target.resultId) : toExercise()}
        onSessionError={onSessionError} onDraftChange={onDraftChange} />
    </>;
    if (!outage && review.exercise_id && route.screen === "exercise" && canWork) return <>
      {feedback}
      {(onCoach || review.recommendation) && <aside className="coach-activity" aria-label="Coached review">
        {review.recommendation && <p data-testid="followup-recommendation">{review.recommendation}</p>}
        {coachReturn}
      </aside>}
      <ExerciseEditor key={review.exercise_id} exerciseId={review.exercise_id} csrf={csrf} onResult={toResult}
        onMap={toDetail} backLabel="Back to coach review" backTestId="followup-back" onSessionError={onSessionError} onDraftChange={onDraftChange} />
    </>;
    if (!outage && review.exercise_id && route.screen === "result" && route.resultId) return <>
      {feedback}
      <button className="text-button back-link" data-testid="followup-back" onClick={toDetail}>← Back to coach review</button>
      {route.resultId === review.last_result_id && <aside className="coach-activity" aria-label="Delayed review next step">
        <ReviewOutcome review={review} />{review.status === "needs_repair" && workButton}</aside>}
      {coachReturn}
      <CheckedManifest csrf={csrf} exerciseId={review.exercise_id} resultId={route.resultId} onBack={toExercise} hideBack allowCaseActions={canWork} onSessionError={onSessionError} />
    </>;
    return <section data-testid="followup-detail" data-objective={review.objective_id}>
      {coachReturn || <button className="text-button back-link" onClick={onPlan}>← Study plan</button>}
      <div className="page-heading"><div><p className="eyebrow">CKA · {outage ? "Delayed checkpoint" : review.objective_id.toUpperCase()}</p><h1>{reviewTitle(review)}</h1></div>
        <span className="badge">{statuses[review.status]}</span></div>
      {feedback}
      <article className="coach-step delayed-review">
        {review.scheduled_date && <h2>Review for <time dateTime={review.scheduled_date}>{calendarDate(review.scheduled_date)}</time></h2>}
        <ReviewEvidence review={review} /><ReviewOutcome review={review} />
        {outage && review.source_run_id && review.source_miss_id && <div className="button-row">
          <a className="text-button" data-testid="followup-source-miss"
            href={`#checkpoint/${encodeURIComponent(review.source_run_id)}/result/${encodeURIComponent(review.source_miss_id)}`}>Open original missed check →</a>
          <a className="text-button" data-testid="followup-source-repair"
            href={`#checkpoint/${encodeURIComponent(review.source_run_id)}/result/${encodeURIComponent(review.id)}`}>Open original repair →</a>
        </div>}
        {workButton}
        {(!review.available && (review.status === "scheduled" || review.status === "needs_repair")) && <p className="muted">The review opens on the scheduled date.</p>}
        {review.first_result_id && <div className="button-row">
          <button className="text-button" data-testid={`followup-result-${review.first_result_id}`}
            onClick={() => toResult(review.first_result_id!)}>Open first checked result →</button>
          {review.last_result_id && review.last_result_id !== review.first_result_id &&
            <button className="text-button" data-testid={`followup-result-${review.last_result_id}`}
              onClick={() => toResult(review.last_result_id!)}>Open latest checked result →</button>}
        </div>}
      </article>
      {(review.status === "offered" || review.status === "scheduled" || review.status === "needs_repair") &&
        <ScheduleControls key={review.revision} review={review} busy={busy} onChange={change} />}
    </section>;
  }

  const showOffer = surface === "coach" || surface === "checkpoint";
  const scopedReviews = surface === "checkpoint" ? reviews.filter((r) => r.kind === "outage" && r.id === sourceResultId) : reviews;
  if (surface === "checkpoint") {
    const [review] = scopedReviews;
    if (!review || loading) return feedback;
    if (review.status !== "offered") return <aside className="coach-activity" aria-label="Outage recheck">
      {feedback}<p>{reviewTitle(review)} · {statuses[review.status]}{review.scheduled_date && <> for {calendarDate(review.scheduled_date)}</>}</p>
      <button className="text-button" data-testid={`followup-open-${review.id}`} onClick={() => onOpen({ id: review.id, screen: "detail" })}>Open review →</button>
    </aside>;
  }
  const visible = showOffer
    ? scopedReviews.filter((r) => r.status === "offered" && (scope === "dashboard" || (r.kind !== "outage" && r.objective_id === scope)))
    : reviews.filter((r) => r.scheduled_date && r.status !== "skipped" && r.status !== "offered")
      .sort((a, b) => a.scheduled_date!.localeCompare(b.scheduled_date!) || a.id.localeCompare(b.id));
  if (!visible.length && !(surface === "dashboard" && scheduledClaims.length)) return feedback;
  if (showOffer) return <>{feedback}{visible.map((r) =>
    <section className="follow-up-panel delayed-offer" data-testid="followup-offer" data-objective={r.objective_id} data-review-id={r.id} key={r.id} aria-labelledby={`offer-${r.id}`}>
      <div><h2 id={`offer-${r.id}`}>{reviewTitle(r)}</h2><ReviewEvidence review={r} />
        <p>Suggested for <time dateTime={r.suggested_date}>{calendarDate(r.suggested_date)}</time>.</p></div>
      <ScheduleControls key={r.revision} review={r} busy={busy} onChange={change} />
    </section>)}</>;
  const entries = visible.map(r => ({
    id: r.id, date: r.scheduled_date!,
    card: <article className="coach-entry" key={r.id} data-testid={`${surface}-followup-${r.id}`} data-objective={r.objective_id}>
      <div><h3>{reviewTitle(r)}</h3><p><time dateTime={r.scheduled_date!}>{calendarDate(r.scheduled_date!)}</time>
        {" · "}{r.status === "scheduled" && r.available ? "Ready to start" : statuses[r.status]}</p></div>
      <button className="button secondary" data-testid={`followup-open-${r.id}`}
        onClick={() => onOpen({ id: r.id, screen: "detail" })}>Open review →</button>
    </article>,
  }));
  if (surface === "dashboard") {
    for (const review of scheduledClaims) {
      if (!review.enrollment_id || !review.attempt_id || !review.question_id || !review.option_id) continue;
      entries.push({ id: review.id, date: review.scheduled_date,
        card: <article className="coach-entry" key={review.id} data-testid={`dashboard-followup-${review.id}`}>
          <div><h3>AI-103 · Delayed claim review</h3><p><time dateTime={review.scheduled_date}>{calendarDate(review.scheduled_date)}</time>
            {" · "}{review.status === "needs_repair" ? "Needs correction" : review.available ? "Ready to start" : "Scheduled"}</p></div>
          <a className="button secondary" href={delayedClaimHref(review.enrollment_id, review.attempt_id, review.question_id, review.option_id)}>Open delayed claim review</a>
        </article>,
      });
    }
    entries.sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
  }
  return <section className="delayed-list" aria-label="Coach follow-up reviews">
    <h2>Coach follow-up reviews</h2>{feedback}{entries.map(entry => entry.card)}
  </section>;
}
