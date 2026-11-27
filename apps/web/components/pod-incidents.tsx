import { useState } from "react";
import type { LiveLabRun } from "../lib/types";

export const podLabTitle = "Did my container restart, or was my Pod replaced?";
export const podLabEntry = "Open Pod incident lab";
export const podHint = "Trace the same target through the observations. Compare its Pod UID first, then its container restart count and its presence among the ready endpoints.";

export const podStages = {
  preflight: {name: "Check the lab prerequisites", instruction: "Verify the approved cluster identity, empty namespace, cached image and working Service witness."},
  deploy: {name: "Deploy the two replicas", instruction: "Start the fixture's two API replicas, Service and client in this run's namespace."},
  baseline: {name: "Record the healthy replicas", instruction: "Identify the target and its peer, their ready endpoints, restart counts and the client response."},
  expect_ready: {name: "Predict the readiness incident", instruction: "The target's readiness probe will fail while its liveness probe stays healthy. Which change do you expect the verifier to observe?"},
  unready: {name: "Inspect the readiness failure", instruction: "Fail the readiness probe on the selected Pod and check which endpoints can serve the client."},
  rejoin: {name: "Restore the target's readiness", instruction: "Restore the probe and verify that the selected Pod rejoins the Service."},
  expect_live: {name: "Predict the liveness incident", instruction: "The target's liveness probe will trigger a single recovery. Which change will distinguish the recovered workload?"},
  restart: {name: "Inspect the liveness recovery", instruction: "Trigger the bounded liveness fault and observe the recovered container, ready endpoints and client response."},
  expect_pod: {name: "Predict the deletion incident", instruction: "The verifier will delete the selected run-owned Pod. Which change will distinguish the recovered workload?"},
  replace: {name: "Inspect the replacement", instruction: "Remove the selected Pod and verify that its ReplicaSet restores two ready endpoints."},
  cleanup: {name: "Verify lab cleanup", instruction: "Remove this run's owned resources and verify that the namespace remains."},
  hint: {name: "Pod evidence hint", instruction: podHint},
};

const predictions = {
  endpoint_removed: "The Pod leaves the ready Service endpoints",
  container_restarted: "The container restarts in the same Pod",
  pod_replaced: "A replacement Pod gets a different UID",
};
export type PodPrediction = keyof typeof predictions;
type Event = LiveLabRun["events"][number];
type Stage = Event["stage"];

export function predictionLabel(choice: Event["fields"]["prediction"]) {
  return choice == null ? "Prediction unavailable" : predictions[choice];
}

export function isPrediction(stage: Stage | null) {
  return stage === "expect_ready" || stage === "expect_live" || stage === "expect_pod";
}

export function PodPredictionForm({pending, hinted, onHint, onSave}: {
  pending: boolean; hinted: boolean; onHint: () => void; onSave: (choice: PodPrediction) => void;
}) {
  const [choice, setChoice] = useState<PodPrediction | null>(null);
  return <form onSubmit={e => {e.preventDefault(); if (choice) onSave(choice);}}>
    <fieldset disabled={pending}><legend>Your prediction</legend>
      {Object.entries(predictions).map(([value, label]) => <label key={value}><input type="radio" name="pod-prediction"
        value={value} checked={choice === value} onChange={() => setChoice(value as PodPrediction)} />{label}</label>)}
    </fieldset>
    <div className="button-row"><button className="button primary" type="submit" disabled={!choice || pending}>Save prediction</button>
      {!hinted && <button className="text-button" type="button" disabled={pending} onClick={onHint}>Show one hint</button>}
    </div>
    {hinted && <p role="status">Hint used · {podHint}</p>}
  </form>;
}

const comparisons = {
  unready: {before: "baseline", prediction: "expect_ready", link: "Inspect readiness evidence", title: "Readiness failure"},
  rejoin: {before: "unready", prediction: "expect_ready", link: "Inspect restored readiness", title: "Readiness restored"},
  restart: {before: "rejoin", prediction: "expect_live", link: "Inspect liveness evidence", title: "Liveness recovery"},
  replace: {before: "restart", prediction: "expect_pod", link: "Inspect replacement evidence", title: "Pod replacement"},
} as const;

