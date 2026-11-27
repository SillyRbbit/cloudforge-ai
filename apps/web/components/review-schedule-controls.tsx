import { useState, type FormEvent } from "react";
import type { FollowupView } from "../lib/types";
import { localToday } from "./learning";

type ReviewSchedule = Pick<FollowupView, "status" | "scheduled_date" | "suggested_date">;
type Command = "accept" | "reschedule" | "skip";

export function ScheduleControls<T extends ReviewSchedule>({ review, busy, onChange }: {
  review: T; busy: boolean; onChange: (review: T, command: Command, date?: string) => void;
}) {
  const offer = review.status === "offered";
  const [date, setDate] = useState(review.scheduled_date ?? review.suggested_date);
  const today = localToday();
  function submit(event: FormEvent) {
    event.preventDefault();
    void onChange(review, offer ? "accept" : "reschedule", date);
  }
  return <form className="follow-up-form delayed-date" onSubmit={submit}>
    <label>Review date<input type="date" data-testid="followup-date" value={date} min={today} required
      disabled={busy} onChange={(event) => setDate(event.target.value)} /></label>
    <div className="button-row">
      <button type="submit" className={offer ? "button primary" : "button secondary"}
        data-testid={offer ? "followup-accept" : "followup-reschedule"}
        disabled={busy || !date || (!offer && date === review.scheduled_date)}>{offer ? "Schedule review" : "Save new date"}</button>
      {review.status !== "needs_repair" && <button type="button" className="text-button" data-testid="followup-skip" disabled={busy}
        onClick={() => void onChange(review, "skip")}>Skip review</button>}
    </div>
  </form>;
}
