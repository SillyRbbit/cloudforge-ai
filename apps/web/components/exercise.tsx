"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, request } from "../lib/api";
import type { ExerciseDraft, ExerciseResult, ExerciseWorkspace } from "../lib/types";
import { safeSourceUrl } from "./learning";
import { CaseHint, CaseResultRecord, requestCaseHint, SnapshotEvidence, type CaseWorkspace } from "./service-case";

const MANIFEST_LIMIT = 16_384;

type SessionErrorHandler = (error: unknown) => Promise<boolean>;

function messageOf(error: unknown) {
  return error instanceof Error ? error.message : "The exercise service could not complete this request.";
}

function whenChecked(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit",
  }).format(new Date(value));
}

function useExerciseRead<T>(path: string, onSessionError: SessionErrorHandler) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    setError("");
    request<T>(path, { signal: controller.signal }).then((record) => {
      if (!controller.signal.aborted) setData(record);
    }).catch(async (reason: unknown) => {
      if (!controller.signal.aborted && !await onSessionError(reason)) setError(messageOf(reason));
    });
    return () => controller.abort();
  }, [path, reload, onSessionError]);
  return { data, error, retry: () => setReload((n) => n + 1) };
}

function ReadStatus({ error, retry }: { error: string; retry: () => void }) {
  return error ? <div className="notice error" role="alert"><p>{error}</p><button className="button secondary" onClick={retry}>Try again</button></div>
    : <p role="status">Loading your exercise…</p>;
}

type EditorProps = {
  exerciseId: string;
  csrf: string;
  onResult: (id: string) => void;
  onMap: () => void;
  backLabel?: string;
  backTestId?: string;
  onSessionError: SessionErrorHandler;
  onDraftChange: (dirty: boolean) => void;
};

export function ExerciseEditor(props: EditorProps) {
  const { data, error, retry } = useExerciseRead<ExerciseWorkspace>(`/exercises/${encodeURIComponent(props.exerciseId)}`, props.onSessionError);
  return <>
    <button className="text-button back-link" data-testid={props.backTestId} onClick={props.onMap}>← {props.backLabel ?? "Objective map"}</button>
    {data ? <DraftEditor {...props} initial={data} /> : <ReadStatus error={error} retry={retry} />}
  </>;
}

