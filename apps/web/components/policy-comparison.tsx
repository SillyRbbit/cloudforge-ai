import { useState } from "react";
import { request } from "../lib/api";
import { useSavedRecord } from "../lib/use-saved-record";
import type { ExerciseResult, PolicyComparison, PolicyDraftPreview } from "../lib/types";
import { useNoteMutation } from "./notes";
import { SourceCitation } from "./selector-evidence";

export const networkPolicyId = "cka-network-policy-ingress";
type Pod = NonNullable<PolicyComparison["connection"]>["source"];
type SessionErrorHandler = (error: unknown) => Promise<boolean>;

export function canComparePolicy(result: ExerciseResult) {
  const passed = (id: string) => result.feedback.find(row => row.id === id)?.passed;
  return result.exercise_id === networkPolicyId && result.exercise_revision === 1 && result.grader_revision === 1
    && passed("target") === true && passed("direction") === true && (passed("sources") === false || passed("ports") === false);
}

export function policyComparisonPath(resultId: string) {
  return `/exercise-results/${encodeURIComponent(resultId)}/connection-comparison`;
}

function Labels({ values }: { values: Record<string, string> }) {
  const entries = Object.entries(values);
  return entries.length ? <span className="pod-labels">{entries.map(([key, value]) =>
    <code key={key}>{key}={value || '""'}</code>)}</span> : <span>None</span>;
}

function ConnectionPod({ label, pod }: { label: "Source" | "Destination"; pod: Pod }) {
  return <div data-testid={`connection-${label.toLowerCase()}`}>
    <h3>{label}</h3><strong>{pod.name}</strong>
    <p>Namespace <code>{pod.namespace}</code></p>
    <details><summary>Snapshot labels</summary>
      <dl><dt>Pod labels</dt><dd><Labels values={pod.labels} /></dd>
        <dt>Namespace labels</dt><dd><Labels values={pod.namespace_labels} /></dd></dl>
    </details>
  </div>;
}

export function ConnectionEvidence({ comparison }: { comparison: PolicyComparison }) {
  const connection = comparison.connection;
  return <div className="explanation-answer policy-evidence">
    {comparison.status === "insufficient_evidence" && <h3>Insufficient evidence</h3>}
    {connection && <>
      <div className="connection-pods">
        <ConnectionPod label="Source" pod={connection.source} />
        <ConnectionPod label="Destination" pod={connection.destination} />
      </div>
      <dl className="connection-decisions">
        <div><dt>Protocol</dt><dd data-testid="connection-protocol">{connection.protocol}</dd></div>
        <div><dt>Port</dt><dd data-testid="connection-port">{connection.port}</dd></div>
        <div><dt>Expected decision</dt><dd data-testid="connection-expected">{connection.expected === "allow" ? "Allow" : "Deny"}</dd></div>
        <div><dt>Submitted policy</dt><dd data-testid="connection-submitted">{connection.submitted === "allow" ? "Allow" : "Deny"}</dd></div>
      </dl>
    </>}
    <p data-testid="connection-explanation">{comparison.explanation}</p>
    <p className="source-credit">Connection snapshot · Revision {comparison.snapshot_revision}</p>
    {comparison.citation && <SourceCitation citation={comparison.citation} testId="connection-citation" />}
  </div>;
}

const decisionLabels = { allow: "Allow", deny: "Deny" };
const previewStatuses = {
  invalid_manifest: "Invalid manifest",
  destination_not_selected: "Destination not selected",
  ingress_not_selected: "Ingress not selected",
};

export function DraftPreviewEvidence({ preview, stale }: { preview: PolicyDraftPreview; stale: boolean }) {
  const { connection, draft_decision: decision } = preview;
  return <section className="draft-connection-preview" aria-label="Draft connection preview" aria-live="polite">
    <h3>Draft connection preview</h3>
    <p className="source-credit"><span data-testid="preview-revision">Draft revision {preview.draft_revision}</span>
      {" · "}Snapshot revision {preview.snapshot_revision}</p>
    {stale && <p className="notice" data-testid="preview-stale"><strong>Out of date.</strong> Test the latest saved draft to update this preview.</p>}
    <p className="preview-endpoints"><code>{connection.source.namespace}/{connection.source.name}</code>
      {" → "}<code>{connection.destination.namespace}/{connection.destination.name}</code>{" · "}{connection.protocol} {connection.port}</p>
    <dl className="connection-decisions">
      <div><dt>Expected decision</dt><dd data-testid="preview-expected">{decisionLabels[connection.expected]}</dd></div>
      <div><dt>Original submitted decision</dt><dd data-testid="preview-submitted">{decisionLabels[connection.submitted]}</dd></div>
      <div><dt>Draft decision</dt><dd data-testid="preview-decision">{decision ? decisionLabels[decision]
        : preview.status === "evaluated" ? "Unavailable" : previewStatuses[preview.status]}</dd></div>
    </dl>
    <p data-testid="preview-explanation">{preview.explanation}</p>
    <p className="source-credit">Check the full manifest to record a grade for every requirement.</p>
  </section>;
}

export function PolicyComparisonPanel({ resultId, csrf, onSessionError, onDraft }: {
  resultId: string; csrf: string; onSessionError: SessionErrorHandler; onDraft: () => void;
}) {
  const path = policyComparisonPath(resultId);
  const saved = useSavedRecord<PolicyComparison>(path, onSessionError);
  const [requested, setRequested] = useState<PolicyComparison | null>(null);
  const mutation = useNoteMutation(onSessionError);
  const comparison = requested ?? saved.data;

  async function compare(signal: AbortSignal) {
    const response = await request<PolicyComparison>(path, { method: "POST", csrf, signal });
    if (!signal.aborted) setRequested(response);
  }

  return <section className="result-explanation" aria-label="Static policy comparison">
    <h2>Static policy comparison</h2>
    {comparison ? <>
      <ConnectionEvidence comparison={comparison} />
      <button className="button secondary" onClick={onDraft}>Open current NetworkPolicy draft</button>
    </> : saved.missing ? <>
      <p>If your latest check still has a miss, seeing a connection counts as help with that repair.</p>
      <button className="button secondary" disabled={mutation.pending} onClick={() => void mutation.run(compare)}>
        {mutation.pending ? "Comparing the submitted policy…" : "Show me one connection my policy gets wrong"}
      </button>
    </> : saved.error ? <div role="alert"><p>{saved.error}</p>
      <button className="text-button" onClick={saved.retry}>Try again</button></div>
      : <p role="status">Loading saved comparison…</p>}
    {mutation.error && <p className="notice error" role="alert">{mutation.error}</p>}
  </section>;
}
