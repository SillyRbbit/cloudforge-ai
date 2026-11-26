"use client";

import { useCourseDraftSave } from "../lib/course-switch";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, request } from "../lib/api";
import type { CoachEvidence, OutageHistory, OutageResult, OutageWorkspace } from "../lib/types";
import { useSavedRecord } from "../lib/use-saved-record";

const checkpointPath = "/checkpoints/outage";
const manifestLimit = 16_384;
const resourceLabels = { service: "Service", policy: "NetworkPolicy" };
export const checkpointOutcomes = {
  miss: "Repair still needed",
  first_unassisted: "First unassisted solution",
  hinted_repair: "Passed after repair with a hint",
  unassisted_repair: "Passed after repair without a hint",
  practice_pass: "Repeat practice pass",
};
const feedbackLabels = { diagnosis: "Diagnosis", evidence: "Supporting observation", repair: "Manifest repair" };

export type CheckpointRoute = { runId: string; resultId: string | null };
type BaseProps = {
  csrf: string;
  onOpen: (route: CheckpointRoute) => void;
  onSessionError: (error: unknown) => Promise<boolean>;
};
type PanelProps = BaseProps & {
  route: CheckpointRoute;
  onBack?: () => void;
  resultFollowup?: ReactNode;
  onDraftChange: (dirty: boolean) => void;
  handoff?: CoachEvidence;
  onCoach?: () => void;
  coachBusy: boolean;
};
type Draft = OutageWorkspace["draft"];
type Snapshot = OutageWorkspace["snapshots"][number];

function runPath(id: string) {
  return checkpointPath + "/" + encodeURIComponent(id);
}

function messageOf(error: unknown) {
  return error instanceof Error ? error.message : "The checkpoint could not be opened. Try again.";
}

function ReadStatus({ error, retry }: { error: string; retry: () => void }) {
  return error ? <p className="notice error" role="alert">{error} <button className="text-button" onClick={retry}>Try again</button></p>
    : <p role="status">Opening checkpoint…</p>;
}

