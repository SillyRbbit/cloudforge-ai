import { useCourseDraftSave } from "../lib/course-switch";
import { useEffect, useState } from "react";
import { request } from "../lib/api";
import type { OverlayView } from "../lib/types";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";

export const overlayTitle = "Predict and check my Kustomize overlay";
export const overlayLessonId = "cka-package-components";
export type OverlayRoute = { overlayId: string; resultId: string | null };
type Props = {
  route: OverlayRoute;
  csrf: string;
  onOpen: (route: OverlayRoute) => void;
  onLesson: () => void;
  onDirty: (dirty: boolean) => void;
  onSessionError: (error: unknown) => Promise<boolean>;
};
type Prediction = OverlayView["prediction"];
type RenderResult = OverlayView["results"][number];
type RenderFields = RenderResult["evidence"]["summary"];

const outcomeText: Record<RenderResult["outcome"], string> = {
  miss: "Prediction missed",
  first_unassisted: "First unassisted success",
  retry: "Correct retry",
  hinted_retry: "Correct retry after a hint",
  repeat: "Repeat practice",
};

const configMapOptions = {
  generated: "Generated name with a content suffix",
  literal: "Literal name from the generator",
};

function changeLabel(value: boolean | null | undefined) {
  if (value == null) return "Unanswered";
  return value ? "Changes" : "Stays the same";
}

export function OverlayPanel(props: Props) {
  const path = `/overlay/runs/${encodeURIComponent(props.route.overlayId)}`;
  const { data, error, retry } = useSavedRecord<OverlayView>(path, props.onSessionError);
  return <section className="overlay-exercise">
    <button className="text-button back-link" onClick={props.onLesson}>← Back to packaged components lesson</button>
    <header className="page-heading"><div>
      <p className="eyebrow">CLUSTER ADMINISTRATION / LOCAL RENDER</p>
      <h1>{overlayTitle}</h1>
    </div></header>
    {data ? <OverlayWorkspace initial={data} path={path} reload={retry} {...props} />
      : error ? <div className="notice error" role="alert"><p>{error}</p>
        <button className="text-button" onClick={retry}>Try again</button></div>
        : <p role="status">Opening your saved overlay exercise…</p>}
  </section>;
}

