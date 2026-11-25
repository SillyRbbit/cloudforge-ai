import { useState, type ReactNode } from "react";
import type { CoachDecision, CoachEvidence, CoachObjective, CoachScope, CoachSession } from "../lib/types";
import { reviewOutcomeLabel, reviewTitle, type FollowupRoute } from "./coach-followups";

type RedirectTarget = "diagnostic" | "lesson" | "original";
export type CoachRequest =
  | { command: "start"; scope: CoachScope }
  | { command: "redirect"; target: RedirectTarget }
  | { command: "switch_review" | "defer_review"; review_id: string }
  | { command: "refresh" | "hint" | "end" | "switch_activity" };

const objectives: Record<CoachObjective, { name: string; title: string; originalLabel: string }> = {
  "workloads-02": { name: "ConfigMaps and Secrets", title: "Supply application configuration using ConfigMaps and Secrets.", originalLabel: "Configuration exercise" },
  "networking-02": { name: "NetworkPolicy", title: "Define NetworkPolicies and understand how they are enforced.", originalLabel: "NetworkPolicy exercise" },
  "troubleshooting-05": { name: "Service troubleshooting", title: "Diagnose Service and network connectivity problems.", originalLabel: "Service troubleshooting case" },
};

const networkOutcomes: Record<NonNullable<CoachSession["network_outcome"]>["outcome"], string> = {
  first_unassisted: "First check passed without a coach hint.",
  assisted_repair: "Repaired with a coach hint.",
  unassisted_repair: "Repaired without a coach hint.",
  practice_pass: "Practice check passed.",
};

const nextSteps: Record<CoachSession["action"], { title: string; button: string; time: string }> = {
  diagnostic: { title: "Check your understanding", button: "Open diagnostic practice", time: "10-minute practice timer" },
  lesson: { title: "Trace a configuration reference", button: "Open the lesson", time: "15-minute lesson" },
  original: { title: "Configure a Deployment", button: "Open the configuration exercise", time: "About 10 minutes" },
  repair: { title: "Repair your saved manifest", button: "Reopen my draft", time: "About 5 minutes" },
  transfer: { title: "Try a different Secret reference", button: "Open the variation", time: "About 10 minutes" },
  followup: { title: "Your due review", button: "Open due review", time: "About 10 minutes" },
  checkpoint: { title: "Continue the outage checkpoint", button: "Reopen checkpoint", time: "About 5 minutes" },
  complete: { title: "Session outcome", button: "", time: "" },
};

export function nextStep(coach: CoachDecision) {
  if (coach.action === "checkpoint") {
    const finding = coach.evidence?.find((item) => item.kind === "checkpoint" && item.run_id === coach.target_id)?.finding;
    if (finding === "diagnosis") return { title: "Trace the Service’s endpoint targets", button: "Compare EndpointSlice and Pod snapshots", time: "About 5 minutes" };
    if (finding === "evidence") return { title: "Check the supporting observation", button: "Open the supporting snapshot", time: "About 5 minutes" };
    if (finding === "repair") return { title: "Repair the saved checkpoint manifest", button: "Reopen my checkpoint draft", time: "About 5 minutes" };
  }
  if (coach.objective_id === "networking-02") {
    if (coach.action === "original") return { title: "Restrict ingress to the API Pods", button: "Open the NetworkPolicy exercise", time: "About 10 minutes" };
    if (coach.action === "lesson") return { title: "Read a focused NetworkPolicy allowlist", button: "Open the lesson", time: "15-minute lesson" };
  }
  if (coach.objective_id === "troubleshooting-05") {
    if (coach.action === "original") return { title: "Investigate the inventory Service", button: "Open the Service case", time: "About 10 minutes" };
    if (coach.action === "repair") return { title: "Continue the Service repair", button: "Reopen my case draft", time: "About 5 minutes" };
    if (coach.action === "lesson") return { title: "Trace a Kubernetes Service to its Pods", button: "Open the lesson", time: "12-minute lesson" };
  }
  return nextSteps[coach.action];
}

function CoachHint({ coach, busy, onHint }: { coach: CoachSession; busy: boolean; onHint: () => void }) {
  if (coach.action !== "repair" || coach.status !== "active") return null;
  return coach.hint
    ? <div className="coach-hint" data-testid="coach-hint" role="status"><strong>Hint</strong><p>{coach.hint}</p></div>
    : <button className="text-button" data-testid="coach-hint-button" disabled={busy} onClick={onHint}>Show a targeted hint</button>;
}

