"use client";

import { useCourseDraftSave } from "../lib/course-switch";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, request } from "../lib/api";
import type { ExerciseDraft, ExerciseResult, ExerciseWorkspace, PolicyComparison, PolicyDraftPreview, PolicyPracticeSource } from "../lib/types";
import { useSavedRecord } from "../lib/use-saved-record";
import { safeSourceUrl } from "./learning";
import { canComparePolicy, ConnectionEvidence, DraftPreviewEvidence, networkPolicyId, policyComparisonPath, PolicyComparisonPanel } from "./policy-comparison";
import { MatchingNote } from "./notes";
import { ResultExplanation } from "./result-explanation";
import { serviceCaseId, CaseHint, CaseResultRecord, requestCaseHint, SnapshotEvidence, type CaseWorkspace } from "./service-case";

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

function ReadStatus({ error, retry }: { error: string; retry: () => void }) {
  return error ? <div className="notice error" role="alert"><p>{error}</p><button className="button secondary" onClick={retry}>Try again</button></div>
    : <p role="status">Loading your exercise…</p>;
}

type EditorProps = {
  exerciseId: string;
  submittedResultId?: string;
  connectionResultId?: string;
  repairEvidence?: ReactNode;
  onSavedSubmission?: () => void;
  policyPracticeSource?: PolicyPracticeSource;
  onChecked?: (id: string) => void;
  csrf: string;
  onResult: (id: string) => void;
  onMap: () => void;
  backLabel?: string;
  backTestId?: string;
  onSessionError: SessionErrorHandler;
  onDraftChange: (dirty: boolean) => void;
};

export function ExerciseEditor(props: EditorProps) {
  const { data, error, retry } = useSavedRecord<ExerciseWorkspace>(`/exercises/${encodeURIComponent(props.exerciseId)}`, props.onSessionError);
  return <>
    <button className="text-button back-link" data-testid={props.backTestId} onClick={props.onMap}>← {props.backLabel ?? "Objective map"}</button>
    {data ? (props.connectionResultId
      ? <PolicyDraft {...props} initial={data} resultId={props.connectionResultId} />
      : props.submittedResultId ? <SubmittedDraft {...props} initial={data} resultId={props.submittedResultId} />
      : <DraftEditor {...props} initial={data} />) : <ReadStatus error={error} retry={retry} />}
  </>;
}

function PolicyDraft({ resultId, initial, ...props }: EditorProps & { initial: ExerciseWorkspace; resultId: string }) {
  const record = useSavedRecord<ExerciseResult>(`/exercise-results/${encodeURIComponent(resultId)}`, props.onSessionError);
  const saved = useSavedRecord<PolicyComparison>(policyComparisonPath(resultId), props.onSessionError);
  if (!record.data) return <ReadStatus error={record.error} retry={record.retry} />;
  if (!saved.data) return <ReadStatus error={saved.error} retry={saved.retry} />;
  const result = record.data;
  if (initial.exercise.id !== networkPolicyId || !canComparePolicy(result) || saved.data.result_id !== result.id) {
    return <p className="notice error" role="alert">This comparison belongs to a different result.</p>;
  }
  return <DraftEditor {...props} initial={initial} previewResultId={saved.data.connection ? resultId : undefined} repairEvidence={
    <section className="original-selector-miss" aria-label="Original manifest result">
      <h2>Original manifest result</h2>
      <p>{result.score} / {result.total} requirements met · {result.label}</p>
      <p><time dateTime={result.checked_at}>{whenChecked(result.checked_at)}</time> · Draft revision {saved.data.draft_revision}</p>
      <ul>{result.feedback.filter(row => !row.passed).map(row => <li key={row.id}>{row.message}</li>)}</ul>
      <details><summary>View originally submitted YAML</summary><pre>{result.manifest}</pre></details>
      <details><summary>Static policy comparison</summary><ConnectionEvidence comparison={saved.data} /></details>
    </section>
  } />;
}

