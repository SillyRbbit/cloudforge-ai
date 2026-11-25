import { useEffect, useRef, useState } from "react";
import type { CoachBlock, CoachBlockProposal, CoachEvidence, CoachSession } from "../lib/types";
import { request } from "../lib/api";
import { useSavedRecord } from "../lib/use-saved-record";
import { EvidenceResults, nextStep } from "./coach";
import { calendarDate } from "./learning";

type SessionError = (error: unknown) => Promise<boolean>;
type PreviewProps = {
  coach: CoachSession; csrf: string; busy: boolean;
  onEvidence: (item: CoachEvidence) => void; onPlan: () => void; onBlock: (block: CoachBlock) => void; onSessionError: SessionError;
};

export function BlockPlanner(props: PreviewProps) {
  const [show, setShow] = useState(false);
  if (!show) return <button className="text-button" data-testid="coach-plan-later" disabled={props.busy}
    onClick={() => setShow(true)}>Plan for later</button>;
  return <BlockPreview {...props} onSkip={() => setShow(false)} />;
}

function BlockPreview({ coach, csrf, busy, onPlan, onBlock, onEvidence, onSessionError, onSkip }: PreviewProps & { onSkip: () => void }) {
  const { data, error, retry } = useSavedRecord<CoachBlockProposal>(
    `/coach/blocks/proposal?session_id=${encodeURIComponent(coach.id)}`, onSessionError);
  const [choice, setChoice] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const date = data?.available_dates.includes(choice) ? choice : data?.suggested_date;
  const booking = useRef<AbortController | null>(null);
  useEffect(() => () => booking.current?.abort(), []);
  async function accept() {
    if (!data || !date || booking.current) return;
    const controller = new AbortController();
    booking.current = controller;
    setSaving(true); setSaveError("");
    try {
      const block = await request<CoachBlock>("/coach/blocks", { method: "POST", csrf, signal: controller.signal,
        body: { session_id: coach.id, decision_key: data.decision_key, scheduled_date: date } });
      if (!controller.signal.aborted) onBlock(block);
    } catch (reason) {
      if (!controller.signal.aborted && !await onSessionError(reason)) {
        setSaveError(reason instanceof Error ? reason.message : "Could not confirm this booking.");
        retry();
      }
    } finally { booking.current = null; if (!controller.signal.aborted) setSaving(false); }
  }
  return <section className="block-preview" data-testid="coach-block-suggestion" aria-label="Plan for later">
    <h3>Plan my next 15 minutes</h3>
    {error && <p role="alert">{error} <button className="text-button" onClick={retry}>Retry</button></p>}
    {!data && !error && <p role="status">Checking your study plan…</p>}
    {saveError && <p role="alert">{saveError}</p>}
    {data && data.session_revision !== coach.revision && <div>
      <h4>{nextStep(data.activity).title}</h4><p>{data.activity.reason}</p>
      <EvidenceResults items={data.activity.evidence} prefix="coach-plan" busy={busy || saving} onOpen={onEvidence} />
    </div>}
    {data?.block ? <><p>This activity is saved for {calendarDate(data.block.scheduled_date)}.</p>
      <button className="button secondary" disabled={busy} onClick={() => onBlock(data.block!)}>View saved block</button></>
      : data && <>
        <p data-testid="coach-block-date-reason" aria-live="polite">{date ? data.date_reasons[date] ?? data.date_reason : data.date_reason}</p>
        {date && <label>Study date
          <select data-testid="coach-block-date" value={date} disabled={busy || saving} onChange={(event) => setChoice(event.target.value)}>
            {data.available_dates.map(day => <option value={day} key={day}>{calendarDate(day)}{day === data.suggested_date ? " · earliest available" : ""}</option>)}
          </select></label>}
        <div className="button-row">
          {date && <button className="button primary" data-testid="coach-block-accept" disabled={busy || saving} onClick={() => void accept()}>
            {saving ? "Saving…" : "Accept study block"}</button>}
          {data.plan_required && !date && <button className="button secondary" onClick={onPlan}>Create a study plan</button>}
          <button className="text-button" data-testid="coach-block-skip" disabled={busy || saving} onClick={onSkip}>Skip</button>
        </div>
      </>}
  </section>;
}