export function CoachActivity({ coach, busy, onReturn, onHint, showHint }: {
  coach: CoachSession; busy: boolean; onReturn: () => void; onHint: () => void; showHint: boolean;
}) {
  return <aside className="coach-activity" aria-label="Coached activity">
    <div className="coach-activity-row"><span>15-minute coach · {coach.action === "followup" && coach.due_review?.kind === "outage" ? reviewTitle(coach.due_review) : objectives[coach.objective_id].name}</span>
      <button className="text-button" data-testid="coach-return" disabled={busy} onClick={onReturn}>Return to coach →</button></div>
    {showHint && <CoachHint coach={coach} busy={busy} onHint={onHint} />}
  </aside>;
}

const evidenceKinds: Record<CoachEvidence["kind"], string> = {
  delayed_review: "delayed review",
  manifest: "manifest check",
  quiz: "practice quiz",
  checkpoint: "outage checkpoint",
};
const evidenceOutcomes: Record<CoachEvidence["outcome"], string> = {
  first_unassisted: "first unassisted pass",
  after_repair: "passed after repair",
  hinted_repair: "passed after a hinted repair",
  unassisted_repair: "passed after repair without a hint",
  practice_pass: "repeat practice pass",
  failed: "requirements missed",
  passed: "passed",
  submitted: "submitted",
  expired: "time expired",
};

function evidenceLabel(item: CoachEvidence) {
  if (item.kind === "checkpoint" && item.review_id) return "original outage checkpoint";
  if (item.kind === "delayed_review" && item.run_id) return "outage recheck";
  return `${objectives[item.objective_id].name} ${evidenceKinds[item.kind]}`;
}

export function EvidenceResults({ items, prefix, busy, onOpen }: {
  items?: CoachEvidence[]; prefix: string; busy: boolean; onOpen: (item: CoachEvidence) => void;
}) {
  if (!items?.length) return null;
  return <ul className="coach-result-links" aria-label="Saved results behind this recommendation">
    {items.map((item) => <li key={item.result_id}>
      <button className="text-button" disabled={busy} data-testid={`${prefix}-evidence-result-${item.result_id}`}
        onClick={() => onOpen(item)}>
        Open {evidenceLabel(item)} · {item.kind === "delayed_review" && !item.run_id && item.outcome === "practice_pass" ? "practice pass" : evidenceOutcomes[item.outcome]} ({item.score}/{item.total})
      </button>
    </li>)}
  </ul>;
}

