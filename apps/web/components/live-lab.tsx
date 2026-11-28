import { useState } from "react";
import { request } from "../lib/api";
import type { LiveLabRun } from "../lib/types";
import { resultHref, TimedReference } from "./practical-coach";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";

import { RolloutInspection, RolloutObservations, rolloutChoices, rolloutHint, rolloutLabEntry, rolloutLabTitle, rolloutOrigin, rolloutStages } from "./rollout-observations";

import { PodComparison, PodObservations, PodPredictionForm, hasPodComparison, isPrediction, podHint, podLabEntry, podLabTitle, podStages, predictionLabel, type PodPrediction } from "./pod-incidents";

export { podLabEntry, podLabTitle, rolloutLabEntry, rolloutLabTitle };
export const liveLabEntry = "Open live Kubernetes lab";
export const liveLabLessonIds = ["cka-service-selectors", "cka-application-configuration", "cka-network-policy"];
export const storageLabEntry = "Open live storage lab";
export const storageLabTitle = "Prove data survives Pod replacement";
export type LiveLabRoute = { labId: string; eventId: string | null; lab?: "storage-lab" | "pod-lab" | "rollout-lab" | "live-practical"; practicalPage?: "coach" | "storage-practice" | "service-practice" };
type OpenLab = (route: LiveLabRoute | null) => void;
type SessionError = (error: unknown) => Promise<boolean>;
type LabEvent = LiveLabRun["events"][number];
type Stage = NonNullable<LiveLabRun["next_stage"]>;
type RunList = { runs: LiveLabRun[] };

export const serviceStages = {
  preflight: {name: "Check the cluster and namespace", instruction: "Verify the approved context, empty training namespace, preloaded image, cluster DNS and a working policy witness before deploying."},
  deploy: {name: "Deploy the reporting workload", instruction: "Create the fixture’s ConfigMap, two-replica API Deployment, Service, client, worker and ingress policy in the training namespace."},
  baseline: {name: "Observe the working Service", instruction: "Count the ready API targets and check the endpoint port. The reporting client should read summary while the worker resolves the Service and fails to connect."},
  fault: {name: "Observe a routing fault", instruction: "Introduce the fixture’s Service fault. Inspect which Pods are still ready and what happened to the endpoints and the reporting client."},
  diagnose: {name: "Diagnose the outage", instruction: "Use the recorded working path and fault observation to identify why the reporting client lost access."},
  repair: {name: "Repair the Service", instruction: "Apply the repair to this run’s Service and inspect the selector recorded by the runner."},
  recovery: {name: "Prove that access recovered", instruction: "Check the two ready API endpoints, the reporting client’s response and the worker’s denied connection again."},
  cleanup: {name: "Verify cleanup", instruction: "Remove the objects owned by this run and confirm the dedicated namespace is retained."},
};

const storageStages = {
  preflight: {name: "Check the storage prerequisites", instruction: "Inspect the approved StorageClass, provisioner, binding mode and reclaim policy before creating a claim."},
  write: {name: "Write the marker to the claim", instruction: "Mount the run’s claim in the writer Pod and write its synthetic marker. Record the writer, claim and bound volume identities."},
  replace: {name: "Read the marker after Pod replacement", instruction: "Replace the writer with a reader using the same claim. Compare the marker, both Pod UIDs, the claim UID and the bound volume UID."},
  cleanup: {name: "Verify storage cleanup", instruction: "Remove the run’s consumers and claim. Observe the bound volume’s disposition under its recorded reclaim policy."},
};

const guidedLabs = {
  "live-lab": {type: "service", entry: liveLabEntry, history: "Live Kubernetes lab history", title: "Live workload and network repair",
    ticket: "Restore the reporting client’s path to its API and prove the worker is still excluded.",
    preparation: "Use a terminal configured for the approved disposable cluster. Each new run gets its own training namespace and saved observations."},
  "storage-lab": {type: "storage-03", entry: storageLabEntry, history: "Live storage lab history", title: storageLabTitle,
    ticket: "Write a marker through a PVC, replace the consumer Pod, then check what the replacement can read from the same volume.",
    preparation: "Use the approved disposable cluster with a suitable StorageClass and running provisioner. The verifier checks the class before preparing this run’s namespace."},
  "pod-lab": {type: "workloads-04", entry: podLabEntry, history: "Pod incident lab history", title: podLabTitle,
    ticket: "One replica stopped receiving traffic, then recovered. Predict what each incident will change and use the recorded evidence to identify what happened.",
    preparation: "Starting saves a run and proposes a fresh namespace. Review the disposable context, API endpoint, cached image and cleanup scope in the terminal before approving writes."},
  "rollout-lab": {type: "workloads-01", entry: rolloutLabEntry, history: "Deployment rollout lab history", title: rolloutLabTitle,
    ticket: "A new Deployment revision has stalled, but the previous version is still serving. Investigate the rollout, choose a recovery action and verify the application response.",
    preparation: "Starting saves a run and proposes a fresh namespace. Review the exact cluster, image and cleanup scope in the terminal before approving any cluster changes."},
} as const;
type GuidedLab = keyof typeof guidedLabs;