function DraftEditor({ initial, csrf, onResult, onSessionError, onDraftChange }: EditorProps & { initial: ExerciseWorkspace }) {
  const [workspace, setWorkspace] = useState(initial);
  const [manifest, setManifest] = useState(initial.draft?.manifest ?? initial.case?.starter_manifest ?? "");
  const [diagnosis, setDiagnosis] = useState<string>(initial.draft?.diagnosis ?? "");
  const [operation, setOperation] = useState<"save" | "check" | "compare" | "inspect" | "hint" | null>(null);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [comparison, setComparison] = useState<ExerciseWorkspace | null>(null);
  const active = useRef<AbortController | null>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const { exercise, draft, results } = workspace;
  const url = `/exercises/${encodeURIComponent(exercise.id)}`;
  const source = safeSourceUrl(exercise.source_url);
  const inputNote = exercise.input_notice;
  const baseline = draft?.manifest ?? workspace.case?.starter_manifest ?? "";
  const dirty = manifest !== baseline || diagnosis !== (draft?.diagnosis ?? "");
  const latestCheck = results[0];
  const latestMiss = latestCheck && latestCheck.score < latestCheck.total && latestCheck.exercise_revision === exercise.revision ? latestCheck : null;
  const overLimit = manifest.length > MANIFEST_LIMIT && Array.from(manifest).length > MANIFEST_LIMIT;
  const descriptionIds = [inputNote && "manifest-input-note", "draft-status", overLimit && "manifest-size-error"].filter(Boolean).join(" ");
  const staleTask = !!draft && exercise.revision !== draft.exercise_revision;
  const draftStatus = dirty ? "Unsaved edits" : draft ? "Draft saved to your account." : "No saved draft yet.";

  useEffect(() => {
    return () => {
      active.current?.abort();
      onDraftChange(false);
    };
  }, [onDraftChange]);

  useEffect(() => {
    if (!dirty) return;
    const beforeUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [dirty]);

  function edit(text: string, selected = diagnosis) {
    setManifest(text);
    setDiagnosis(selected);
    onDraftChange(text !== baseline || selected !== (draft?.diagnosis ?? ""));
    setError("");
  }

  async function updateInvestigation(action: "inspect" | "hint", id: string) {
    if (active.current) return false;
    const controller = new AbortController();
    active.current = controller;
    setOperation(action);
    setError("");
    try {
      const next = action === "hint" ? await requestCaseHint(url, csrf, exercise.revision, id, controller.signal)
        : await request<CaseWorkspace>(url + "/inspect", {
          method: "POST", csrf, signal: controller.signal, body: { exercise_revision: exercise.revision, evidence_id: id },
        });
      if (controller.signal.aborted) return false;
      setWorkspace((current) => ({ ...current, case: next }));
      return true;
    } catch (reason) {
      if (!controller.signal.aborted && !await onSessionError(reason)) {
        if (reason instanceof ApiError && reason.status === 409) setConflict(true);
        setError(messageOf(reason));
      }
      return false;
    } finally {
      if (!controller.signal.aborted) setOperation(null);
      active.current = null;
    }
  }

  async function perform(action: "save" | "check" | "compare") {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    const signal = controller.signal;
    setOperation(action);
    setError("");
    try {
      if (action === "compare") {
        const latest = await request<ExerciseWorkspace>(url, { signal });
        if (!signal.aborted) setComparison(latest);
        return;
      }
      let saved = draft;
      if (dirty || staleTask || !saved) {
        saved = await request<ExerciseDraft>(url + "/draft", {
          method: "PUT", csrf, signal,
          body: { manifest, revision: draft?.revision ?? 0, exercise_revision: exercise.revision,
            ...(workspace.case ? { diagnosis: diagnosis || null } : {}) },
        });
        if (signal.aborted) return;
        setWorkspace({ ...workspace, draft: saved });
        onDraftChange(false);
      }
      if (action === "check") {
        const result = await request<ExerciseResult>(url + "/check", {
          method: "POST", csrf, signal,
          body: { draft_revision: saved.revision, exercise_revision: exercise.revision },
        });
        if (!signal.aborted) onResult(result.id);
      }
    } catch (reason) {
      if (signal.aborted || await onSessionError(reason)) return;
      if (reason instanceof ApiError && reason.status === 409) setConflict(true);
      setError(messageOf(reason));
    } finally {
      if (!signal.aborted) setOperation(null);
      active.current = null;
    }
  }

  function resolveConflict(keepMine: boolean) {
    if (!comparison) return;
    const theirManifest = comparison.draft?.manifest ?? comparison.case?.starter_manifest ?? "";
    const theirDiagnosis = comparison.draft?.diagnosis ?? "";
    const nextText = keepMine ? manifest : theirManifest;
    const nextDiagnosis = keepMine ? diagnosis : theirDiagnosis;
    setWorkspace(comparison);
    setManifest(nextText);
    setDiagnosis(nextDiagnosis);
    onDraftChange(nextText !== theirManifest || nextDiagnosis !== theirDiagnosis);
    setConflict(false);
    setComparison(null);
    setError("");
    editor.current?.focus();
  }

  return <>
    <div className="page-heading"><div><p className="eyebrow">{workspace.case ? "TROUBLESHOOTING CASE" : "CONFIGURATION EXERCISE"}</p><h1>{exercise.title}</h1>
      <p className="lead">{workspace.case ? "Investigate the ticket, choose a diagnosis and check your repaired Service against the saved snapshot." : "Save your YAML to resume later, or check it against the task requirements. The checker runs locally."}</p>
    </div><span className="badge">{workspace.case ? `Snapshot revision ${workspace.case.fixture_revision}` : `Exercise revision ${exercise.revision}`}</span></div>
    <div className="exercise-layout">
      <section className="exercise-brief" aria-labelledby="exercise-task">
        <h2 id="exercise-task">{workspace.case ? "Support ticket" : "Your task"}</h2>
        {workspace.case && <p className="case-ticket">{workspace.case.ticket}</p>}
        <p className="exercise-instructions">{exercise.instructions}</p>
        {workspace.case && <SnapshotEvidence investigation={workspace.case} busy={!!operation || conflict}
          onInspect={(id) => updateInvestigation("inspect", id)} />}
        <h3>Requirements</h3><ul>{exercise.requirements.map((item) => <li key={item.id}>{item.label}</li>)}</ul>
        {source && <a href={source} target="_blank" rel="noopener noreferrer">Kubernetes documentation <span aria-hidden="true">↗</span><span className="sr-only"> (opens in a new tab)</span></a>}
      </section>
      <section className="manifest-editor" aria-labelledby="manifest-heading">
        {workspace.case && <div className="case-diagnosis"><label htmlFor="case-diagnosis">What caused the Service problem?</label>
          <select id="case-diagnosis" data-testid="case-diagnosis" value={diagnosis} disabled={!!operation}
            onChange={(event) => edit(manifest, event.target.value)}>
            <option value="">Choose a diagnosis</option>
            {workspace.case.diagnoses.map((choice) => <option key={choice.id} value={choice.id}>{choice.label}</option>)}
          </select>
        </div>}
        <h2 id="manifest-heading"><label htmlFor="exercise-yaml">YAML manifest</label></h2>
        {staleTask && <p className="notice" role="status">This draft was saved for exercise revision {draft.exercise_revision}. Review the current requirements and save your draft for revision {exercise.revision} before checking.</p>}
        {inputNote && <p className="notice manifest-input-note" id="manifest-input-note">{inputNote}</p>}
        <textarea ref={editor} id="exercise-yaml" spellCheck={false} autoCapitalize="off" autoCorrect="off"
          rows={14} value={manifest} onChange={(event) => edit(event.target.value)} readOnly={!!operation}
          aria-invalid={overLimit || undefined} aria-describedby={descriptionIds} placeholder={"apiVersion: …\nkind: …\nmetadata:\n  name: …"}/>
        {overLimit && <p className="notice error" id="manifest-size-error" role="alert">Your manifest exceeds 16,384 characters. Shorten it before saving or checking. Your pasted text is still in the editor.</p>}
        <p className="manifest-save-status" id="draft-status" role="status">{operation === "save" ? "Saving draft…" : operation === "check" ? "Checking manifest…" : draftStatus}</p>
        <div className="button-row">
          <button className="button secondary" disabled={!!operation || overLimit || conflict || (!dirty && !staleTask)} onClick={() => void perform("save")}>Save draft</button>
          <button className="button primary" disabled={!!operation || overLimit || conflict || staleTask || !manifest.trim()} onClick={() => void perform("check")}>Check manifest</button>
        </div>
        {workspace.case && latestMiss && <CaseHint investigation={workspace.case} resultId={latestMiss.id}
          busy={!!operation || conflict} onHint={() => void updateInvestigation("hint", latestMiss.id)} />}
        {error && <p className="notice error" role="alert">{error}</p>}
        {conflict && <div className="exercise-conflict"><h3>Review the latest saved version</h3>
          {comparison ? <><p>Exercise revision {comparison.exercise.revision} · Saved draft revision {comparison.draft?.revision ?? 0}</p>
            {comparison.case && <p>Saved diagnosis · {comparison.case.diagnoses.find((choice) => choice.id === comparison.draft?.diagnosis)?.label ?? "None"}</p>}
            <pre>{comparison.draft?.manifest ?? comparison.case?.starter_manifest ?? "Empty draft"}</pre>
            <div className="button-row"><button className="button secondary" onClick={() => resolveConflict(true)}>Keep my edits</button>
              <button className="text-button" onClick={() => resolveConflict(false)}>Use saved draft</button></div></>
            : <><p>Your editor still contains your text. Compare it with the saved version before saving again.</p>
              <button className="button secondary" disabled={!!operation} onClick={() => void perform("compare")}>Compare saved draft</button></>}
        </div>}
      </section>
    </div>
    <section className="exercise-history" aria-labelledby="exercise-history-heading">
      <h2 id="exercise-history-heading">Saved checks</h2>
      {results.length ? <ul>{results.map((item) => <li key={item.id}><div>
        <time dateTime={item.checked_at}>{whenChecked(item.checked_at)}</time>
        <p>{item.score} / {item.total} requirements met · Exercise revision {item.exercise_revision} · Grader revision {item.grader_revision}</p></div>
        <button className="text-button" data-testid={`exercise-result-${item.id}`} onClick={() => onResult(item.id)}>Open saved result <span aria-hidden="true">→</span></button></li>)}</ul>
        : <p>Your first checked manifest will appear here.</p>}
    </section>
  </>;
}

function LatestMissHint({ result, csrf, onSessionError }: {
  result: ExerciseResult; csrf: string; onSessionError: SessionErrorHandler;
}) {
  const url = `/exercises/${encodeURIComponent(result.exercise_id)}`;
  const workspace = useExerciseRead<ExerciseWorkspace>(url, onSessionError);
  const [updated, setUpdated] = useState<CaseWorkspace | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  const data = workspace.data;
  if (workspace.error) return <ReadStatus error={workspace.error} retry={workspace.retry} />;
  if (!data?.case || data.results[0]?.id !== result.id || data.exercise.revision !== result.exercise_revision) return null;

  async function showHint() {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setError("");
    try {
      const response = await requestCaseHint(url, csrf, result.exercise_revision, result.id, controller.signal);
      if (!controller.signal.aborted) setUpdated(response);
    } catch (reason) {
      if (!controller.signal.aborted && !await onSessionError(reason)) {
        setError(messageOf(reason));
        if (reason instanceof ApiError && reason.status === 409) workspace.retry();
      }
    } finally {
      if (!controller.signal.aborted) setPending(false);
      active.current = null;
    }
  }

  return <><CaseHint investigation={updated ?? data.case} resultId={result.id} busy={pending} onHint={() => void showHint()} />
    {error && <p className="notice error" role="alert">{error}</p>}</>;
}

export function CheckedManifest({ exerciseId, resultId, csrf, onBack, onSessionError, hideBack = false, allowCaseActions = true }: {
  exerciseId: string; resultId: string; csrf: string; onBack: () => void; onSessionError: SessionErrorHandler; hideBack?: boolean; allowCaseActions?: boolean;
}) {
  const { data, error, retry } = useExerciseRead<ExerciseResult>(`/exercise-results/${encodeURIComponent(resultId)}`, onSessionError);
  return <>
    {!hideBack && <button className="text-button back-link" onClick={onBack}>← Back to exercise</button>}
    {!data ? <ReadStatus error={error} retry={retry} /> : data.exercise_id !== exerciseId
      ? <p className="notice error" role="alert">This saved check belongs to a different exercise.</p>
      : <section data-testid="exercise-result">
        <div className="page-heading"><div><p className="eyebrow">{data.case ? "SAVED TROUBLESHOOTING CASE" : "SAVED CONFIGURATION EXERCISE"}</p><h1>{data.title}</h1>
          <p className="lead"><time dateTime={data.checked_at}>{whenChecked(data.checked_at)}</time> · Exercise revision {data.exercise_revision} · Grader revision {data.grader_revision}</p>
        </div><span className="badge teal">{data.label}</span></div>
        <div className="exercise-score"><strong>{data.score}<small> / {data.total}</small></strong>
          <div><h2>Requirements met</h2><p>The local checker evaluated the submitted YAML against the requirements below.</p></div></div>
        {data.case && <CaseResultRecord record={data.case} exerciseId={data.exercise_id} />}
        {data.diagnostic && <p className="notice error" aria-label="Manifest diagnostic">{data.diagnostic}</p>}
        <section className="exercise-feedback" aria-labelledby="feedback-heading">
          <h2 id="feedback-heading">Requirement feedback</h2>
          <ul>{data.feedback.map((item) => <li key={item.id} data-testid={`feedback-${item.id}`}>
            <div><span className={`badge ${item.passed ? "teal" : "amber"}`}>{item.passed ? "Met" : "Needs attention"}</span><h3>{item.label}</h3></div>
            <p>{item.message}</p></li>)}</ul>
        </section>
        {data.case && allowCaseActions && data.score < data.total && <LatestMissHint result={data} csrf={csrf} onSessionError={onSessionError} />}
        {data.case && allowCaseActions && <button className="button secondary case-back" onClick={onBack}>{data.score < data.total ? "Reopen case draft" : "Return to case"}</button>}
        <details className="submitted-manifest"><summary>Submitted YAML and task</summary><p>{data.instructions}</p><pre>{data.manifest}</pre></details>
      </section>}
  </>;
}