export function CoachPanel({ coach, busy, onAction, onCommand, onReview, onNetworkResult, onEvidence, planning }: {
  planning?: ReactNode;
  coach: CoachSession | null; busy: boolean; onAction: () => void;
  onCommand: (request: CoachRequest) => void;
  onNetworkResult: (id: string) => void;
  onEvidence: (item: CoachEvidence) => void;
  onReview: (route: FollowupRoute) => void;
}) {
  const [redirect, setRedirect] = useState<RedirectTarget | "">("");
  const ended = coach?.status === "ended";
  const step = coach && nextStep(coach);
  const objective = coach && objectives[coach.objective_id];
  const nextActivity = coach?.activity_candidate;
  const due = coach?.action === "followup" ? coach.due_review : null;
  const alternative = due ? coach?.switch_candidate : coach?.due_review;
  const repairing = due?.status === "needs_repair";
  return <div data-testid="coach-session">
    <div className="page-heading"><div><p className="eyebrow">CKA · {coach && coach.scope !== "dashboard" ? "Objective coach" : "Dashboard coach"}{coach && due?.kind !== "outage" && <> · <span data-testid="coach-objective" data-objective={coach.objective_id}>{coach.objective_id}</span></>}</p><h1>Coach my next 15 minutes</h1>
      <p className="lead">{due?.kind === "outage" ? "Investigate the reporting client’s connection using the supplied snapshots." : objective?.title ?? "Choose a CKA activity using your review dates and saved results."}</p></div></div>
    {coach && step && <section className="coach-step" aria-labelledby="coach-step-title" aria-live="polite">
      <div className="coach-activity-row"><h2 id="coach-step-title">{ended ? "Session ended" : due ? reviewTitle(due) : step.title}</h2>
        {!ended && step.time && <span>{due?.kind === "outage" ? "About 15 minutes" : step.time}</span>}</div>
      <p className="coach-reason" data-testid="coach-reason">{coach.reason}</p>
      <EvidenceResults items={coach.evidence} prefix="coach" busy={busy} onOpen={onEvidence} />
      {!ended && due?.recommendation && <p data-testid="coach-review-recommendation">{due.recommendation}</p>}
      {!ended && coach.action !== "complete" && <div className="button-row">
        <button className="button primary" data-testid="coach-action" data-action={coach.action} disabled={busy} onClick={onAction}>{repairing ? "Reopen review draft" : step.button} →</button>
        {due && <button className="button secondary" data-testid="coach-reschedule" disabled={busy}
          onClick={() => onReview({ id: due.id, screen: "detail" })}>Change review date</button>}
      </div>}
      {planning}
      {!ended && due && <button className="text-button" data-testid="coach-defer-review" disabled={busy}
        onClick={() => onCommand({ command: "defer_review", review_id: due.id })}>Leave this review for another session</button>}
      {!ended && <CoachHint coach={coach} busy={busy} onHint={() => onCommand({ command: "hint" })} />}
      {(coach.repair_outcome || coach.transfer_outcome || coach.hints_shown > 0) && <dl className="coach-evidence">
        {coach.repair_outcome && <div><dt>Original manifest</dt><dd data-testid="coach-repair-outcome">{coach.repair_outcome === "assisted" ? "Repaired with a coach hint" : "Repaired without a coach hint"}</dd></div>}
        {coach.transfer_outcome && <div><dt>Variation</dt><dd data-testid="coach-transfer-outcome">{coach.transfer_outcome === "first_unassisted" ? "First check passed without a hint" : coach.transfer_outcome === "after_retry" ? "Passed on a later check" : "Passed with assistance"}</dd></div>}
        {coach.hints_shown > 0 && <div><dt>Hints shown</dt><dd>{coach.hints_shown}</dd></div>}
      </dl>}
    </section>}
    {!ended && alternative && <aside className="coach-activity" aria-label="Optional due review">
      <h3>{reviewTitle(alternative)} is also due</h3>
      <p data-testid="coach-review-reason">{alternative.reason}</p>
      <EvidenceResults items={alternative.evidence} prefix="coach-due" busy={busy} onOpen={onEvidence} />
      <div className="button-row">
        <button className="button secondary" data-testid="coach-switch-review" disabled={busy}
          onClick={() => onCommand({ command: "switch_review", review_id: alternative.id })}>Switch to this review</button>
        {!due && <button className="text-button" data-testid="coach-defer-review" disabled={busy}
          onClick={() => onCommand({ command: "defer_review", review_id: alternative.id })}>Keep my activity for this session</button>}
      </div>
    </aside>}
    {!ended && !due && !alternative && nextActivity && <aside className="coach-activity" aria-label="Optional activity">
      <h3>Switch to {nextActivity.action === "checkpoint" ? "the outage checkpoint" : objectives[nextActivity.objective_id].name}?</h3>
      <p data-testid="coach-activity-reason">{nextActivity.reason}</p>
      <EvidenceResults items={nextActivity.evidence} prefix="coach-candidate" busy={busy} onOpen={onEvidence} />
      <button className="button secondary" data-testid="coach-switch-activity" disabled={busy}
        onClick={() => onCommand({ command: "switch_activity" })}>Switch to this activity</button>
    </aside>}
    {coach?.network_outcome && <div className="coach-activity" aria-label="Original NetworkPolicy manifest result">
      <h3>Original NetworkPolicy · manifest checked</h3>
      <p data-testid="coach-network-outcome">{networkOutcomes[coach.network_outcome.outcome]}</p>
      <button className="text-button" data-testid="coach-network-result" disabled={busy}
        onClick={() => onNetworkResult(coach.network_outcome!.result_id)}>Open checked result →</button>
    </div>}
    {coach?.last_review && <div className="coach-activity" aria-label="Last delayed review">
      <h3>{reviewTitle(coach.last_review)}</h3>
      <p className="delayed-outcome" data-testid="coach-last-review-outcome">{reviewOutcomeLabel(coach.last_review.kind, coach.last_review.outcome)}</p>
      <button className="text-button" disabled={busy} onClick={() => onReview({
        id: coach.last_review!.id, screen: "result", resultId: coach.last_review!.result_id,
      })}>Open checked result →</button>
    </div>}
    {(!coach || ended) ? <button className="button primary" data-testid="coach-start" disabled={busy} onClick={() => onCommand({ command: "start", scope: coach?.scope ?? "dashboard" })}>{coach ? "Start another session" : "Start session"}</button> :
      <div className="coach-controls">
        <form onSubmit={(event) => { event.preventDefault(); if (redirect) onCommand({ command: "redirect", target: redirect }); }}>
          <label htmlFor="coach-redirect">Choose a different activity</label>
          <div className="button-row"><select id="coach-redirect" data-testid="coach-redirect" value={redirect} disabled={busy} onChange={(event) => setRedirect(event.target.value as RedirectTarget | "")}>
            <option value="">Select an activity</option><option value="diagnostic">Practice questions</option>
            <option value="lesson">Review the lesson</option><option value="original">{objectives[coach.objective_id].originalLabel}</option>
          </select><button className="button secondary" data-testid="coach-redirect-submit" disabled={busy || !redirect}>Switch activity</button></div>
        </form>
        <button className="text-button" data-testid="coach-end" disabled={busy} onClick={() => onCommand({ command: "end" })}>End session</button>
      </div>}
  </div>;
}
