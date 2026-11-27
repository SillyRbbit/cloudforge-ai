import type { LiveLabRun } from "../lib/types";

export const rolloutLabTitle = "Roll out and roll back a Deployment";
export const rolloutLabEntry = "Open Deployment rollout lab";
export const rolloutHint = "Compare the ReplicaSet that still has ready Pods with the revision whose new Pod failed readiness.";
export const rolloutChoices = {
  rollback_previous: "Roll back to the previous revision",
  wait_longer: "Wait for the current revision",
  restart_pods: "Restart the serving Pods",
};
export const rolloutStages = {
  preflight: {name: "Check the rollout prerequisites", instruction: "Verify the approved cluster identity, the empty run namespace and the preloaded fixture image."},
  deploy: {name: "Deploy the original revision", instruction: "Create the fixture’s Deployment and Service for the original two replicas."},
  baseline: {name: "Verify the original revision serves", instruction: "Check the original Pod template, two ready replicas and the application response."},
  fault: {name: "Observe the stalled rollout", instruction: "Apply the fixture’s readiness change. Capture the Deployment condition, old and new ReplicaSets and Pod readiness while the previous revision serves."},
  diagnose: {name: "Choose a recovery action", instruction: "Inspect the saved rollout evidence, then choose how to restore the workload."},
  hint: {name: "Recovery hint", instruction: rolloutHint},
  repair: {name: "Roll back the Deployment", instruction: "Run the bounded rollback to restore the previously serving Pod template."},
  recovery: {name: "Verify the restored revision", instruction: "Check that the original Pod template is restored, both replicas are ready and the application responds again."},
  cleanup: {name: "Verify rollout cleanup", instruction: "Remove the run-owned workload and verify that its resources are gone. Retain the training namespace."},
};

type Event = LiveLabRun["events"][number];

export function rolloutOrigin(run: LiveLabRun) {
  if (run.evidence_origin === "synthetic") return "Synthetic test evidence";
  if (run.evidence_origin === "live_cluster") return "Live cluster evidence";
  return "Awaiting verified observations";
}

export function RolloutObservations({run, onOpen}: {run: LiveLabRun; onOpen: (eventId: string) => void}) {
  const required = [
    ["baseline", "Original revision serves"],
    ["fault", "New revision stalls while the previous revision serves"],
    ["recovery", "Rollback restores the original template and two ready replicas"],
  ];
  return <section className="live-lab-card" aria-label="Required rollout observations">
    <h2>Required observations</h2><p>{rolloutOrigin(run)}</p>
    <ol className="live-lab-events">{required.map(([stage, name]) => {
      const event = run.events.findLast(item => item.stage === stage);
      return <li key={stage}><div><strong>{name}</strong><p>{event?.status === "verified" ? "Verified" : event ? "Check blocked" : "Awaiting check"}</p></div>
        {event && <button className="text-button" onClick={() => onOpen(event.id)}>Inspect {stage} record</button>}</li>;
    })}</ol>
  </section>;
}

export function RolloutInspection({event}: {event: Event}) {
  const f = event.fields;
  return <section className="rollout-inspection" aria-label="Stalled revision evidence">
    <h3>Inspect the stalled revision</h3>
    <details><summary>Deployment conditions</summary>
      {f.available_condition != null && <p>Available condition · <code>{f.available_condition}</code></p>}
      {f.progressing_condition != null && <p>Progressing condition · <code>{f.progressing_condition}</code></p>}
      <p>Progressing condition reason · <code>{f.progressing_reason}</code></p>
      <p>Application response · <code>{f.client_response}</code></p>
    </details>
    <details><summary>ReplicaSets</summary>
      <dl><div><dt>Previous ReplicaSet UID</dt><dd>{f.original_replicaset_uid}</dd></div>
        <div><dt>Current ReplicaSet UID</dt><dd>{f.replicaset_uid}</dd></div></dl>
    </details>
    <details><summary>Pod readiness</summary>
      <p>Previous revision · {f.available_old_replicas} available · {f.old_ready_pods?.join(", ")}</p>
      <p>Current revision · {f.new_ready_replicas} ready · {f.unready_new_pods} unready · {f.new_unready_pods?.join(", ")}</p>
    </details>
    <details><summary>Rollout history</summary><p>Previous revision {f.original_revision} · Current revision {f.revision}</p>
      <p>Current Pod template digest · <code>{f.template_digest}</code></p>
    </details>
  </section>;
}