// The server assigns on an explicit click; viewing the dashboard or a saved result is read-only.
function StartButton({ csrf, onOpen, onSessionError, after }: BaseProps & { after?: string }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  async function start() {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setError("");
    try {
      const run = await request<OutageWorkspace>(checkpointPath + "/start", {
        method: "POST", csrf, signal: controller.signal, body: after ? { after_run_id: after } : {},
      });
      if (!controller.signal.aborted) {
        const resultId = run.status === "completed" ? run.results[0]?.id ?? null : null;
        onOpen({ runId: run.id, resultId });
      }
    } catch (reason) {
      if (!controller.signal.aborted && !await onSessionError(reason)) setError(messageOf(reason));
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }
  return <><button className="button secondary" disabled={pending} data-testid={after ? "checkpoint-next" : "dashboard-checkpoint"}
    onClick={() => void start()}>{pending ? "Opening…" : after ? "Start next checkpoint" : "Start checkpoint"}</button>
    {error && <p className="notice error" role="alert">{error}</p>}</>;
}

export function CheckpointEntry(props: BaseProps) {
  const history = useSavedRecord<OutageHistory>(checkpointPath, props.onSessionError);
  if (history.missing) return null;
  const runs = history.data?.runs ?? [];
  const latest = runs[0];
  return <section className="coach-entry" aria-labelledby="checkpoint-entry-heading">
    <div><h2 id="checkpoint-entry-heading">Diagnose the outage</h2><p>Investigate a reporting client’s failed request and check your repair. Allow 15 minutes.</p></div>
    {!history.data ? <ReadStatus error={history.error} retry={history.retry} />
      : latest ? <button className="button secondary" data-testid="dashboard-checkpoint"
        onClick={() => props.onOpen({ runId: latest.id, resultId: latest.status === "completed" ? latest.latest_result_id ?? null : null })}>
        {latest.status === "completed" ? "Open checkpoint result" : "Resume checkpoint"}</button> : <StartButton {...props} />}
    {runs.length > 1 && <details className="checkpoint-history"><summary>Earlier checkpoints ({runs.length - 1})</summary>
      <ul>{runs.slice(1).map((run, i) => <li key={run.id}><button className="text-button"
        onClick={() => props.onOpen({ runId: run.id, resultId: run.latest_result_id ?? null })}>
        Open checkpoint {runs.length - i - 1}{run.status === "completed" ? " result" : ""}</button></li>)}</ul></details>}
  </section>;
}

function SnapshotList({ snapshots, inspected, onInspect, busy, closed, handoff }: {
  snapshots: Snapshot[]; inspected: string[]; busy: boolean; closed: boolean; handoff?: CoachEvidence;
  onInspect: (id: string) => Promise<boolean>;
}) {
  const suggested = handoff?.finding === "diagnosis" ? ["endpointslice", "pods"]
    : handoff?.finding === "evidence" && handoff.snapshot_id ? [handoff.snapshot_id] : [];
  const [open, setOpen] = useState<string[]>(suggested);
  const heading = useRef<HTMLHeadingElement>(null);
  const guided = suggested.length > 0;
  useEffect(() => { if (guided) heading.current?.focus(); }, [guided]);
  const ordered = [
    ...suggested.flatMap((id) => snapshots.filter((item) => item.id === id)),
    ...snapshots.filter((item) => !suggested.includes(item.id)),
  ];
  async function toggle(id: string) {
    if (open.includes(id)) setOpen((ids) => ids.filter((item) => item !== id));
    else if (inspected.includes(id) || await onInspect(id)) setOpen((ids) => guided ? [...ids, id] : [id]);
  }
  return <section className="case-evidence" aria-labelledby="checkpoint-snapshots">
    <h3 id="checkpoint-snapshots" tabIndex={-1} ref={heading}>{handoff?.finding === "diagnosis" ? "Compare endpoint targets with the API Pods"
      : guided ? "Inspect the supporting snapshot" : "Incident snapshots"}</h3>
    <p>{guided ? "Record the snapshots you inspect to use them as evidence in your next check." : closed
      ? "Review the incident evidence and the snapshots you inspected." : "Choose a snapshot to inspect. Opening evidence preserves first unassisted credit."}</p>
    <ul>{ordered.map((item) => <li key={item.id}>
      <button className="case-resource" disabled={busy} aria-expanded={open.includes(item.id)} aria-controls={`checkpoint-snapshot-${item.id}`}
        data-testid={`checkpoint-inspect-${item.id}`} onClick={() => void toggle(item.id)}>
        <span>{item.label}</span><span className="case-resource-status">{inspected.includes(item.id) ? "Inspected" : closed ? "View snapshot" : open.includes(item.id) ? "Preview" : "Inspect"}</span>
      </button>
      <div id={`checkpoint-snapshot-${item.id}`} hidden={!open.includes(item.id)}>
        {open.includes(item.id) && <><pre tabIndex={0} data-testid={`checkpoint-snapshot-${item.id}`} aria-label={item.label}>{item.content}</pre>
          {!closed && !inspected.includes(item.id) && <button className="text-button" disabled={busy}
            data-testid={`checkpoint-record-inspection-${item.id}`} onClick={() => void onInspect(item.id)}>Record inspection of {item.label}</button>}</>}
      </div>
    </li>)}</ul>
  </section>;
}

function sameAnswers(a: Draft, b: Draft) {
  return a.resource === b.resource && a.manifest === b.manifest && a.diagnosis === b.diagnosis && a.observation === b.observation;
}

function RepairFeedback({ runId, resultId, onOpen, onSessionError }: Pick<PanelProps, "onOpen" | "onSessionError"> & { runId: string; resultId: string }) {
  const saved = useSavedRecord<OutageResult>(runPath(runId) + "/results/" + encodeURIComponent(resultId), onSessionError);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, []);
  return <aside className="case-hint" data-testid="checkpoint-handoff-feedback" aria-label="Manifest feedback from your saved check">
    <h3 tabIndex={-1} ref={heading}>Repair the saved manifest</h3>
    {saved.data ? <p>{saved.data.feedback.find((item) => item.id === "repair")?.message}</p> : <ReadStatus error={saved.error} retry={saved.retry} />}
    <button className="text-button" onClick={() => onOpen({ runId, resultId })}>Open the check behind this feedback →</button>
  </aside>;
}