function comparison(stage: Stage) {
  if (stage === "unready" || stage === "rejoin" || stage === "restart" || stage === "replace") return comparisons[stage];
}

function explain(event: Event, before: Event) {
  const from = before.fields;
  const to = event.fields;
  switch (event.stage) {
    case "unready": return `${to.pod_name} left the ready endpoints. Its UID stayed the same and its restart count stayed at ${to.restart_count}.`;
    case "rejoin": return `${to.pod_name} rejoined the ready endpoints with its original UID and a restart count of ${to.restart_count}.`;
    case "restart": return `${to.pod_name} kept its UID while the container restart count rose from ${from.restart_count} to ${to.restart_count}. Both endpoints became ready.`;
    case "replace": return `${to.pod_name} replaced ${from.pod_name} with a different Pod UID under the same ReplicaSet. Both endpoints became ready.`;
  }
}

function previous(events: Event[], event: Event, stage: string, status: Event["status"]) {
  const index = events.findIndex(item => item.id === event.id);
  return events.slice(0, index).findLast(item => item.stage === stage && item.status === status);
}

export function PodObservations({run, onOpen}: {run: LiveLabRun; onOpen: (id: string) => void}) {
  const checked = run.events.filter(item => item.status === "verified" && comparison(item.stage));
  if (checked.length === 0) return null;
  const latest = checked[checked.length - 1];
  const prior = previous(run.events, latest, comparison(latest.stage)!.before, "verified");
  return <section className="live-lab-card" aria-label="Pod incident findings">
    <h2>Incident findings</h2>
    {prior && <p>{explain(latest, prior)}</p>}
    <div className="button-row">{checked.map(item =>
      <button key={item.id} className="text-button" onClick={() => onOpen(item.id)}>{comparison(item.stage)!.link}</button>)}</div>
  </section>;
}

export function PodComparison({run, event, onOpen}: {run: LiveLabRun; event: Event; onOpen: (id: string) => void}) {
  const config = comparison(event.stage);
  if (!config || event.status !== "verified") return null;
  const before = previous(run.events, event, config.before, "verified");
  if (!before) return <p>The earlier observation is unavailable for this comparison.</p>;
  const prediction = previous(run.events, event, config.prediction, "answered");
  const rows = [
    ["Target Pod", "pod_name"], ["Target Pod UID", "pod_uid"], ["Container restarts", "restart_count"],
    ["Target ready", "pod_ready"], ["Ready endpoint Pods", "ready_targets"], ["Service response", "client_response"],
    ["Deployment UID", "deployment_uid"], ["ReplicaSet UID", "replicaset_uid"], ["Peer Pod", "peer_name"], ["Peer Pod UID", "peer_uid"],
    ["Peer container restarts", "peer_restart_count"], ["Peer ready", "peer_ready"],
  ] as const;
  function value(item: Event, field: typeof rows[number][1]) {
    const v = item.fields[field];
    if (Array.isArray(v)) return v.join(", ") || "None";
    if (typeof v === "boolean") return v ? "Yes" : "No";
    return v ?? "Unavailable";
  }
  return <section aria-label="Pod evidence comparison">
    <h3>{config.title}</h3><p>{explain(event, before)}</p>
    {prediction && <p>Your prediction · {predictionLabel(prediction.fields.prediction)}</p>}
    <table className="pod-evidence-table"><caption className="sr-only">Before and after the incident</caption>
      <thead><tr><th scope="col">Observation</th><th scope="col">Before</th><th scope="col">After</th></tr></thead>
      <tbody>{rows.map(([label, field]) =>
        <tr key={field}><th scope="row">{label}</th><td>{value(before, field)}</td><td>{value(event, field)}</td></tr>)}</tbody>
    </table>
    <div className="button-row"><button className="text-button" onClick={() => onOpen(before.id)}>Open preceding observation</button>
      {prediction && <button className="text-button" onClick={() => onOpen(prediction.id)}>Open saved prediction</button>}
    </div>
  </section>;
}

export function hasPodComparison(event: Event) {
  return event.status === "verified" && comparison(event.stage) !== undefined;
}
