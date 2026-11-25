import { useEffect, useState } from "react";
import { request } from "../lib/api";
import type { ExerciseResult, NoteRepairHandoff } from "../lib/types";
import { useSavedRecord } from "../lib/use-saved-record";
import { useNoteMutation } from "./notes";
import { ExerciseEditor } from "./exercise";

type SessionErrorHandler = (error: unknown) => Promise<boolean>;
type HandoffProps = {
  path: string;
  onSessionError: SessionErrorHandler;
  onAction: (handoff: NoteRepairHandoff) => void;
};

const actionLabels = {
  retry_prediction: "Review Pod comparison",
  repair_selector: "Open current Service draft",
  view_resolution: "Open resolving result",
} satisfies Record<NoteRepairHandoff["action"], string>;

function LoadError({ error, retry }: { error: string; retry: () => void }) {
  return error ? <div className="notice error" role="alert"><p>{error}</p>
    <button className="text-button" onClick={retry}>Retry loading recommendation</button></div>
    : <p role="status">Checking your saved evidence…</p>;
}

export function FocusedComparison({ path, podId, onSessionError }: Pick<HandoffProps, "path" | "onSessionError"> & { podId: string }) {
  const { data, error, retry } = useSavedRecord<NoteRepairHandoff>(path, onSessionError);
  if (!data) return <LoadError error={error} retry={retry} />;
  return data.focus?.pod_id === podId ? <p><strong>{data.reason}</strong></p> : null;
}

export function PredictionAction({ path, onSessionError, onAction }: HandoffProps) {
  const record = useSavedRecord<NoteRepairHandoff>(path, onSessionError);
  const [changed, setChanged] = useState<NoteRepairHandoff | null>(null);
  const action = changed ?? record.data;
  const mutation = useNoteMutation(onSessionError);
  const { retry } = record;

  useEffect(() => {
    function refresh() {
      if (document.visibilityState !== "visible") return;
      setChanged(null);
      retry();
    }
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [retry]);

  async function follow(signal: AbortSignal) {
    const latest = await request<NoteRepairHandoff>(path, { signal });
    if (signal.aborted) return;
    if (action?.action !== latest.action || action.service_result_id !== latest.service_result_id) {
      setChanged(latest);
      return;
    }
    onAction(latest);
  }

  return <section className="prediction-handoff" aria-label="Apply this prediction to my repair">
    <h2>Apply this prediction to my repair</h2>
    {action ? <>
      {changed && <p role="status">Your saved Service evidence changed.</p>}
      <p>{action.reason}</p>
      <button data-testid="prediction-next-action" className="button primary" disabled={mutation.pending}
        onClick={() => void mutation.run(follow)}>{actionLabels[action.action]}</button>
    </> : <LoadError error={record.error} retry={retry} />}
    {mutation.error && <p className="notice error" role="alert">{mutation.error}</p>}
  </section>;
}

function OriginalSelectorMiss({ resultId, onSessionError, onResult }: {
  resultId: string; onSessionError: SessionErrorHandler; onResult: (id: string) => void;
}) {
  const { data, error, retry } = useSavedRecord<ExerciseResult>(`/exercise-results/${encodeURIComponent(resultId)}`, onSessionError);
  const finding = data?.feedback.find(item => item.id === "selector" && !item.passed);
  return <section className="original-selector-miss" aria-label="Original selector miss">
    <h2>Original selector miss</h2>
    {data ? <>
      <p>{data.score} / {data.total} requirements met · {data.label}</p>
      {finding && <p>{finding.message}</p>}
      <details><summary>View originally submitted YAML</summary><pre>{data.manifest}</pre></details>
      <button className="text-button" onClick={() => onResult(resultId)}>Open original result</button>
    </> : <LoadError error={error} retry={retry} />}
  </section>;
}

export function PredictionRepair({ path, csrf, onSessionError, onAction, onResult, onBack, onDirty }: HandoffProps & {
  csrf: string; onBack: () => void; onResult: (resultId: string) => void; onDirty: (dirty: boolean) => void;
}) {
  const { data, error, retry } = useSavedRecord<NoteRepairHandoff>(path, onSessionError);
  if (!data) return <LoadError error={error} retry={retry} />;
  if (data.action !== "repair_selector") return <section>
    <button className="text-button back-link" onClick={onBack}>← Back to prediction</button>
    <h1>Saved prediction</h1>
    <PredictionAction path={path} onSessionError={onSessionError}
      onAction={next => next.action === "repair_selector" ? retry() : onAction(next)} />
  </section>;
  return <ExerciseEditor exerciseId={data.exercise_id} csrf={csrf} onSessionError={onSessionError}
    onResult={onResult} onMap={onBack} backLabel="Back to prediction" onDraftChange={onDirty}
    repairEvidence={<OriginalSelectorMiss resultId={data.source_result_id} onResult={onResult} onSessionError={onSessionError} />} />;
}