function CheckpointEditor({ initial, csrf, onOpen, onSessionError, onDraftChange, handoff }: PanelProps & { initial: OutageWorkspace }) {
  const [workspace, setWorkspace] = useState(initial);
  const [draft, setDraft] = useState(initial.draft);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const active = useRef<AbortController | null>(null);
  const closed = workspace.status === "completed";
  const dirty = !sameAnswers(draft, workspace.draft);
  const overLimit = draft.manifest.length > manifestLimit && Array.from(draft.manifest).length > manifestLimit;
  const path = runPath(workspace.id);
  const latestMiss = workspace.results[0]?.outcome === "miss" ? workspace.results[0] : null;
  const hint = latestMiss ? workspace.hints.find((item) => item.result_id === latestMiss.id) : null;
  const locked = busy || conflict || closed;
  useEffect(() => {
    onDraftChange(dirty);
    if (!dirty) return;
    function warn(event: BeforeUnloadEvent) { event.preventDefault(); event.returnValue = ""; }
    window.addEventListener("beforeunload", warn);
    return () => { window.removeEventListener("beforeunload", warn); onDraftChange(false); };
  }, [dirty, onDraftChange]);
  useEffect(() => () => active.current?.abort(), []);

  function edit(values: Partial<Draft>) {
    setDraft({ ...draft, ...values });
    setError("");
  }
  function chooseResource(value: string) {
    const resource = value === "service" || value === "policy" ? value : null;
    if (draft.resource && draft.manifest !== workspace.starters[draft.resource]
      && !window.confirm("Replace your edited YAML with the selected resource’s snapshot?")) return;
    edit({ resource, manifest: resource ? workspace.starters[resource] : "" });
  }
  useCourseDraftSave(dirty && !locked && !overLimit ? () => act("save") : null);

  async function act(action: "save" | "check" | "inspect" | "hint", id?: string) {
    if (active.current) return false;
    const controller = new AbortController();
    active.current = controller;
    const signal = controller.signal;
    setBusy(true);
    setError("");
    try {
      if (action === "inspect" || action === "hint") {
        const next = await request<OutageWorkspace>(path + "/" + action, { method: "POST", csrf, signal,
            body: action === "inspect" ? { snapshot_id: id } : { result_id: id } });
        if (signal.aborted) return false;
        // Refresh provenance without discarding an edit or accepting a concurrent draft underneath it.
        if (dirty && !sameAnswers(next.draft, workspace.draft)) setConflict(true);
        else if (!dirty) { setDraft(next.draft); setConflict(false); }
        setWorkspace(next);
        return true;
      }
      let saved = workspace;
      if (dirty) {
        saved = await request<OutageWorkspace>(path + "/draft", { method: "PUT", csrf, signal,
          body: { ...draft, revision: workspace.draft.revision } });
        if (signal.aborted) return false;
        setWorkspace(saved); setDraft(saved.draft); onDraftChange(false);
      }
      if (action === "check") {
        const result = await request<OutageResult>(path + "/check", { method: "POST", csrf, signal,
          body: { draft_revision: saved.draft.revision } });
        if (!signal.aborted) onOpen({ runId: workspace.id, resultId: result.id });
      }
      return true;
    } catch (reason) {
      if (!signal.aborted && !await onSessionError(reason)) {
        setError(messageOf(reason));
        if (reason instanceof ApiError && reason.status === 409) {
          try {
            const saved = await request<OutageWorkspace>(path, { signal });
            if (!signal.aborted) { setWorkspace(saved); setConflict(true); }
          } catch { /* Keep the local edit until the account version can be compared. */ }
        }
      }
      return false;
    } finally {
      active.current = null;
      if (!signal.aborted) setBusy(false);
    }
  }
  return <>
    <div className="page-heading"><div><p className="eyebrow">CKA · {workspace.review_id ? "Delayed outage recheck" : "15-minute checkpoint"}</p>
      <h1>{workspace.title}</h1><p className="lead">{workspace.ticket}</p></div>
      {closed && <span className="badge teal">Completed</span>}</div>
    <div className="exercise-layout">
      <article className="exercise-brief"><h2>Investigation</h2><p>{workspace.instructions}</p>
        <SnapshotList snapshots={workspace.snapshots} inspected={workspace.inspected} busy={busy || conflict} closed={closed} handoff={closed ? undefined : handoff}
          onInspect={(id) => closed ? Promise.resolve(true) : act("inspect", id)} />
      </article>
      <section className="manifest-editor" aria-labelledby="checkpoint-response">
        <h2 id="checkpoint-response">Your response</h2>
        <div className="case-diagnosis"><label htmlFor="checkpoint-diagnosis">What caused the outage?</label>
          <select id="checkpoint-diagnosis" data-testid="checkpoint-diagnosis" disabled={locked} value={draft.diagnosis ?? ""}
            onChange={(e) => edit({ diagnosis: e.target.value || null })}>
            <option value="">Choose a diagnosis</option>{workspace.diagnoses.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select></div>
        <div className="case-diagnosis"><label htmlFor="checkpoint-observation">Which observation supports your diagnosis?</label>
          <select id="checkpoint-observation" data-testid="checkpoint-observation" disabled={locked} value={draft.observation ?? ""}
            onChange={(e) => edit({ observation: e.target.value || null })}>
            <option value="">Choose an observation</option>{workspace.observations.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select></div>
        <div className="case-diagnosis"><label htmlFor="checkpoint-resource">Which resource needs a repair?</label>
          <select id="checkpoint-resource" data-testid="checkpoint-resource" disabled={locked} value={draft.resource ?? ""}
            onChange={(e) => chooseResource(e.target.value)}>
            <option value="">Choose a resource</option>{Object.entries(resourceLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select></div>
        {!closed && handoff?.finding === "repair" && <RepairFeedback runId={workspace.id} resultId={handoff.result_id} onOpen={onOpen} onSessionError={onSessionError} />}
        <label htmlFor="checkpoint-yaml">YAML manifest</label>
        <textarea id="checkpoint-yaml" data-testid="checkpoint-yaml" rows={14} readOnly={locked || !draft.resource}
          value={draft.manifest} placeholder="Choose a resource to load its YAML." onChange={(e) => edit({ manifest: e.target.value })}
          aria-describedby="checkpoint-save-status" aria-invalid={overLimit || undefined} autoCapitalize="off" autoCorrect="off" spellCheck={false} />
        {overLimit && <p role="alert" className="notice error">Shorten the manifest to 16,384 characters before saving or checking.</p>}
        <p className="manifest-save-status" id="checkpoint-save-status" role="status">{dirty ? "Unsaved edits" : closed
          ? "Final draft saved to your account." : workspace.draft.resource || workspace.draft.diagnosis || workspace.draft.observation
            ? "Draft saved to your account." : "Choose a diagnosis, observation, and resource to check."}</p>
        {!closed && <div className="button-row">
          <button className="button secondary" data-testid="checkpoint-save" disabled={locked || !dirty || overLimit}
            onClick={() => void act("save")}>Save draft</button>
          <button className="button primary" data-testid="checkpoint-check" disabled={locked || overLimit || !draft.diagnosis || !draft.observation || !draft.resource || !draft.manifest.trim()}
            onClick={() => void act("check")}>Check response</button>
        </div>}
        {error && <p className="notice error" role="alert">{error}</p>}
        {conflict && <div className="exercise-conflict"><h3>Compare the saved response</h3>
          <p>{workspace.diagnoses.find((row) => row.id === workspace.draft.diagnosis)?.label ?? "No diagnosis"}
            {" · "}{workspace.observations.find((row) => row.id === workspace.draft.observation)?.label ?? "No observation"}
            {" · "}{workspace.draft.resource ? resourceLabels[workspace.draft.resource] : "No resource"}</p>
          <pre>{workspace.draft.manifest || "No saved YAML"}</pre><div className="button-row">
            {!closed && <button className="button secondary" onClick={() => { setConflict(false); setError(""); }}>Keep my edits</button>}
            <button className="text-button" onClick={() => { setDraft(workspace.draft); setConflict(false); setError(""); }}>Use saved response</button>
          </div></div>}
        {latestMiss && !closed && <aside className="case-hint" aria-label="Hint for the latest check">
          {hint ? <div data-testid="checkpoint-shown-hint" role="status"><strong>Hint for this check</strong><p>{hint.text}</p></div>
            : <><p>Requesting a hint records assistance on this checkpoint.</p>
              <button className="button secondary" data-testid="checkpoint-hint" disabled={locked}
                onClick={() => void act("hint", latestMiss.id)}>Get a targeted hint</button></>}
        </aside>}
      </section>
    </div>
    {workspace.results.length > 0 && <section className="exercise-history" aria-labelledby="checkpoint-history"><h2 id="checkpoint-history">Saved checks</h2>
      <ul>{workspace.results.map((result) => <li key={result.id}><div><strong>{checkpointOutcomes[result.outcome]}</strong>
        <p>{result.score} / {result.total} requirements met</p></div>
        <button className="text-button" data-testid={`checkpoint-result-${result.id}`}
          onClick={() => onOpen({ runId: workspace.id, resultId: result.id })}>Open saved check →</button></li>)}</ul>
    </section>}
  </>;
}

function ResultPage({ result, ...props }: PanelProps & { result: OutageResult }) {
  const { data: history } = useSavedRecord<OutageHistory>(checkpointPath, props.onSessionError);
  const latest = history?.runs[0];
  return <CheckpointRecord result={result} actions={<>
    {!result.review_id && (result.outcome === "hinted_repair" || result.outcome === "unassisted_repair") && props.resultFollowup}
    <div className="button-row"><button className="button secondary" data-testid="checkpoint-reopen"
      onClick={() => props.onOpen({ runId: result.run_id, resultId: null })}>{result.outcome === "miss" ? "Reopen saved draft" : "Review saved checkpoint"}</button>
      {props.onCoach && <button className="button secondary" data-testid="checkpoint-open-coach" disabled={props.coachBusy}
        onClick={props.onCoach}>Coach my next 15 minutes →</button>}
      {!result.review_id && history?.can_assign && latest?.id === result.run_id && latest.status === "completed" && latest.latest_result_id === result.id && <StartButton {...props} after={result.run_id} />}</div>
  </>} />;
}

export function ArchivedCheckpoint({ runId, resultId, onSessionError }: {
  runId: string; resultId: string; onSessionError: PanelProps["onSessionError"];
}) {
  const path = runPath(runId) + "/results/" + encodeURIComponent(resultId);
  const saved = useSavedRecord<OutageResult>(path, onSessionError);
  return saved.data ? <CheckpointRecord result={saved.data} /> : <ReadStatus {...saved} />;
}

function CheckpointRecord({ result, actions }: { result: OutageResult; actions?: ReactNode }) {
  const submitted = result.draft;
  return <section data-testid="checkpoint-result">
    <div className="page-heading"><div><p className="eyebrow">{result.review_id ? "Saved outage recheck" : "Saved checkpoint"} · Case revision {result.case_revision} · Grader revision {result.grader_revision}</p>
      <h1>{result.title}</h1><p className="lead">{result.ticket}</p></div><span className="badge teal">{result.label}</span></div>
    <div className="exercise-score"><strong>{result.score}<small> / {result.total}</small></strong>
      <div><h2 data-testid="checkpoint-outcome" data-outcome={result.outcome}>{checkpointOutcomes[result.outcome]}</h2>
        <p>Diagnosis, supporting observation, and manifest repair</p></div></div>
    <section className="exercise-feedback" aria-labelledby="checkpoint-feedback"><h2 id="checkpoint-feedback">Check feedback</h2>
      <ul>{result.feedback.map((item) => <li key={item.id} data-testid={`checkpoint-feedback-${item.id}`}>
        <div><span className={`badge ${item.passed ? "teal" : "amber"}`}>{item.passed ? "Met" : "Needs attention"}</span>
          <h3>{feedbackLabels[item.id]}</h3></div><p>{item.message}</p></li>)}</ul></section>
    {result.recommendation && <aside className="coach-step" data-testid="checkpoint-next-action"><h2>Next action</h2><p>{result.recommendation}</p></aside>}
    {actions}
    <section className="case-record" aria-label="Submitted evidence"><h2>Submitted response</h2>
      <dl><div><dt>Diagnosis</dt><dd>{result.diagnoses.find((item) => item.id === submitted.diagnosis)?.label ?? "None"}</dd></div>
        <div><dt>Supporting observation</dt><dd>{result.observations.find((item) => item.id === submitted.observation)?.label ?? "None"}</dd></div>
        <div><dt>Inspected snapshots</dt><dd data-testid="checkpoint-result-inspected">{result.snapshots.filter((item) => result.inspected.includes(item.id)).map((item) => item.label).join(", ") || "None"}</dd></div>
        <div><dt>Hints before this check</dt><dd data-testid="checkpoint-result-hints">{result.hints.length
          ? <ul>{result.hints.map((item) => <li key={item.result_id}>{item.text}</li>)}</ul> : "None"}</dd></div></dl>
      <details className="submitted-manifest"><summary>Submitted {submitted.resource ? resourceLabels[submitted.resource] : ""} YAML and snapshots</summary>
        <pre tabIndex={0} data-testid="checkpoint-submitted-yaml">{submitted.manifest}</pre>
        {result.snapshots.map((item) => <div key={item.id}><h3>{item.label}</h3><pre tabIndex={0}>{item.content}</pre></div>)}</details>
    </section>
  </section>;
}

export function CheckpointPanel(props: PanelProps) {
  const { route, onSessionError } = props;
  const path = runPath(route.runId) + (route.resultId ? "/results/" + encodeURIComponent(route.resultId) : "");
  const { data, error, retry } = useSavedRecord<OutageWorkspace | OutageResult>(path, onSessionError);
  return <>
    {props.onBack && <button className="text-button back-link" onClick={props.onBack}>← Dashboard</button>}
    {!data ? <ReadStatus error={error} retry={retry} /> : "run_id" in data ? <ResultPage {...props} result={data} /> : <CheckpointEditor {...props} initial={data} />}
  </>;
}


// Viewing the review detail is read-only. Opening its exercise assigns or resumes the same run.
export function OutageRecheck({ reviewId, runId, resultId, csrf, onOpen, onSessionError, onDraftChange }: {
  reviewId: string; runId?: string | null; resultId?: string;
} & Pick<PanelProps, "csrf" | "onOpen" | "onSessionError" | "onDraftChange">) {
  const [assignedId, setAssignedId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (runId || resultId) return;
    const controller = new AbortController();
    setError("");
    request<OutageWorkspace>(`/coach/followups/${encodeURIComponent(reviewId)}/checkpoint`, {
      method: "POST", csrf, signal: controller.signal,
    }).then((workspace) => {
      if (!controller.signal.aborted) setAssignedId(workspace.id);
    }).catch(async (problem: unknown) => {
      if (!controller.signal.aborted && !await onSessionError(problem)) setError(messageOf(problem));
    });
    return () => controller.abort();
  }, [reviewId, runId, resultId, csrf, onSessionError, retry]);
  const id = runId ?? assignedId;
  if (!id) return resultId ? <p role="alert">This review has no assigned checkpoint.</p>
    : <ReadStatus error={error} retry={() => setRetry((n) => n + 1)} />;
  return <CheckpointPanel key={id + "/" + (resultId ?? "")} route={{ runId: id, resultId: resultId ?? null }}
    csrf={csrf} coachBusy={false} onOpen={onOpen} onSessionError={onSessionError} onDraftChange={onDraftChange} />;
}