function rolloutRun(run: LiveLabRun) {
  return run.lab_type === "workloads-01";
}

function podRun(run: LiveLabRun) {
  return run.lab_type === "workloads-04";
}

function storageRun(run: LiveLabRun) {
  return run.lab_type === "storage-03";
}

function stepFor(run: LiveLabRun, stage: Stage) {
  if (podRun(run)) return podStages[stage as keyof typeof podStages];
  if (rolloutRun(run)) return rolloutStages[stage as keyof typeof rolloutStages];
  if (storageRun(run) && stage in storageStages) return storageStages[stage as keyof typeof storageStages];
  return serviceStages[stage as keyof typeof serviceStages];
}

function collection(kind: GuidedLab) {
  return kind === "live-lab" ? "/live-lab/runs" : `/live-lab/runs?lab_type=${guidedLabs[kind].type}`;
}

const choices = {
  selector_mismatch: "Service selector mismatch",
  port_mismatch: "Service port mismatch",
  policy_exclusion: "Ingress policy exclusion",
};
type Choice = keyof typeof choices | keyof typeof rolloutChoices;

const fieldLabels: Record<string, string> = {
  pod_name: "Target Pod", pod_uid: "Target Pod UID", restart_count: "Container restarts", pod_ready: "Target ready",
  peer_name: "Peer Pod", peer_uid: "Peer Pod UID", peer_restart_count: "Peer container restarts", peer_ready: "Peer ready",
  deployment_uid: "Deployment UID", revision: "Deployment revision", replicaset_uid: "ReplicaSet UID",
  template_digest: "Pod template digest", original_replicaset_uid: "Previous ReplicaSet UID",
  original_revision: "Previous Deployment revision", available_old_replicas: "Available replicas in previous revision",
  new_ready_replicas: "Ready replicas in new revision", unready_new_pods: "Unready Pods in new revision",
  old_ready_pods: "Ready Pods in previous revision", new_unready_pods: "Unready Pods in new revision",
  available_condition: "Available condition", progressing_condition: "Progressing condition",
  progressing_reason: "Progressing condition reason", ready_replicas: "Ready replicas",
  restored_from_revision: "Restored from revision", evidence_origin: "Evidence source",
  storage_class: "StorageClass", storage_class_uid: "StorageClass UID", storage_class_count: "StorageClasses observed",
  provisioner: "Provisioner", volume_binding_mode: "Volume binding mode", reclaim_policy: "Reclaim policy",
  storage_issue: "Storage finding", claim_name: "Claim", claim_uid: "Claim UID", claim_phase: "Claim phase",
  pv_name: "PersistentVolume", pv_uid: "PersistentVolume UID", backing_id: "Backing identifier (SHA-256)",
  backing_present: "Backing directory present", backing_disposition: "Observed backing directory disposition",
  writer_uid: "Writer Pod UID", reader_uid: "Reader Pod UID", writer_removed: "Writer removed",
  marker: "Synthetic marker", claim_removed: "Claim removed", pv_disposition: "Observed volume disposition",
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
  storage_unavailable: "An approved storage prerequisite is unavailable. Check the terminal finding and retry the same step.",
  prerequisites: "A required cluster prerequisite is missing. Check the approved context, namespace, preloaded image and witness environment.",
  identity: "The approval or cluster identity did not match this run. Check the context, API endpoint and namespace identity.",
  unavailable: "The local runner could not observe the cluster. Check that kubectl and the approved context are available.",
  observation: "The observed values did not satisfy this step. Check the runner’s findings and retry the same step.",
  ownership: "A resource did not match this run’s ownership. Inspect the named resources in the approved namespace.",
};

