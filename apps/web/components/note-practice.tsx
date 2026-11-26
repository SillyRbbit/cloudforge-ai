import { useCourseDraftSave } from "../lib/course-switch";
import { useEffect, useRef, useState } from "react";
import { request } from "../lib/api";
import type { NotePractice, NoteRepairHandoff } from "../lib/types";
import { useSavedRecord } from "../lib/use-saved-record";
import { useNoteMutation } from "./notes";

import { FocusedComparison, PredictionAction, PredictionRepair } from "./prediction-handoff";

export type NotePracticeRoute = { notePracticeId: string; resultId: string | null; destination?: { podId: string } | { repair: true } };
type Props = {
  route: NotePracticeRoute;
  csrf: string;
  onSessionError: (error: unknown) => Promise<boolean>;
  onOpen: (practiceId: string, resultId?: string | null, destination?: NotePracticeRoute["destination"]) => void;
  onNote: (noteId: string) => void;
  onOriginal: (resultId: string) => void;
  onDirty: (dirty: boolean) => void;
};
type Prediction = Pick<NotePractice, "selected_pod_ids" | "no_pods_match">;
type SavedPrediction = NotePractice["results"][number];

const outcomeText = {
  incorrect: "Incorrect prediction",
  fresh_first: "Correct first prediction",
  retry: "Correct on retry",
  repeat: "Correct on repeat practice",
} satisfies Record<SavedPrediction["outcome"], string>;

function LabelPairs({ labels }: { labels: Record<string, string> }) {
  return <span className="pod-labels">{Object.entries(labels).map(([key, value]) =>
    <code key={key}>{key}={value || '""'}</code>)}</span>;
}

export function NotePracticePanel(props: Props) {
  const path = `/note-practices/${encodeURIComponent(props.route.notePracticeId)}`;
  const { data, error, retry } = useSavedRecord<NotePractice>(path, props.onSessionError);
  const resultId = props.route.resultId;
  const result = data?.results.find(item => item.id === resultId);
  const destination = props.route.destination;
  const focusedId = destination && "podId" in destination && result?.feedback.some(pod => pod.pod_id === destination.podId)
    ? destination.podId : undefined;
  const handoffPath = `${path}/results/${encodeURIComponent(resultId ?? "")}/handoff`;
  function apply(handoff: NoteRepairHandoff) {
    if (handoff.action === "retry_prediction" && handoff.focus) props.onOpen(handoff.practice_id, handoff.prediction_id, { podId: handoff.focus.pod_id });
    if (handoff.action === "repair_selector") props.onOpen(handoff.practice_id, handoff.prediction_id, { repair: true });
    if (handoff.action === "view_resolution" && handoff.service_result_id) props.onOriginal(handoff.service_result_id);
  }
  if (result && destination && "repair" in destination) {
    return <PredictionRepair path={handoffPath} onAction={apply} onSessionError={props.onSessionError} csrf={props.csrf}
      onBack={() => props.onOpen(props.route.notePracticeId, result.id)} onDirty={props.onDirty} onResult={props.onOriginal} />;
  }
  return <section className="my-notes note-practice">
    {data && <button className="text-button back-link" onClick={() => props.onNote(data.note_id)}><span aria-hidden="true">← </span>Open source note</button>}
    <div className="page-heading"><h1>{resultId ? "Prediction result" : "Practice this note"}</h1></div>
    {!data ? error
      ? <div className="notice error" role="alert"><p>{error}</p><button className="text-button" onClick={retry}>Try again</button></div>
      : <p role="status">Loading Pod practice…</p>
      : resultId ? result
        ? <PredictionResult practice={data} result={result} onOpen={props.onOpen}
            focusPodId={focusedId}
            comparison={focusedId && <FocusedComparison path={handoffPath} podId={focusedId} onSessionError={props.onSessionError} />}
            action={!focusedId && <PredictionAction path={handoffPath} onAction={apply} onSessionError={props.onSessionError} />} />
        : <p className="notice error" role="alert">This prediction result is unavailable for this exercise.</p>
      : <PredictionEditor {...props} initial={data} path={path} reload={retry} />}
    {data && <button className="text-button" onClick={() => props.onOriginal(data.source_result_id)}>Open original result</button>}
  </section>;
}

function ServiceSelector({ fixture }: { fixture: NotePractice["fixture"] }) {
  return <section aria-label="Service selector" className="practice-selector">
    <h2>Service selector</h2>
    <p><strong>{fixture.service_name}</strong> · Namespace <code>{fixture.namespace}</code></p>
    <LabelPairs labels={fixture.selector} />
    <small>Snapshot revision {fixture.revision}</small>
  </section>;
}

