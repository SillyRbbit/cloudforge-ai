import { useState } from "react";
import { request } from "../lib/api";
import type { LiveLabRun } from "../lib/types";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";

export const liveLabEntry = "Open live Kubernetes lab";
export const liveLabLessonIds = ["cka-service-selectors", "cka-application-configuration", "cka-network-policy"];
export type LiveLabRoute = { labId: string; eventId: string | null };
type OpenLab = (route: LiveLabRoute | null) => void;
type SessionError = (error: unknown) => Promise<boolean>;
type LabEvent = LiveLabRun["events"][number];
type Stage = NonNullable<LiveLabRun["next_stage"]>;
type RunList = { runs: LiveLabRun[] };

const stages: Record<Stage, { name: string; instruction: string }> = {
  preflight: {name: "Check the cluster and namespace", instruction: "Verify the approved context, empty training namespace, preloaded image, cluster DNS and a working policy witness before deploying."},
  deploy: {name: "Deploy the reporting workload", instruction: "Create the fixture’s ConfigMap, two-replica API Deployment, Service, client, worker and ingress policy in the training namespace."},
  baseline: {name: "Observe the working Service", instruction: "Count the ready API targets and check the endpoint port. The reporting client should read summary while the worker resolves the Service and fails to connect."},
  fault: {name: "Observe a routing fault", instruction: "Introduce the fixture’s Service fault. Inspect which Pods are still ready and what happened to the endpoints and the reporting client."},
  diagnose: {name: "Diagnose the outage", instruction: "Use the recorded working path and fault observation to identify why the reporting client lost access."},
  repair: {name: "Repair the Service", instruction: "Apply the repair to this run’s Service and inspect the selector recorded by the runner."},
  recovery: {name: "Prove that access recovered", instruction: "Check the two ready API endpoints, the reporting client’s response and the worker’s denied connection again."},
  cleanup: {name: "Verify cleanup", instruction: "Remove the objects owned by this run and confirm the dedicated namespace is retained."},
};

const choices = {
  selector_mismatch: "Service selector mismatch",
  port_mismatch: "Service port mismatch",
  policy_exclusion: "Ingress policy exclusion",
};
type Choice = keyof typeof choices;

const fieldLabels: Record<string, string> = {
  context: "Cluster context", api_endpoint: "API endpoint", cluster_uid: "Cluster UID",
  namespace_uid: "Training namespace UID", server_version: "Kubernetes server version",
  nodes_ready: "Ready nodes", image_preloaded: "Image available on candidate nodes",
  policy_enforcing: "Policy witness enforced ingress", dns_ready: "Cluster DNS working",
  namespace_empty: "Training namespace empty", resource_count: "Lab objects",
  api_ready: "Ready API replicas", client_ready: "Client ready", worker_ready: "Worker ready",
  ready_endpoints: "Ready endpoints", ready_targets: "Ready target Pods",
  api_targets_only: "Every target is an API Pod", endpoint_port: "Endpoint port",
  client_response: "Reporting client response", worker_dns_ok: "Worker resolved the Service",
  worker_transport_denied: "Worker connection denied", selector: "Service selector",
  client_blocked: "Reporting client connection failed", owned_objects_remaining: "Run-owned objects remaining",
  namespace_retained: "Training namespace retained",
};

const blockedReasons: Record<string, string> = {
  prerequisites: "A required cluster prerequisite is missing. Check the approved context, namespace, preloaded image and witness environment.",
  identity: "The approval or cluster identity did not match this run. Check the context, API endpoint and namespace identity.",
  unavailable: "The local runner could not observe the cluster. Check that kubectl and the approved context are available.",
  observation: "The observed values did not satisfy this step. Check the runner’s findings and retry the same step.",
  ownership: "A resource did not match this run’s ownership. Inspect the named resources in the approved namespace.",
};

function eventLabel(event: LabEvent) {
  if (event.status === "answered") return "Learner diagnosis";
  return event.status === "blocked" ? "Blocked check" : "Live cluster evidence";
}

function runStatus(run: LiveLabRun) {
  if (run.status === "passed") return "Passed";
  if (run.status === "abandoned") return "Closed after early cleanup";
  return run.events.at(-1)?.status === "blocked" ? "Blocked · resumable" : "In progress";
}