const storageFindings: Record<string, string> = {
  no_classes: "The cluster has no StorageClasses. Retry this run when an approved StorageClass and its provisioner are available.",
  class_missing: "The approved StorageClass is missing. Confirm the configured class exists, then retry this run.",
  class_changed: "The StorageClass no longer matches its saved identity. Ask the operator to inspect it before retrying.",
  unsupported_provisioner: "The provisioner for this class is outside the supported lab configuration. Ask the operator to check the storage prerequisites.",
  provisioner_unready: "The provisioner is unavailable. Once it is ready, retry this run.",
  no_usable_class: "The verifier could not identify a usable approved StorageClass. Check the class and its provisioner in the operator terminal.",
  disposition_pending: "The volume has not reached its expected disposition. Refresh the cluster observation by retrying cleanup.",
};
function blockedMessage(event: LabEvent, run?: LiveLabRun) {
  if (run && rolloutRun(run) && event.reason === "observation" && event.stage === "recovery") {
    const count = event.fields.ready_replicas;
    if (count != null && count !== 2) return `The check saw ${count} ready ${count === 1 ? "replica" : "replicas"}. Inspect the restored revision and retry the recovery check when both replicas are ready.`;
    if (event.fields.client_response != null && event.fields.client_response !== "summary")
      return "The client did not receive the original summary response. Inspect the saved response and retry the same recovery check.";
  }
  const issue = event.fields.storage_issue;
  if (event.stage === "replace" && event.fields.backing_present === false)
    return "The backing directory was missing during replacement. Inspect the saved volume binding before retrying the replacement check.";
  return (issue && storageFindings[issue]) ?? blockedReasons[event.reason ?? ""] ?? "Inspect the operator’s terminal output and retry this step.";
}

export function eventLabel(event: Pick<LabEvent, "status">, run?: LiveLabRun) {
  if (run && (rolloutRun(run) || podRun(run))) {
    if (event.status === "assisted") return "Learner requested a hint";
    if (event.status === "answered") return podRun(run) ? "Learner prediction" : "Learner recovery choice";
    if (event.status === "verified") return rolloutOrigin(run);
  }
  if (event.status === "answered") return "Learner diagnosis";
  return event.status === "blocked" ? "Blocked check" : "Live cluster evidence";
}

