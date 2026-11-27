import { type ReactNode, useState } from "react";
import { request } from "../lib/api";
import type { DelayedClaimView } from "../lib/types";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import { ClaimExercise } from "./claim-exercise";
import { calendarDate } from "./learning";
import { ScheduleControls } from "./review-schedule-controls";

type Props = {
  path: string; href: string; immediateHref: string; offer?: boolean; checkNumber?: number;
  coaching?: { finishHref: string; assessment: ReactNode };
  csrf: string; onSessionError: (error: unknown) => Promise<boolean>;
};

const statuses = { offered: "Offered", scheduled: "Scheduled", needs_repair: "Needs correction", skipped: "Skipped", completed: "Completed" };

export function delayedClaimHref(enrollment: string, attempt: string, question: string, option: string) {
  return "#enrollments/" + encodeURIComponent(enrollment) + "/attempts/" + encodeURIComponent(attempt)
    + "/coach/claims/" + encodeURIComponent(question) + "/" + encodeURIComponent(option) + "/fresh-practice/delayed-review";
}

export function DelayedClaimReview(props: Props) {
  const saved = useSavedRecord<DelayedClaimView>(props.path, props.onSessionError);
  if (!saved.data) return saved.error ? <p className="notice error" role="alert">{saved.error} <button className="text-button" onClick={saved.retry}>Reload delayed review</button></p>
    : <p role="status">Opening delayed claim review…</p>;
  return <ReviewBody {...props} initial={saved.data} refresh={saved.retry} />;
}

function RecheckCoach({ review, href, checkNumber, coaching }: {
  review: DelayedClaimView; href: string; checkNumber?: number; coaching: NonNullable<Props["coaching"]>;
}) {
  const { item, checks } = review.practice;
  const check = checks.find(saved => saved.number === checkNumber);
  if (!check || !item) return <p role="alert">This delayed check is unavailable. <a href={href}>Open delayed claim review</a></p>;

  const resultHref = href + "/checks/" + check.number;
  const claim = "“" + item.claim.replace(/[.!?]$/, "") + "”";
  let actionHref = coaching.finishHref;
  let actionLabel = "Finish recheck";
  let reason: string;
  switch (check.outcome) {
    case "incorrect": {
      const correction = checks.find(later => later.number > check.number && later.outcome === "correction");
      if (correction) {
        reason = `You missed ${claim} on check ${check.number} and corrected it on check ${correction.number}, so you can review that correction.`;
        actionHref = href + "/checks/" + correction.number;
        actionLabel = "Open the saved correction";
      } else {
        reason = check.answer
          ? `You marked ${claim} as supported, so compare the claim with what the passage actually establishes.`
          : `You marked ${claim} as unsupported, so look for the passage detail that supports it.`;
        actionHref = resultHref;
        actionLabel = "Reopen passage and feedback";
      }
      break;
    }
    case "first_unassisted":
      reason = `You correctly judged ${claim} on your first unassisted check of this unseen passage, so you can finish this recheck.`;
      break;
    case "correction":
      reason = `You corrected your answer about ${claim} on check ${check.number} after an earlier miss, so you can finish this recheck.`;
      break;
    case "repeat":
      reason = `You correctly judged ${claim} on a passage you had already seen, so you can finish this repeat practice.`;
      break;
  }
  return <section aria-label="Recheck coaching">
    <p>{reason}</p>
    <a className="button primary" href={actionHref}>{actionLabel}</a>
    <dl className="foundry-fields">
      <div><dt>Saved passage</dt><dd>{item.passage}</dd></div>
      <div><dt>Claim you checked</dt><dd>{item.claim}</dd></div>
      <div><dt>Your answer on check {check.number}</dt><dd>{check.answer ? "Yes, supported" : "No, unsupported"}</dd></div>
      <div><dt>Feedback for this check</dt><dd>{check.explanation}</dd></div>
    </dl>
    {actionHref !== resultHref && <p><a href={resultHref}>Open this saved recheck result</a></p>}
    <details><summary>Full assessment options</summary>{coaching.assessment}</details>
  </section>;
}

function ReviewBody({ path, href, immediateHref, offer, checkNumber, coaching, csrf, onSessionError, initial, refresh }: Props & {
  initial: DelayedClaimView; refresh: () => void;
}) {
  const [review, setReview] = useState(initial);
  const action = useSavedMutation(onSessionError);
  const busy = action.pending || action.conflict;
  const proposed = review.status === "offered";

  async function schedule(source: DelayedClaimView, command: "accept" | "reschedule" | "skip", date?: string) {
    await action.run(async signal => {
      const next = await request<DelayedClaimView>(path + "/schedule", { method: "POST", csrf, signal,
        body: { revision: source.revision, command, ...(date ? { scheduled_date: date } : {}) } });
      if (!signal.aborted) setReview(next);
    });
  }
  function start() {
    void action.run(async signal => {
      const next = await request<DelayedClaimView>(path + "/start", { method: "POST", csrf, signal, body: {} });
      if (signal.aborted) return;
      if (!next.practice.item) throw new Error("The assignment could not be confirmed. Reload the review.");
      setReview(next);
    });
  }
  const editable = proposed || review.status === "scheduled" || review.status === "needs_repair";
  if (coaching) return <RecheckCoach review={review} href={href} checkNumber={checkNumber} coaching={coaching} />;
  return <section className="follow-up-panel" aria-label={offer ? "Three-day claim review" : "Delayed claim review"}>
    {offer && <h2>Three-day claim review</h2>}
    <p>{review.reason}</p>
    <p role="status">{statuses[review.status]}
      {proposed && <> · Suggested for <time dateTime={review.suggested_date}>{calendarDate(review.suggested_date)}</time></>}
      {review.scheduled_date && <> · <time dateTime={review.scheduled_date}>{calendarDate(review.scheduled_date)}</time></>}</p>
    {editable && (proposed || !offer) && <ScheduleControls key={review.revision} review={review} busy={busy} onChange={schedule} />}
    {action.error && <p className="notice error" role="alert">{action.error} <button className="text-button" onClick={refresh}>Reload delayed review</button></p>}
    {offer && !proposed && review.status !== "skipped" && <a className="button secondary" href={href}>Open delayed claim review</a>}
    {!offer && <>
      <nav className="button-row" aria-label="Immediate practice evidence">
        <a href={immediateHref + "/checks/1"}>Open immediate miss</a>
        <a href={immediateHref + "/checks/" + review.source_check_number}>Open immediate correction</a>
      </nav>
      {checkNumber !== undefined && !review.practice.item ? <p role="alert">This delayed check is unavailable. <a href={href}>Open delayed claim review</a></p>
        : review.practice.item ? <ClaimExercise view={review.practice} href={href} checkNumber={checkNumber} delayed
          refresh={refresh} onSessionError={onSessionError} available={review.available}
          onCheck={async (answer, expected, signal) => (await request<DelayedClaimView>(path + "/checks", {
            method: "POST", csrf, signal, body: { answer, expected_checks: expected }
          })).practice} />
        : review.status === "scheduled" && (review.available
          ? <button className="button primary" disabled={busy} onClick={start}>Start delayed review</button>
          : <p>The passage and claim will be available on the scheduled date.</p>)}
    </>}
  </section>;
}