function when(iso: string) {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function ReadError({ message, retry }: {message: string; retry: () => void}) {
  return <div role="alert" className="notice error"><p>{message}</p>
    <button className="text-button" onClick={retry}>Try again</button></div>;
}

function Runs({ runs, onOpen }: {runs: LiveLabRun[]; onOpen: OpenLab}) {
  return <ul className="live-lab-runs">{runs.map(run => {
    const latest = run.events.at(-1);
    return <li key={run.id}>
      <div><strong>{runStatus(run)}</strong><p>Run <code>{run.id.slice(0, 8)}</code> · {when(run.created_at)} · Fixture revision {run.fixture_revision}</p></div>
      <div className="button-row"><button className="button secondary" onClick={() => onOpen({labId: run.id, eventId: null})}>
        {run.status === "active" ? "Resume live lab" : "Open saved run"}
      </button>
      {latest && <button className="text-button" onClick={() => onOpen({labId: run.id, eventId: latest.id})}>Open latest record</button>}</div>
    </li>;
  })}</ul>;
}

export function LiveLabHistory({ onOpen, onSessionError }: {onOpen: OpenLab; onSessionError: SessionError}) {
  const list = useSavedRecord<RunList>("/live-lab/runs", onSessionError);
  return <section className="live-lab-card" aria-label="Live Kubernetes lab history">
    <h2>Live Kubernetes lab history</h2>
    {list.data ? list.data.runs.length ? <Runs runs={list.data.runs} onOpen={onOpen} />
      : <p>Your runs and their recorded observations will appear here.</p>
      : list.error ? <ReadError message={list.error} retry={list.retry} /> : <p role="status">Opening saved lab runs…</p>}
    <button className="text-button" onClick={() => onOpen(null)}>{liveLabEntry}</button>
  </section>;
}

export function LiveLabPanel({ route, csrf, onOpen, onCourse, onSessionError }: {
  route: LiveLabRoute | null; csrf: string; onOpen: OpenLab; onCourse: () => void; onSessionError: SessionError;
}) {
  return <div className="live-lab">
    <button className="text-button back-link" onClick={onCourse}>← Back to CKA course</button>
    <header className="page-heading"><div><h1>Live workload and network repair</h1>
      <p className="lead">Restore the reporting client’s path to its API and prove the worker is still excluded.</p></div></header>
    {route ? <SavedLab route={route} csrf={csrf} onOpen={onOpen} onSessionError={onSessionError} />
      : <LabList csrf={csrf} onOpen={onOpen} onSessionError={onSessionError} />}
  </div>;
}

function LabList({ csrf, onOpen, onSessionError }: {csrf: string; onOpen: OpenLab; onSessionError: SessionError}) {
  const list = useSavedRecord<RunList>("/live-lab/runs", onSessionError);
  const mutation = useSavedMutation(onSessionError);
  const runs = list.data?.runs;
  const unfinished = runs?.find(run => run.status === "active");
  function start() {
    void mutation.run(async signal => {
      const run = await request<LiveLabRun>("/live-lab/runs", {
        method: "POST", csrf, signal, body: runs?.length ? { previous_run_id: runs[0].id } : {},
      });
      if (!signal.aborted) onOpen({labId: run.id, eventId: null});
    });
  }
  return <>
    <section className="live-lab-card">
      {unfinished ? <>
        <h2>Continue your live lab</h2>
        <p>Started {when(unfinished.created_at)}. {unfinished.next_stage && <>Next step · {stepName(unfinished)}</>}</p>
        <button className="button primary" onClick={() => onOpen({labId: unfinished.id, eventId: null})}>Resume live lab</button>
      </> : <>
        <h2>Before you start</h2>
        <p>Use a terminal configured for the approved disposable cluster. Each new run gets its own training namespace and saved observations.</p>
        {runs && <button className="button primary" disabled={mutation.pending} onClick={start}>{runs.length ? "Start another live lab" : "Start live lab"}</button>}
      </>}
      {mutation.error && <p className="notice error" role="alert">{mutation.error}</p>}
    </section>
    <section className="live-lab-card"><h2>Previous lab runs</h2>
      {runs ? runs.some(run => run.status !== "active")
        ? <Runs runs={runs.filter(run => run.status !== "active")} onOpen={onOpen} />
        : <p>Completed and closed runs will appear here.</p>
        : list.error ? <ReadError message={list.error} retry={list.retry} /> : <p role="status">Opening saved lab runs…</p>}
    </section>
  </>;
}

function SavedLab({ route, csrf, onOpen, onSessionError }: {
  route: LiveLabRoute; csrf: string; onOpen: OpenLab; onSessionError: SessionError;
}) {
  const path = `/live-lab/runs/${encodeURIComponent(route.labId)}`;
  const saved = useSavedRecord<LiveLabRun>(path, onSessionError);
  if (!saved.data) return saved.error ? <ReadError message={saved.error} retry={saved.retry} /> : <p role="status">Opening saved lab run…</p>;
  const run = saved.data;
  if (route.eventId) {
    const event = run.events.find(item => item.id === route.eventId);
    return <><button className="text-button" onClick={() => onOpen({labId: run.id, eventId: null})}>← Back to saved run</button>
      {event ? <EventRecord event={event} /> : <p className="notice error" role="alert">This record is unavailable in this run.</p>}</>;
  }
  return <RunSteps key={run.id} initial={run} path={path} csrf={csrf} onOpen={onOpen}
    onSessionError={onSessionError} refresh={saved.retry} />;
}

function needsPreparation(run: LiveLabRun) {
  return run.next_stage === "preflight" && run.preparation_status === "needed";
}

function stepName(run: LiveLabRun) {
  return needsPreparation(run) ? "Prepare this run’s namespace" : run.next_stage ? stages[run.next_stage].name : "";
}

function stageCommand(run: LiveLabRun, stage: Exclude<Stage, "diagnose"> | "prepare") {
  if (!/^[a-z0-9-]{36}$/.test(run.id)) return null;
  return <pre aria-label="Local runner command"><code>{`.venv/bin/python scripts/cka-live-lab.py ${run.id} ${stage}`}</code></pre>;
}

function RunSteps({ initial, path, csrf, onOpen, onSessionError, refresh }: {
  initial: LiveLabRun; path: string; csrf: string; onOpen: OpenLab; onSessionError: SessionError; refresh: () => void;
}) {
  const [run, setRun] = useState(initial);
  const [choice, setChoice] = useState<Choice | null>(null);
  const mutation = useSavedMutation(onSessionError);
  const next = run.next_stage;
  const latest = run.events.at(-1);
  const active = run.status === "active" && next !== null;
  const diagnosis = [...run.events].reverse().find(event => event.stage === "diagnose");
  const fault = run.events.find(event => event.stage === "fault" && event.status === "verified");
  function submitChoice() {
    if (!choice) return;
    void mutation.run(async signal => {
      const updated = await request<LiveLabRun>(path + "/diagnosis", {
        method: "POST", csrf, signal, body: {revision: run.revision, choice},
      });
      if (!signal.aborted) { setRun(updated); setChoice(null); }
    });
  }
  return <>
    <div className="live-lab-meta"><strong>{runStatus(run)}</strong><span>Fixture revision {run.fixture_revision}</span>
      <span>Namespace <code>{run.namespace}</code></span><span>Run <code>{run.id}</code></span></div>
    {active && <section className="live-lab-card" aria-label="Current lab step">
      <p className="eyebrow">CURRENT STEP</p><h2>{stepName(run)}</h2>
      <p>{needsPreparation(run)
        ? "Run the preparation command in your operator terminal. It checks the approved cluster and prepares the namespace shown above for this run."
        : stages[next].instruction}</p>
      {latest?.status === "blocked" && <div className="live-lab-blocked" role="status">
        <h3>Check blocked</h3><p>{blockedReasons[latest.reason ?? ""] ?? latest.reason}</p>
        <button className="text-button" onClick={() => onOpen({labId: run.id, eventId: latest.id})}>Inspect blocked check</button>
      </div>}
      {next === "diagnose" ? <form onSubmit={event => {event.preventDefault(); submitChoice();}}>
        <fieldset disabled={mutation.pending}><legend>What caused the outage?</legend>
          {Object.entries(choices).map(([value, text]) => <label key={value}><input type="radio" name="lab-diagnosis"
            checked={choice === value} onChange={() => setChoice(value as Choice)} />{text}</label>)}
        </fieldset>
        <button className="button primary" type="submit" disabled={!choice || mutation.pending}>Save diagnosis</button>
        {diagnosis && <div className="live-lab-blocked" role="status"><h3>Revisit your diagnosis</h3>
          <p>Your previous choice was {choiceText(diagnosis.fields.choice)}. Compare the Service selector, ready API replicas and endpoint count in the fault observation.</p>
          {fault && <button type="button" className="text-button" onClick={() => onOpen({labId: run.id, eventId: fault.id})}>Review fault observation</button>}
        </div>}
      </form> : <>
        {needsPreparation(run) && <p>If preparation stops, follow the reason printed in the terminal and retry the same command. Keep the same run ID.</p>}
        {next === "preflight" && !run.preparation_status && <p>In the local terminal, use the operator-approved <code>LAB_CONTEXT</code>, <code>LAB_API_ENDPOINT</code>, <code>LAB_WITNESS_NAMESPACE</code> and <code>LAB_APPROVED_RUN</code>. The run approval and namespace annotation must match this run ID. Preflight only reads the cluster.</p>}
        <p>From the checkout, run</p>{stageCommand(run, needsPreparation(run) ? "prepare" : next)}
        <p className="small-note">Choose Refresh observations after the command finishes.</p>
      </>}
      <div className="button-row"><button className="button secondary" disabled={mutation.pending} onClick={refresh}>Refresh observations</button></div>
      {mutation.error && <p role="alert" className="notice error">{mutation.error}</p>}
    </section>}
    {run.status === "passed" && <p className="live-lab-complete">Live lab passed. Recovery and cleanup were verified by the local runner.</p>}
    {run.status === "abandoned" && <p>The lab was closed after early cleanup. Your recorded observations remain available.</p>}
    <details className="live-lab-card"><summary>All lab steps</summary><ol>
      {run.preparation_status && <li aria-current={needsPreparation(run) ? "step" : undefined}>Prepare this run’s namespace{needsPreparation(run) ? " · Current" : ""}</li>}
      {(Object.keys(stages) as Stage[]).map(stage =>
        <li key={stage} aria-current={next === stage && !needsPreparation(run) ? "step" : undefined}>
          {stages[stage].name}{next === stage && !needsPreparation(run) ? " · Current" : ""}
        </li>)}</ol></details>
    <section className="live-lab-card" aria-label="Run history"><h2>Run history</h2>
      {run.events.length ? <ol className="live-lab-events">{run.events.map((event, index) => <li key={event.id}>
        <span>{stages[event.stage].name} · {eventLabel(event)}</span>
        <button className="text-button" onClick={() => onOpen({labId: run.id, eventId: event.id})}>
          {event.stage === "diagnose" ? "Open diagnosis" : "Open observation"} {index + 1}
        </button>
      </li>)}</ol> : <p>Awaiting the first runner observation.</p>}
    </section>
    {active && next !== "cleanup" && run.events.some(event => event.stage === "preflight" && event.status === "verified") &&
      <details className="live-lab-card"><summary>Clean up early</summary>
        <p>Cleanup removes only this run’s owned resources and retains the training namespace. A successful early cleanup closes the run before completion.</p>
        {stageCommand(run, "cleanup")}
      </details>}
    <button className="text-button" onClick={() => onOpen(null)}>Back to saved lab runs</button>
  </>;
}

function choiceText(value: unknown) {
  return typeof value === "string" && Object.hasOwn(choices, value) ? choices[value as Choice] : "Unknown selection";
}

function displayField(value: unknown) {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "None";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return String(value ?? "Unavailable");
}

function EventRecord({ event }: {event: LabEvent}) {
  const fields = Object.entries(event.fields).filter(([, value]) => value != null);
  return <article className="live-lab-card" aria-label="Saved lab record">
    <span className={event.status === "verified" ? "badge teal" : "badge"}>{eventLabel(event)}</span>
    <h2>{stages[event.stage].name}</h2><p>Recorded {when(event.at)}</p>
    {event.status === "answered" ? <><p>Your choice · {choiceText(event.fields.choice)}</p>
      <p>{event.fields.correct ? "Correct diagnosis." : "Revisit the fault observation and try again."}</p></>
      : <>
        {event.status === "blocked" && <p>{blockedReasons[event.reason ?? ""] ?? event.reason}</p>}
        {fields.length > 0 && <dl>{fields.map(([key, value]) => <div key={key}>
          <dt>{fieldLabels[key] ?? key.replaceAll("_", " ")}</dt><dd>{displayField(value)}</dd>
        </div>)}</dl>}
      </>}
  </article>;
}