function OverlayWorkspace({ initial, path, reload, route, csrf, onOpen, onDirty, onSessionError }: Props & {
  initial: OverlayView; path: string; reload: () => void;
}) {
  const [run, setRun] = useState(initial);
  const [edits, setEdits] = useState<Prediction | null>(null);
  const [status, setStatus] = useState("");
  const mutation = useSavedMutation(onSessionError);
  const prediction = edits ?? run.prediction;
  const followup = run.variant === "detail";
  const result = run.results.find(item => item.id === route.resultId);
  const latest = run.results.at(-1);
  const answered = followup ? prediction.name_changes != null && prediction.reference_changes != null
    : prediction.replicas != null && !!prediction.config_map && !!prediction.key?.trim();

  useEffect(() => {
    if (!edits) return;
    onDirty(true);
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => { window.removeEventListener("beforeunload", warn); onDirty(false); };
  }, [edits, onDirty]);

  function edit(changes: Partial<Prediction>) {
    setStatus("");
    setEdits({ ...prediction, ...changes });
  }

  useCourseDraftSave(edits && !mutation.pending && !mutation.conflict ? () => save(false) : null);

  function save(check: boolean) {
    return mutation.run(async signal => {
      // An unchanged, already-checked draft begins a deliberate retry. Checking an
      // outstanding saved draft reuses its revision if a previous response was lost.
      const needsSave = edits !== null || latest?.draft_revision === run.revision;
      const saved = needsSave ? await request<OverlayView>(path + "/draft", {
        method: "PUT", body: { revision: run.revision, prediction }, csrf, signal,
      }) : run;
      if (signal.aborted) return;
      setRun(saved);
      setEdits(null);
      onDirty(false);
      setStatus("Prediction saved.");
      if (!check) return;
      const checked = await request<OverlayView>(path + "/check", {
        method: "POST", body: { revision: saved.revision }, csrf, signal,
      });
      const checkedResult = checked.results.at(-1);
      if (!signal.aborted && checkedResult) onOpen({ overlayId: run.id, resultId: checkedResult.id });
    });
  }

  function showHint(id: string) {
    void mutation.run(async signal => {
      const updated = await request<OverlayView>(path + "/hint", {
        method: "POST", body: { result_id: id }, csrf, signal,
      });
      if (!signal.aborted) setRun(updated);
    });
  }

  function openFollowup() {
    void mutation.run(async signal => {
      const next = await request<OverlayView>("/overlay/runs", {
        method: "POST", body: { variant: "detail" }, csrf, signal,
      });
      if (!signal.aborted) onOpen({ overlayId: next.id, resultId: null });
    });
  }

  return <>
    <div className="overlay-intro">
      <h2>{followup ? "Follow-up · Change MODE to detail" : "Render the reporting overlay"}</h2>
      <p>{followup
        ? "Predict how changing MODE from summary to detail affects the generated ConfigMap name and the API container’s REPORT_MODE reference."
        : "Use the fixture files to predict the Deployment’s replica count and how its api container finds REPORT_MODE."}</p>
      <p className="small-note">Fixture revision {run.fixture_revision} · Checking runs <code>kubectl kustomize</code> locally.</p>
    </div>
    {route.resultId ? result ? <>
      <section className="overlay-card" aria-labelledby="checked-overlay-title">
        <span className="badge teal">{result.label}</span>
        <h2 id="checked-overlay-title">{outcomeText[result.outcome]}</h2>
        <PredictionSummary prediction={result.prediction} followup={followup} />
        <p>{result.observation}</p>
        {result.hint && <aside className="overlay-hint"><h3>Targeted hint</h3><p>{result.hint}</p></aside>}
        <div className="button-row">
          {!result.passed && !result.hint && result.id === latest?.id &&
            <button className="button secondary" disabled={mutation.pending} onClick={() => showHint(result.id)}>Show targeted hint</button>}
          <button className="button secondary" disabled={mutation.pending} onClick={() => onOpen({ overlayId: run.id, resultId: null })}>
            {result.passed ? "Open saved prediction" : "Retry prediction"}
          </button>
          {!followup && run.detail_unlocked && <button className="button primary" disabled={mutation.pending} onClick={openFollowup}>Open follow-up</button>}
        </div>
      </section>
      <section className="overlay-card" aria-label="Rendered evidence">
        <h2>Rendered evidence</h2>
        <p className="small-note">Fixture revision {result.fixture_revision} · kubectl {result.evidence.kubectl_version} · Kustomize {result.evidence.kustomize_version}</p>
        <Evidence fields={result.evidence.summary} title="Summary render" />
        {result.evidence.detail && <Evidence fields={result.evidence.detail} title="Detail render" />}
      </section>
    </> : <div className="notice error" role="alert"><p>This saved check is unavailable in this exercise.</p>
      <button className="text-button" onClick={() => onOpen({ overlayId: run.id, resultId: null })}>Open saved prediction</button></div>
    : <>
      <section className="overlay-card" aria-label="Fixture files">
        <h2>Fixture files</h2>
        {run.inputs.map(file => <details key={file.path}><summary>{file.path}</summary><pre><code>{file.content}</code></pre></details>)}
      </section>
      <form className="overlay-card" onSubmit={event => { event.preventDefault(); save(true); }}>
        <h2>Your prediction</h2>
        <fieldset disabled={mutation.pending}><legend className="sr-only">Prediction fields</legend>
          {followup ? <>
            <ChangePrediction label="Generated ConfigMap name" value={prediction.name_changes} onChange={value => edit({name_changes: value})} />
            <ChangePrediction label="REPORT_MODE reference" value={prediction.reference_changes} onChange={value => edit({reference_changes: value})} />
          </> : <>
            <label>Replica count<input type="number" inputMode="numeric" min="0" max="1000" step="1" value={prediction.replicas ?? ""}
              onChange={event => edit({replicas: Number.isInteger(event.target.valueAsNumber) ? event.target.valueAsNumber : null})} /></label>
            <label>ConfigMap source<select value={prediction.config_map ?? ""} onChange={event => edit({config_map: event.target.value as Prediction["config_map"] || null})}>
              <option value="">Choose a name</option>
              {Object.entries(configMapOptions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>
            <label>ConfigMap key<input maxLength={253} value={prediction.key ?? ""} autoCapitalize="off" spellCheck={false}
              onChange={event => edit({key: event.target.value || null})} /></label>
          </>}
        </fieldset>
        <div className="button-row">
          <button className="button secondary" type="button" disabled={mutation.pending || !edits} onClick={() => save(false)}>Save prediction</button>
          <button className="button primary" type="submit" disabled={mutation.pending || !answered}>Check prediction</button>
        </div>
        <p className="small-note" role="status">{mutation.pending ? "Saving and checking your request…" : status || (edits ? "You have unsaved changes." : "")}</p>
      </form>
      {!followup && run.detail_unlocked && <button className="button secondary" disabled={mutation.pending} onClick={openFollowup}>Open follow-up</button>}
    </>}
    {mutation.error && <div className="notice error" role="alert"><p>{mutation.error}</p>
      {mutation.conflict && <button className="text-button" onClick={() => {
        if (!edits || window.confirm("Replace your unsaved prediction with the latest saved version?")) reload();
      }}>Reload saved prediction</button>}</div>}
    {run.results.length > 0 && <section className="overlay-history" aria-label="Saved checks"><h2>Saved checks</h2>
      <ol>{run.results.map((item, index) => <li key={item.id}><span>{outcomeText[item.outcome]}</span>
        {item.id === route.resultId ? <small>Viewing check {index + 1}</small>
          : <button className="text-button" disabled={mutation.pending} onClick={() => onOpen({ overlayId: run.id, resultId: item.id })}>Open check {index + 1}</button>}
      </li>)}</ol>
    </section>}
  </>;
}

function ChangePrediction({ label, value, onChange }: {
  label: string; value: boolean | null | undefined; onChange: (value: boolean | null) => void;
}) {
  return <label>{label}<select value={value == null ? "" : value ? "change" : "same"} onChange={event => {
    onChange(event.target.value === "" ? null : event.target.value === "change");
  }}>
    <option value="">Choose a prediction</option><option value="change">Changes</option><option value="same">Stays the same</option>
  </select></label>;
}

function PredictionSummary({ prediction, followup }: {prediction: Prediction; followup: boolean}) {
  return <div><h3>Your submitted prediction</h3>
    {followup ? <dl><dt>Generated ConfigMap name</dt><dd>{changeLabel(prediction.name_changes)}</dd>
      <dt>REPORT_MODE reference</dt><dd>{changeLabel(prediction.reference_changes)}</dd></dl>
      : <dl><dt>Replica count</dt><dd>{prediction.replicas}</dd><dt>ConfigMap source</dt>
        <dd>{prediction.config_map && configMapOptions[prediction.config_map]}</dd><dt>ConfigMap key</dt><dd><code>{prediction.key}</code></dd></dl>}
  </div>;
}

function Evidence({ fields, title }: { fields: RenderFields; title: string }) {
  return <article className="overlay-evidence"><h3>{title}</h3>
    <dl><dt>Namespace</dt><dd>{fields.namespace}</dd><dt>Deployment replicas</dt><dd>{fields.replicas}</dd>
      <dt>ConfigMap name</dt><dd><code>{fields.config_map}</code></dd><dt>REPORT_MODE reference</dt>
      <dd><code>{fields.reference_name}</code> → key <code>{fields.key}</code></dd>
      <dt>ConfigMap value</dt><dd><code>{fields.value}</code></dd></dl>
    <details><summary>Rendered YAML</summary><pre><code>{fields.manifest_yaml}</code></pre></details>
  </article>;
}
