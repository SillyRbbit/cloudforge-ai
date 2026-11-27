import { useState } from "react";
import { request } from "../lib/api";
import type { DelayedClaimView } from "../lib/types";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import { ClaimExercise } from "./claim-exercise";
import { calendarDate } from "./learning";
import { ScheduleControls } from "./review-schedule-controls";

type Props = {
  path: string; href: string; immediateHref: string; offer?: boolean; checkNumber?: number;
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

function ReviewBody({ path, href, immediateHref, offer, checkNumber, csrf, onSessionError, initial, refresh }: Props & {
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