function SubmittedDraft({ initial, resultId, ...props }: EditorProps & { initial: ExerciseWorkspace; resultId: string }) {
  const record = useSavedRecord<ExerciseResult>(`/exercise-results/${encodeURIComponent(resultId)}`, props.onSessionError);
  if (!record.data) return <ReadStatus error={record.error} retry={record.retry} />;
  const saved = record.data;
  if (saved.exercise_id !== serviceCaseId || saved.exercise_id !== initial.exercise.id || !saved.case) {
    return <p className="notice error" role="alert">This submission belongs to a different case.</p>;
  }
  if (saved.exercise_revision !== initial.exercise.revision) {
    return <section><h1>Archived submission</h1><p>The case has been revised since this check. Your submitted work is preserved below.</p>
      <CaseResultRecord record={saved.case} exerciseId={saved.exercise_id} />
      <pre className="archived-submission">{saved.manifest}</pre></section>;
  }
  return <DraftEditor {...props} initial={initial} submitted={saved} />;
}

function DraftEditor({ initial, submitted, repairEvidence, previewResultId, csrf, policyPracticeSource, onChecked, onResult, onSessionError, onDraftChange, onSavedSubmission }: EditorProps & {
  initial: ExerciseWorkspace; submitted?: ExerciseResult; previewResultId?: string;
}) {
  const [workspace, setWorkspace] = useState(initial);
  const [manifest, setManifest] = useState(submitted?.manifest ?? initial.draft?.manifest ?? initial.case?.starter_manifest ?? "");
  const [diagnosis, setDiagnosis] = useState<string>((submitted ? submitted.case?.diagnosis : initial.draft?.diagnosis) ?? "");
  const [operation, setOperation] = useState<"save" | "check" | "compare" | "preview" | "inspect" | "hint" | null>(null);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [preview, setPreview] = useState<PolicyDraftPreview | null>(null);
  const [comparison, setComparison] = useState<ExerciseWorkspace | null>(null);
  const active = useRef<AbortController | null>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const { exercise, draft, results } = workspace;
  const url = `/exercises/${encodeURIComponent(exercise.id)}`;
  const source = safeSourceUrl(exercise.source_url);
  const inputNote = exercise.input_notice;
  const baseline = draft?.manifest ?? workspace.case?.starter_manifest ?? "";
  const savedDiagnosis = draft?.diagnosis ?? "";
  const dirty = manifest !== baseline || diagnosis !== savedDiagnosis;
  const initialText = submitted?.manifest ?? baseline;
  const initialDiagnosis = submitted ? submitted.case?.diagnosis ?? "" : savedDiagnosis;
  const edited = manifest !== initialText || diagnosis !== initialDiagnosis;
  const newerDraft = !!(submitted && draft &&
    (submitted.manifest !== baseline || (submitted.case?.diagnosis ?? "") !== savedDiagnosis));
  const latestCheck = results[0];
  const latestMiss = latestCheck && latestCheck.score < latestCheck.total && latestCheck.exercise_revision === exercise.revision ? latestCheck : null;
  const overLimit = manifest.length > MANIFEST_LIMIT && Array.from(manifest).length > MANIFEST_LIMIT;
  const descriptionIds = [inputNote && "manifest-input-note", "draft-status", overLimit && "manifest-size-error"].filter(Boolean).join(" ");
  const staleTask = !!draft && exercise.revision !== draft.exercise_revision;
  const draftStatus = submitted && !edited ? "Showing the submitted draft." : dirty ? "Unsaved edits" : draft ? "Draft saved to your account." : "No saved draft yet.";

  useEffect(() => {
    return () => {
      active.current?.abort();
      onDraftChange(false);
    };
  }, [onDraftChange]);

  useEffect(() => {
    if (!edited) return;
    const beforeUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [edited]);

  useEffect(() => {
    if (!preview || conflict || operation) return;
    const controller = new AbortController();
    let refreshing = false;

    async function checkSavedRevision() {
      if (document.hidden || active.current || refreshing) return;
      refreshing = true;
      try {
        const latest = await request<ExerciseWorkspace>(url, { signal: controller.signal });
        if (!controller.signal.aborted && !active.current && latest.draft?.revision !== draft?.revision) {
          setConflict(true);
          setError("A newer version of this draft was saved to your account.");
        }
      } catch (reason) {
        if (!controller.signal.aborted && !await onSessionError(reason)) setError(messageOf(reason));
      } finally {
        refreshing = false;
      }
    }

    window.addEventListener("focus", checkSavedRevision);
    document.addEventListener("visibilitychange", checkSavedRevision);
    return () => {
      controller.abort();
      window.removeEventListener("focus", checkSavedRevision);
      document.removeEventListener("visibilitychange", checkSavedRevision);
    };
  }, [preview, conflict, operation, draft?.revision, onSessionError, url]);

  function edit(text: string, selected = diagnosis) {
    setManifest(text);
    setDiagnosis(selected);
    onDraftChange(text !== initialText || selected !== initialDiagnosis);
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

  useCourseDraftSave(edited && !operation && !overLimit && !conflict && !newerDraft && !staleTask
    ? async () => (await perform("save")) === true : null);

  async function perform(action: "save" | "check" | "compare" | "preview") {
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
      if (action === "preview") {
        if (!draft || !previewResultId || dirty || staleTask || conflict) return;
        const path = policyComparisonPath(previewResultId) + "/draft-preview?draft_revision=" + draft.revision;
        const result = await request<PolicyDraftPreview>(path, { signal });
        if (!signal.aborted) setPreview(result);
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
        if (submitted && action === "save") onSavedSubmission?.();
      }
      if (action === "check") {
        const result = await request<ExerciseResult>(url + "/check", {
          method: "POST", csrf, signal,
          body: { draft_revision: saved.revision, exercise_revision: exercise.revision,
            ...(policyPracticeSource ? { policy_practice_source: policyPracticeSource } : {}) },
        });
        if (!signal.aborted) (onChecked ?? onResult)(result.id);
      }
      return !signal.aborted;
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
    if (submitted && !keepMine) {
      onDraftChange(false);
      onSavedSubmission?.();
      return;
    }
    const theirManifest = comparison.draft?.manifest ?? comparison.case?.starter_manifest ?? "";
    const theirDiagnosis = comparison.draft?.diagnosis ?? "";
    const nextText = keepMine ? manifest : theirManifest;
    const nextDiagnosis = keepMine ? diagnosis : theirDiagnosis;
    setWorkspace(comparison);
    setManifest(nextText);
    setDiagnosis(nextDiagnosis);
    const comparisonText = submitted?.manifest ?? theirManifest;
    const comparisonDiagnosis = submitted ? submitted.case?.diagnosis ?? "" : theirDiagnosis;
    onDraftChange(nextText !== comparisonText || nextDiagnosis !== comparisonDiagnosis);
    setConflict(false);
    setComparison(null);
    setError("");
    editor.current?.focus();
  }

  return <>
    <div className="page-heading"><div><p className="eyebrow">{workspace.case ? "TROUBLESHOOTING CASE" : "CONFIGURATION EXERCISE"}</p><h1>{exercise.title}</h1>
      <p className="lead">{workspace.case ? "Investigate the ticket, choose a diagnosis and check your repaired Service against the saved snapshot." : "Save your YAML to resume later, or check it against the task requirements. The checker runs locally."}</p>
    </div><span className="badge">{workspace.case ? `Snapshot revision ${workspace.case.fixture_revision}` : `Exercise revision ${exercise.revision}`}</span></div>
    {submitted && <div className="notice submitted-draft-note">
      <strong>Draft from your saved check</strong>
      <p>{newerDraft && dirty
        ? "Your account has a different saved draft. Choose Replace saved draft to save this version."
        : "You’re editing the YAML and diagnosis from this check."}</p>
    </div>}
    <div className="exercise-layout">
      <section className="exercise-brief" aria-labelledby="exercise-task">
        {repairEvidence}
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
          <button className="button secondary" disabled={!!operation || overLimit || conflict || (!dirty && !staleTask)} onClick={() => void perform("save")}>{newerDraft ? "Replace saved draft" : "Save draft"}</button>
          {previewResultId && <button className="button secondary" disabled={!!operation || conflict || dirty || staleTask || !draft}
            onClick={() => void perform("preview")}>{operation === "preview" ? "Testing the saved draft…" : "Does my draft fix this connection?"}</button>}
          <button className="button primary" disabled={!!operation || overLimit || conflict || (newerDraft && dirty) || staleTask || !manifest.trim()} onClick={() => void perform("check")}>{previewResultId ? "Check full manifest" : "Check manifest"}</button>
        </div>
        {previewResultId && dirty && <p className="manifest-save-status">Save your edits to test this connection.</p>}
        {preview && <DraftPreviewEvidence preview={preview} stale={dirty || conflict || staleTask || draft?.revision !== preview.draft_revision} />}
        {workspace.case && latestMiss && (!submitted || latestMiss.id === submitted.id) && <CaseHint investigation={workspace.case} resultId={latestMiss.id}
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
  const workspace = useSavedRecord<ExerciseWorkspace>(url, onSessionError);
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

export function CheckedManifest({ exerciseId, resultId, csrf, onBack, onSubmittedDraft, onConnectionDraft, onOpenNote, onSessionError, hideBack = false, allowCaseActions = true }: {
  exerciseId: string; resultId: string; csrf: string; onBack: () => void; onSubmittedDraft?: () => void; onConnectionDraft?: () => void; onOpenNote?: (id: string) => void; onSessionError: SessionErrorHandler; hideBack?: boolean; allowCaseActions?: boolean;
}) {
  const { data, error, retry } = useSavedRecord<ExerciseResult>(`/exercise-results/${encodeURIComponent(resultId)}`, onSessionError);
  const [assistedResult, setAssistedResult] = useState<string | null>(null);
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
        {onConnectionDraft && canComparePolicy(data) && <PolicyComparisonPanel resultId={data.id} csrf={csrf}
          onSessionError={onSessionError} onDraft={onConnectionDraft} />}
        <section className="exercise-feedback" aria-labelledby="feedback-heading">
          <h2 id="feedback-heading">Requirement feedback</h2>
          <ul>{data.feedback.map((item) => <li key={item.id} data-testid={`feedback-${item.id}`}>
            <div><span className={`badge ${item.passed ? "teal" : "amber"}`}>{item.passed ? "Met" : "Needs attention"}</span><h3>{item.label}</h3></div>
            <p>{item.message}</p></li>)}</ul>
        </section>
        {onOpenNote && data.exercise_id === serviceCaseId && data.feedback.some((item) => item.id === "selector" && !item.passed) &&
          <MatchingNote resultId={data.id} csrf={csrf} onOpenNote={onOpenNote} onSessionError={onSessionError} />}
        {onSubmittedDraft && onOpenNote && data.exercise_id === serviceCaseId && data.exercise_revision === 1 && data.grader_revision === 1 &&
          data.feedback.some((item) => !item.passed) && <ResultExplanation result={data} csrf={csrf} onOpenNote={onOpenNote} onDraft={onSubmittedDraft} onExplained={() => setAssistedResult(data.id)} onSessionError={onSessionError} />}
        {data.case && allowCaseActions && assistedResult !== data.id && data.score < data.total && <LatestMissHint result={data} csrf={csrf} onSessionError={onSessionError} />}
        {data.case && allowCaseActions && <button className="button secondary case-back" onClick={onBack}>{data.score < data.total ? "Reopen case draft" : "Return to case"}</button>}
        <details className="submitted-manifest"><summary>Submitted YAML and task</summary><p>{data.instructions}</p><pre>{data.manifest}</pre></details>
      </section>}
  </>;
}