export function PlannedBlocks({ surface, busy, onOpen, onSessionError }: {
  surface: "dashboard" | "plan"; busy: boolean; onOpen: (block: CoachBlock) => void; onSessionError: SessionError;
}) {
  const { data, error, retry } = useSavedRecord<{blocks: CoachBlock[]}>("/coach/blocks", onSessionError);
  if (error) return <p role="alert">Study blocks could not be loaded. <button className="text-button" onClick={retry}>Retry</button></p>;
  const blocks = data?.blocks.filter(block => surface === "plan" || block.status === "scheduled");
  if (!blocks?.length) return null;
  return <section className="delayed-list" aria-label="Planned coach activities"><h2>Planned coach activities</h2>
    {blocks.map(block => <article className="coach-entry" key={block.id} data-testid={`${surface}-coach-block-${block.id}`}>
      <div><h3>{nextStep(block.activity).title}</h3><p>{calendarDate(block.scheduled_date)} · 15 minutes · {block.activity.objective_id}{block.status === "finished" && " · Finished"}</p></div>
      <button className="button secondary" data-testid={`coach-block-open-${block.id}`} disabled={busy} onClick={() => onOpen(block)}>Open study block →</button>
    </article>)}</section>;
}

export function PlannedBlockDetail({ block, busy, onAction, onEvidence, onSwitch, onFinish, onDue, onPlan }: {
  block: CoachBlock; busy: boolean; onAction: () => void; onEvidence: (item: CoachEvidence) => void;
  onSwitch: () => void; onFinish: () => void; onDue: (id: string) => void; onPlan: () => void;
}) {
  const decision = block.activity;
  const candidate = block.candidate;
  const step = nextStep(decision);
  const alternative = block.status === "scheduled" && candidate && <aside className="coach-activity" aria-label="Updated recommendation">
      <h2>{candidate.action === "followup" ? "A review is due" : "Your coach has a new recommendation"}</h2>
      <p data-testid="coach-block-candidate-reason">{candidate.reason}</p>
      <EvidenceResults items={candidate.evidence} prefix="coach-block-candidate" busy={busy} onOpen={onEvidence} />
      {candidate.action === "followup" && candidate.target_id
        ? <button className="button secondary" onClick={() => onDue(candidate.target_id!)} disabled={busy}>Open due review</button>
        : <button className="button secondary" data-testid="coach-block-switch" disabled={busy || !block.candidate_key} onClick={onSwitch}>Switch this block to the new activity</button>}
    </aside>;
  return <section data-testid="coach-block-detail">
    <div className="page-heading"><div><p className="eyebrow">Study plan · {decision.objective_id}</p><h1>{step.title}</h1>
      <p className="lead">{calendarDate(block.scheduled_date)} · 15 minutes{block.status === "finished" && " · Finished"}</p></div></div>
    {candidate?.action === "followup" && alternative}
    <section className="coach-step" aria-label="Saved activity">
      <p className="coach-reason" data-testid="coach-block-reason">{decision.reason}</p>
      <EvidenceResults items={decision.evidence} prefix="coach-block" busy={busy} onOpen={onEvidence} />
      <p className="small-note">{block.date_reason}</p>
      <div className="button-row"><button className="button primary" data-testid="coach-block-action" disabled={busy} onClick={onAction}>{step.button} →</button>
        {block.status === "scheduled" && <button className="text-button" disabled={busy} onClick={onFinish}>Mark block finished</button>}</div>
    </section>
    {candidate?.action !== "followup" && alternative}
    <button className="text-button" disabled={busy} onClick={onPlan}>Open study plan →</button>
  </section>;
}