function PredictionEditor({ initial, path, csrf, reload, onOpen, onDirty, onSessionError }: Props & {
  initial: NotePractice; path: string; reload: () => void;
}) {
  const [practice, setPractice] = useState(initial);
  const [unsaved, setUnsaved] = useState<Prediction | null>(null);
  const [status, setStatus] = useState("");
  const mutation = useNoteMutation(onSessionError);
  const prediction = unsaved ?? practice;
  const { fixture } = practice;
  const answered = prediction.no_pods_match || prediction.selected_pod_ids.length > 0;

  useEffect(() => {
    if (!unsaved) return;
    onDirty(true);
    function warn(event: BeforeUnloadEvent) { event.preventDefault(); event.returnValue = ""; }
    window.addEventListener("beforeunload", warn);
    return () => { window.removeEventListener("beforeunload", warn); onDirty(false); };
  }, [unsaved, onDirty]);

  useCourseDraftSave(unsaved && !mutation.pending && !mutation.conflict ? () => save(unsaved) : null);

  function save(next: Prediction) {
    setUnsaved(next);
    setStatus("Saving prediction…");
    return mutation.run(async signal => {
      const saved = await request<NotePractice>(path + "/draft", {
        method: "PUT", csrf, signal, body: { ...next, revision: practice.revision },
      });
      if (!signal.aborted) {
        setPractice(saved);
        setUnsaved(null);
        setStatus("Prediction saved.");
      }
    });
  }

  function togglePod(id: string) {
    const selected = prediction.selected_pod_ids;
    save({ selected_pod_ids: selected.includes(id) ? selected.filter(item => item !== id) : [...selected, id], no_pods_match: false });
  }

  function check() {
    if (!answered || unsaved) return;
    void mutation.run(async signal => {
      const checked = await request<NotePractice>(path + "/checks", { method: "POST", csrf, signal, body: {
        revision: practice.revision, no_pods_match: practice.no_pods_match, selected_pod_ids: practice.selected_pod_ids,
      } });
      if (!signal.aborted) {
        const submission = checked.results.find(result => result.submitted_revision === practice.revision);
        if (!submission) throw new Error("The saved check could not be identified. Reopen this practice to see its results.");
        setPractice(checked);
        onOpen(checked.id, submission.id);
      }
    });
  }

  return <>
    <ServiceSelector fixture={fixture} />
    <form onSubmit={event => { event.preventDefault(); check(); }}>
      <fieldset className="pod-snapshot" disabled={mutation.pending || mutation.conflict}>
        <legend>Pod snapshot</legend>
        <p>Choose every Pod the Service selects, or choose “No Pods match.” Your choices save as you go.</p>
        {fixture.pods.map(pod => <label key={pod.id} className="practice-pod">
          <input type="checkbox" aria-label={pod.name} checked={prediction.selected_pod_ids.includes(pod.id)}
            aria-describedby={`pod-details-${pod.id}`} onChange={() => togglePod(pod.id)} />
          <span><strong>{pod.name}</strong><span id={`pod-details-${pod.id}`} className="pod-details">
            <small>Namespace <code>{pod.namespace}</code></small><LabelPairs labels={pod.labels} />
          </span></span>
        </label>)}
        <label className="practice-pod">
          <input type="checkbox" checked={prediction.no_pods_match}
            onChange={() => save({ selected_pod_ids: [], no_pods_match: !prediction.no_pods_match })} />
          <strong>No Pods match</strong>
        </label>
      </fieldset>
      <div className="button-row">
        <button className="button primary" disabled={!answered || !!unsaved || mutation.pending || mutation.conflict} type="submit">Check prediction</button>
        <span className="save-status" role="status">{mutation.error ? "" : status}</span>
      </div>
    </form>
    {mutation.error && <div className="notice error" role="alert"><p>{mutation.error}</p>
      {mutation.conflict ? <button className="text-button" onClick={reload}>Reload saved prediction</button>
        : unsaved && <button className="text-button" onClick={() => save(unsaved)}>Retry saving prediction</button>}
    </div>}
    {practice.results.length > 0 && <section className="note-practice-history">
      <h2>Previous predictions</h2>
      <ol reversed>{practice.results.map(result => <li key={result.id}>
        <button className="text-button" data-testid={`note-practice-result-${result.id}`} onClick={() => onOpen(practice.id, result.id)}>
          {outcomeText[result.outcome]} · {new Date(result.checked_at).toLocaleString()}
        </button>
      </li>)}</ol>
    </section>}
  </>;
}

function PredictionResult({ practice, result, onOpen, focusPodId, comparison, action }: {
  practice: NotePractice; result: SavedPrediction; onOpen: Props["onOpen"]; focusPodId?: string;
  comparison: React.ReactNode; action: React.ReactNode;
}) {
  const focusedRow = useRef<HTMLLIElement>(null);
  useEffect(() => { if (focusPodId) focusedRow.current?.focus(); }, [focusPodId, result.id]);
  const podNames = practice.fixture.pods.filter(pod => result.selected_pod_ids.includes(pod.id)).map(pod => pod.name);
  const errors = result.feedback;
  return <>
    <h2>{outcomeText[result.outcome]}</h2>
    <p>Your prediction · <strong>{result.no_pods_match ? "No Pods match" : podNames.join(", ")}</strong></p>
    {result.outcome === "fresh_first" && <p>You selected the exact set of Pods on your first check of this new snapshot.</p>}
    {action}
    <ServiceSelector fixture={practice.fixture} />
    <details className="practice-result-snapshot"><summary>View Pod snapshot</summary>
      <ul>{practice.fixture.pods.map(pod => <li key={pod.id}>
        <strong>{pod.name}</strong> · Namespace <code>{pod.namespace}</code><LabelPairs labels={pod.labels} />
      </li>)}</ul>
    </details>
    {errors.length > 0 && <section aria-label="Pod feedback">
      <h2>Compare your prediction</h2>
      <ul className="pod-feedback">{errors.map(pod => <li key={pod.pod_id} data-testid={`note-practice-feedback-${pod.pod_id}`}
        ref={focusPodId === pod.pod_id ? focusedRow : undefined} tabIndex={focusPodId === pod.pod_id ? -1 : undefined}>
        <h3>{pod.name} · {pod.selected ? "Extra Pod" : "Missed Pod"}</h3>
        <small>Namespace <code>{pod.namespace}</code></small>
        <p>{pod.explanation}</p>
        {focusPodId === pod.pod_id && <>{comparison}
          <button className="text-button" onClick={() => onOpen(practice.id)}>Retry prediction</button>
        </>}
      </li>)}</ul>
    </section>}
    {!focusPodId && <p><button className="button secondary" onClick={() => onOpen(practice.id)}>{result.correct ? "Practice again" : "Try again"}</button></p>}
  </>;
}