function runStatus(run: LiveLabRun) {
  if (run.status === "rehearsed") return "Rehearsal complete";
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

export function LiveLabHistory({ onOpen, onSessionError, kind = "live-lab" }: {onOpen: OpenLab; onSessionError: SessionError; kind?: GuidedLab}) {
  const list = useSavedRecord<RunList>(collection(kind), onSessionError);
  const title = guidedLabs[kind].history;
  return <section className="live-lab-card" aria-label={title}>
    <h2>{title}</h2>
    {list.data ? list.data.runs.length ? <Runs runs={list.data.runs} onOpen={onOpen} />
      : <p>Your runs and their recorded observations will appear here.</p>
      : list.error ? <ReadError message={list.error} retry={list.retry} /> : <p role="status">Opening saved lab runs…</p>}
    <button className="text-button" onClick={() => onOpen(null)}>{guidedLabs[kind].entry}</button>
  </section>;
}

export function LiveLabPanel({ route, csrf, onOpen, onCourse, onSessionError, kind = "live-lab" }: {
  route: LiveLabRoute | null; csrf: string; onOpen: OpenLab; onCourse: () => void; onSessionError: SessionError; kind?: GuidedLab;
}) {
  return <div className="live-lab">
    <button className="text-button back-link" onClick={onCourse}>← Back to CKA course</button>
    <header className="page-heading"><div><h1>{guidedLabs[kind].title}</h1>
      <p className="lead">{guidedLabs[kind].ticket}</p></div></header>
    {route ? <SavedLab kind={kind} route={route} csrf={csrf} onOpen={onOpen} onSessionError={onSessionError} />
      : <LabList kind={kind} csrf={csrf} onOpen={onOpen} onSessionError={onSessionError} />}
  </div>;
}

function LabList({ csrf, onOpen, onSessionError, kind }: {csrf: string; onOpen: OpenLab; onSessionError: SessionError; kind: GuidedLab}) {
  const list = useSavedRecord<RunList>(collection(kind), onSessionError);
  const mutation = useSavedMutation(onSessionError);
  const runs = list.data?.runs;
  const unfinished = runs?.find(run => run.status === "active");
  function start() {
    void mutation.run(async signal => {
      const run = await request<LiveLabRun>("/live-lab/runs", {
        method: "POST", csrf, signal, body: {previous_run_id: runs?.[0]?.id, ...(kind !== "live-lab" && {lab_type: guidedLabs[kind].type})},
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
        <p>{guidedLabs[kind].preparation}</p>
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

function SavedLab({ route, csrf, onOpen, onSessionError, kind }: {
  kind: GuidedLab; route: LiveLabRoute; csrf: string; onOpen: OpenLab; onSessionError: SessionError;
}) {
  const path = `/live-lab/runs/${encodeURIComponent(route.labId)}`;
  const saved = useSavedRecord<LiveLabRun>(path, onSessionError);
  if (!saved.data) return saved.error ? <ReadError message={saved.error} retry={saved.retry} /> : <p role="status">Opening saved lab run…</p>;
  const run = saved.data;
  if ((run.lab_type ?? "service") !== guidedLabs[kind].type) return <p role="alert">Open this record from its matching lab in History.</p>;
  const storage = storageRun(run);
  const sources = (storage ? run.storage_practice_sources : run.service_practice_sources) ?? [];
  const practicePage = storage ? "/storage-practice" : "/service-practice";
  const sourceLinks = sources.length > 0 && <section className="live-lab-card" aria-label="Linked practical results">
    <h2>Practice for a timed {storage ? "storage" : "Service routing"} miss</h2>
    {sources.map(source => <div key={source.event_id}>
      <TimedReference evidence={source} label="Open source practical result" />
      <a href={resultHref(source.run_id, source.event_id) + practicePage}>Return to linked {storage ? "storage" : "Service"} practice</a>
    </div>)}
  </section>;
  if (route.eventId) {
    const event = run.events.find(item => item.id === route.eventId);
    return <><button className="text-button" onClick={() => onOpen({labId: run.id, eventId: null})}>← Back to saved run</button>
      {event ? <EventRecord event={event} run={run} onOpen={eventId => onOpen({labId: run.id, eventId})} /> : <p className="notice error" role="alert">This record is unavailable in this run.</p>}{sourceLinks}</>;
  }
  return <>{sourceLinks}<RunSteps key={run.id} initial={run} path={path} csrf={csrf} onOpen={onOpen}
    onSessionError={onSessionError} refresh={saved.retry} /></>;
}

function needsPreparation(run: LiveLabRun) {
  return run.next_stage === "preflight" && run.preparation_status === "needed";
}

function stepName(run: LiveLabRun) {
  if (needsPreparation(run) && (rolloutRun(run) || podRun(run))) return "Review the terminal approval plan";
  return needsPreparation(run) ? "Prepare this run’s namespace" : run.next_stage ? stepFor(run, run.next_stage).name : "";
}

function stageCommand(run: LiveLabRun, stage: Exclude<Stage, "diagnose"> | "prepare" | "plan") {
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
  const rollout = rolloutRun(run);
  const pod = podRun(run);
  const requiresPlan = rollout || pod;
  const synthetic = run.evidence_origin === "synthetic";
  const hint = run.events.find(event => event.stage === "hint");
  const stages = pod ? podStages : rollout ? rolloutStages : storageRun(run) ? storageStages : serviceStages;
  function requestHint() {
    void mutation.run(async signal => {
      const updated = await request<LiveLabRun>(path + "/hint", {method: "POST", csrf, signal, body: {}});
      if (!signal.aborted) setRun(updated);
    });
  }
  function submitPrediction(prediction: PodPrediction) {
    void mutation.run(async signal => {
      const updated = await request<LiveLabRun>(path + "/prediction", {
        method: "POST", csrf, signal, body: {revision: run.revision, choice: prediction},
      });
      if (!signal.aborted) setRun(updated);
    });
  }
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
      <span>Namespace <code>{run.namespace}</code></span><span>Run <code>{run.id}</code></span>
      {requiresPlan && <span>{hint ? (pod ? "Pod evidence hint requested" : "Recovery hint requested") : "No hint requested"}</span>}{pod && run.evidence_origin && <span>{rolloutOrigin(run)}</span>}</div>
    {pod && <PodObservations run={run} onOpen={eventId => onOpen({labId: run.id, eventId})} />}
    {rollout && <RolloutObservations run={run} onOpen={eventId => onOpen({labId: run.id, eventId})} />}
    {active && <section className="live-lab-card" aria-label="Current lab step">
      <p className="eyebrow">CURRENT STEP</p><h2>{stepName(run)}</h2>
      <p>{requiresPlan && needsPreparation(run)
        ? "Print the exact context, API endpoint, proposed namespace, preloaded image and cleanup scope in your terminal. Approve this run there before preparing its namespace."
        : needsPreparation(run) ? "Run the preparation command in your operator terminal. It checks the approved cluster and prepares the namespace shown above for this run."
        : stepFor(run, next).instruction}</p>
      {latest?.status === "blocked" && <div className="live-lab-blocked" role="status">
        <h3>Check blocked</h3><p>{blockedMessage(latest, run)}</p>
        <button className="text-button" onClick={() => onOpen({labId: run.id, eventId: latest.id})}>Inspect blocked check</button>
      </div>}
      {rollout && next === "diagnose" && fault && <RolloutInspection event={fault} />}
      {pod && isPrediction(next) ? <PodPredictionForm key={next} pending={mutation.pending} hinted={!!hint}
        onHint={requestHint} onSave={submitPrediction} /> : next === "diagnose" ? <form onSubmit={event => {event.preventDefault(); submitChoice();}}>
        <fieldset disabled={mutation.pending}><legend>{rollout ? "Which recovery action will you take?" : "What caused the outage?"}</legend>
          {Object.entries(rollout ? rolloutChoices : choices).map(([value, text]) => <label key={value}><input type="radio" name="lab-diagnosis"
            checked={choice === value} onChange={() => setChoice(value as Choice)} />{text}</label>)}
        </fieldset>
        <button className="button primary" type="submit" disabled={!choice || mutation.pending}>{rollout ? "Save recovery action" : "Save diagnosis"}</button>
        {rollout && (hint ? <p role="status">Hint used · {rolloutHint}</p> :
          <button type="button" className="text-button" disabled={mutation.pending} onClick={requestHint}>Show one hint</button>)}
        {diagnosis && <div className="live-lab-blocked" role="status"><h3>{rollout ? "Revisit your recovery action" : "Revisit your diagnosis"}</h3>
          <p>Your previous choice was {choiceText(diagnosis.fields.choice, rollout)}. {rollout ? "Inspect which revision still has ready replicas." : "Compare the Service selector, ready API replicas and endpoint count in the fault observation."}</p>
          {fault && <button type="button" className="text-button" onClick={() => onOpen({labId: run.id, eventId: fault.id})}>Review fault observation</button>}
        </div>}
      </form> : synthetic ? <p>This run uses a disposable test fixture. Refresh after the next simulated observation.</p>
        : requiresPlan && needsPreparation(run) ? <>
          <p>From the checkout, print the read-only plan</p>{stageCommand(run, "plan")}
          <p>After approval, follow the preparation instructions in the terminal and refresh this run.</p>
        </> : <>
        {needsPreparation(run) && <p>If preparation stops, follow the reason printed in the terminal and retry the same command. Keep the same run ID.</p>}
        {next === "preflight" && !run.preparation_status && <p>In the local terminal, use the operator-approved <code>LAB_CONTEXT</code>, <code>LAB_API_ENDPOINT</code>, <code>LAB_WITNESS_NAMESPACE</code> and <code>LAB_APPROVED_RUN</code>. The run approval and namespace annotation must match this run ID. Preflight only reads the cluster.</p>}
        <p>From the checkout, run</p>{stageCommand(run, needsPreparation(run) ? "prepare" : next)}
        <p className="small-note">Choose Refresh observations after the command finishes.</p>
      </>}
      <div className="button-row"><button className="button secondary" disabled={mutation.pending} onClick={refresh}>Refresh observations</button></div>
      {mutation.error && <p role="alert" className="notice error">{mutation.error}</p>}
    </section>}
    {run.status === "rehearsed" && <p className="live-lab-complete">Rehearsal complete. The saved observations and cleanup used a synthetic fixture.</p>}
    {run.status === "passed" && <p className="live-lab-complete">{storageRun(run) ? "Live storage lab passed. The replacement Pod read the marker from the original claim and volume; cleanup was verified." : "Live lab passed. Recovery and cleanup were verified by the local runner."}</p>}
    {run.status === "abandoned" && <p>The lab was closed after early cleanup. Your recorded observations remain available.</p>}
    <details className="live-lab-card"><summary>All lab steps</summary><ol>
      {run.preparation_status && <li aria-current={needsPreparation(run) ? "step" : undefined}>Prepare this run’s namespace{needsPreparation(run) ? " · Current" : ""}</li>}
      {(Object.keys(stages) as Stage[]).filter(stage => stage !== "hint").map(stage =>
        <li key={stage} aria-current={next === stage && !needsPreparation(run) ? "step" : undefined}>
          {stepFor(run, stage).name}{next === stage && !needsPreparation(run) ? " · Current" : ""}
        </li>)}</ol></details>
    <section className="live-lab-card" aria-label="Run history"><h2>Run history</h2>
      {run.events.length ? <ol className="live-lab-events">{run.events.map((event, index) => <li key={event.id}>
        <span>{stepFor(run, event.stage).name} · {eventLabel(event, run)}</span>
        <button className="text-button" onClick={() => onOpen({labId: run.id, eventId: event.id})}>
          {event.stage === "hint" ? "Open hint" : pod && isPrediction(event.stage) ? "Open prediction" : event.stage === "diagnose" ? (rollout ? "Open recovery choice" : "Open diagnosis") : "Open observation"} {index + 1}
        </button>
      </li>)}</ol> : <p>Awaiting the first runner observation.</p>}
    </section>
    {active && next !== "cleanup" && run.events.some(event => event.stage === "preflight" && event.status === "verified") &&
      <details className="live-lab-card"><summary>Clean up early</summary>
        <p>Cleanup removes only this run’s owned resources and retains the training namespace. A successful early cleanup closes the run before completion.</p>
        {synthetic ? <p>Use the rehearsal fixture to verify cleanup for this run.</p> : stageCommand(run, "cleanup")}
      </details>}
    <button className="text-button" onClick={() => onOpen(null)}>Back to saved lab runs</button>
  </>;
}

function choiceText(value: unknown, isRollout = false) {
  const labels: Record<string, string> = isRollout ? rolloutChoices : choices;
  return typeof value === "string" && Object.hasOwn(labels, value) ? labels[value] : "Unknown selection";
}

function displayField(value: unknown) {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "None";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return String(value ?? "Unavailable");
}

function EventRecord({ event, run, onOpen }: {event: LabEvent; run: LiveLabRun; onOpen: (id: string) => void}) {
  const rollout = rolloutRun(run);
  const pod = podRun(run);
  const fields = Object.entries(event.fields).filter(([key, value]) => key !== "evidence_origin" && value != null);
  return <article className="live-lab-card" aria-label="Saved lab record">
    <span className={event.status === "verified" ? "badge teal" : "badge"}>{eventLabel(event, run)}</span>
    <h2>{stepFor(run, event.stage).name}</h2><p>Recorded {when(event.at)}</p>
    {(rollout || pod) && <p>Fixture revision {run.fixture_revision} · Namespace <code>{run.namespace}</code>
      {(rollout ? event.status !== "verified" : event.status === "blocked") && run.evidence_origin && <> · {rolloutOrigin(run)}</>}</p>}
    {pod && hasPodComparison(event) ? <PodComparison run={run} event={event} onOpen={onOpen} />
      : pod && isPrediction(event.stage) && event.status === "answered" ? <p>Your prediction · {predictionLabel(event.fields.prediction)}</p>
      : (rollout || pod) && event.status === "assisted" ? <>
        {pod && event.fields.hint_for && <p>Hint requested during “{podStages[event.fields.hint_for].name}”.</p>}
        <p>{pod ? podHint : rolloutHint}</p></>
      : event.status === "answered" ? <><p>Your choice · {choiceText(event.fields.choice, rollout)}</p>
      <p>{rollout && event.fields.correct ? "Recovery action accepted." : event.fields.correct ? "Correct diagnosis." : "Revisit the fault observation and try again."}</p></>
      : <>
        {event.status === "blocked" && <p>{blockedMessage(event, run)}</p>}
        {storageRun(run) && event.status === "verified" && event.stage === "replace" &&
          <p>The reader has a different Pod UID and recovered the saved marker through the same claim and bound volume. Compare the UIDs with the writer observation.</p>}
        {storageRun(run) && event.status === "verified" && event.stage === "cleanup" && event.fields.backing_disposition === "retained" &&
          <p>The claim was removed and the backing directory was retained under this volume’s reclaim policy.</p>}
        {fields.length > 0 && <dl>{fields.map(([key, value]) => <div key={key}>
          <dt>{fieldLabels[key] ?? key.replaceAll("_", " ")}</dt><dd>{displayField(value)}</dd>
        </div>)}</dl>}
      </>}
  </article>;
}
