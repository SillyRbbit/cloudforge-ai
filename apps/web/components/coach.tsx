import { useState } from "react";
import type { CoachSession } from "../lib/types";

export type RedirectTarget = "diagnostic" | "lesson" | "original";
export type CoachCommand = "start" | "refresh" | "hint" | "redirect" | "end";

const nextSteps: Record<CoachSession["action"], { title: string; button: string; time: string }> = {
  diagnostic: { title: "Check your understanding", button: "Open diagnostic practice", time: "10-minute practice timer" },
  lesson: { title: "Trace a configuration reference", button: "Open the lesson", time: "15-minute lesson" },
  original: { title: "Configure a Deployment", button: "Open the configuration exercise", time: "About 10 minutes" },
  repair: { title: "Repair your saved manifest", button: "Reopen my draft", time: "About 5 minutes" },
  transfer: { title: "Try a different Secret reference", button: "Open the variation", time: "About 10 minutes" },
  complete: { title: "Session outcome", button: "", time: "" },
};

function CoachHint({ coach, busy, onHint }: { coach: CoachSession; busy: boolean; onHint: () => void }) {
  if (coach.action !== "repair" || coach.status !== "active") return null;
  return coach.hint
    ? <div className="coach-hint" data-testid="coach-hint" role="status"><strong>Hint</strong><p>{coach.hint}</p></div>
    : <button className="text-button" data-testid="coach-hint-button" disabled={busy} onClick={onHint}>Show a targeted hint</button>;
}

export function CoachActivity({ coach, busy, onReturn, onHint, checked }: {
  coach: CoachSession; busy: boolean; onReturn: () => void; onHint: () => void; checked: boolean;
}) {
  return <aside className="coach-activity" aria-label="Coached activity">
    <div className="coach-activity-row"><span>15-minute coach · ConfigMaps and Secrets</span>
      <button className="text-button" data-testid="coach-return" disabled={busy} onClick={onReturn}>Return to coach →</button></div>
    {!checked && <CoachHint coach={coach} busy={busy} onHint={onHint} />}
  </aside>;
}

export function CoachPanel({ coach, busy, onAction, onCommand }: {
  coach: CoachSession | null; busy: boolean; onAction: () => void;
  onCommand: (command: CoachCommand, target?: RedirectTarget) => void;
}) {
  const [redirect, setRedirect] = useState<RedirectTarget | "">("");
  const ended = coach?.status === "ended";
  return <div data-testid="coach-session">
    <div className="page-heading"><div><p className="eyebrow">CKA · WORKLOADS-02</p><h1>Coach my next 15 minutes</h1>
      <p className="lead">Supply application configuration using ConfigMaps and Secrets.</p></div></div>
    {coach && <section className="coach-step" aria-labelledby="coach-step-title" aria-live="polite">
      <div className="coach-activity-row"><h2 id="coach-step-title">{ended ? "Session ended" : nextSteps[coach.action].title}</h2>
        {!ended && nextSteps[coach.action].time && <span>{nextSteps[coach.action].time}</span>}</div>
      <p className="coach-reason" data-testid="coach-reason">{coach.reason}</p>
      {!ended && coach.action !== "complete" && <div className="button-row">
        <button className="button primary" data-testid="coach-action" data-action={coach.action} disabled={busy} onClick={onAction}>{nextSteps[coach.action].button} →</button>
      </div>}
      {!ended && <CoachHint coach={coach} busy={busy} onHint={() => onCommand("hint")} />}
      {(coach.repair_outcome || coach.transfer_outcome || coach.hints_shown > 0) && <dl className="coach-evidence">
        {coach.repair_outcome && <div><dt>Original manifest</dt><dd data-testid="coach-repair-outcome">{coach.repair_outcome === "assisted" ? "Repaired with a coach hint" : "Repaired without a coach hint"}</dd></div>}
        {coach.transfer_outcome && <div><dt>Variation</dt><dd data-testid="coach-transfer-outcome">{coach.transfer_outcome === "first_unassisted" ? "First check passed without a hint" : coach.transfer_outcome === "after_retry" ? "Passed on a later check" : "Passed with assistance"}</dd></div>}
        {coach.hints_shown > 0 && <div><dt>Hints shown</dt><dd>{coach.hints_shown}</dd></div>}
      </dl>}
    </section>}
    {(!coach || ended) ? <button className="button primary" data-testid="coach-start" disabled={busy} onClick={() => onCommand("start")}>{coach ? "Start another session" : "Start session"}</button> :
      <div className="coach-controls">
        <form onSubmit={(event) => { event.preventDefault(); if (redirect) onCommand("redirect", redirect); }}>
          <label htmlFor="coach-redirect">Choose a different activity</label>
          <div className="button-row"><select id="coach-redirect" data-testid="coach-redirect" value={redirect} disabled={busy} onChange={(event) => setRedirect(event.target.value as RedirectTarget | "")}>
            <option value="">Select an activity</option><option value="diagnostic">Practice questions</option>
            <option value="lesson">Review the lesson</option><option value="original">Configuration exercise</option>
          </select><button className="button secondary" data-testid="coach-redirect-submit" disabled={busy || !redirect}>Switch activity</button></div>
        </form>
        <button className="text-button" data-testid="coach-end" disabled={busy} onClick={() => onCommand("end")}>End session</button>
      </div>}
  </div>;
}
