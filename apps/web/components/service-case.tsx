import { useState } from "react";
import type { ExerciseResult, ExerciseWorkspace } from "../lib/types";
import { request } from "../lib/api";

export const serviceCaseId = "cka-service-selector-repair";
export type CaseWorkspace = NonNullable<ExerciseWorkspace["case"]>;
type CaseRecord = NonNullable<ExerciseResult["case"]>;

export function requestCaseHint(url: string, csrf: string, exerciseRevision: number, resultId: string, signal?: AbortSignal) {
  return request<CaseWorkspace>(url + "/hint", {
    method: "POST", csrf, signal, body: { exercise_revision: exerciseRevision, result_id: resultId },
  });
}

export function SnapshotEvidence({ investigation, busy, onInspect }: {
  investigation: CaseWorkspace; busy: boolean; onInspect: (id: string) => Promise<boolean>;
}) {
  const [open, setOpen] = useState<string | null>(null);
  async function toggle(id: CaseWorkspace["evidence"][number]["id"]) {
    if (open === id) {
      setOpen(null);
    } else if (investigation.inspected.includes(id) || await onInspect(id)) {
      setOpen(id);
    }
  }

  return <section className="case-evidence" aria-labelledby="snapshot-heading">
    <h3 id="snapshot-heading">Inspect the snapshot</h3>
    <p>Choose a resource to inspect. Opening evidence counts as independent investigation.</p>
    <ul>{investigation.evidence.map((item) => {
      const expanded = open === item.id;
      return <li key={item.id}>
        <button type="button" className="case-resource" data-testid={`case-inspect-${item.id}`}
          aria-expanded={expanded} aria-controls={`case-snapshot-${item.id}`}
          onClick={() => void toggle(item.id)} disabled={busy}>
          <span>{item.title}</span>
          <span className="case-resource-status">{investigation.inspected.includes(item.id) ? "Inspected" : "Inspect"} <span aria-hidden="true">{expanded ? "▴" : "▾"}</span></span>
        </button>
        <div id={`case-snapshot-${item.id}`} hidden={!expanded}>{expanded && <pre tabIndex={0}
          aria-label={item.title} data-testid={`case-snapshot-${item.id}`}>{item.content}</pre>}</div>
      </li>;
    })}</ul>
  </section>;
}

export function CaseHint({ investigation, resultId, busy, onHint }: {
  investigation: CaseWorkspace; resultId: string; busy: boolean; onHint: () => void;
}) {
  const shown = investigation.hints.find((hint) => hint.result_id === resultId);
  return <aside className="case-hint" aria-label="Coaching for the latest miss">
    {shown ? <div role="status" data-testid="case-shown-hint"><strong>Hint for this miss</strong><p>{shown.text}</p></div>
      : <><p>A hint will be recorded with your next check.</p><button className="button secondary"
        data-testid="case-hint" onClick={onHint} disabled={busy}>Get a targeted hint</button></>}
  </aside>;
}

const outcomeLabels: Record<CaseRecord["outcome"], string> = {
  first_unassisted: "First check passed without a hint",
  unassisted_repair: "Passed after repair without a hint",
  hinted_repair: "Passed after repair with a hint",
  practice_pass: "Repeat practice pass",
  miss: "Repair still needed",
};

export function CaseResultRecord({ record, exerciseId }: { record: CaseRecord; exerciseId: string }) {
  const outcome = record.outcome === "practice_pass" && exerciseId !== serviceCaseId ? "Practice pass" : outcomeLabels[record.outcome];
  const diagnosis = record.diagnoses.find((option) => option.id === record.diagnosis);
  const inspected = record.inspected.map((id) => record.evidence.find((item) => item.id === id)?.title ?? id);
  return <section className="case-record" aria-labelledby="case-record-title">
    <h2 id="case-record-title" data-testid="case-outcome" data-outcome={record.outcome}>{outcome}</h2>
    <dl>
      <div><dt>Submitted diagnosis</dt><dd>{diagnosis?.label ?? "No diagnosis selected"}</dd></div>
      <div><dt>Snapshot evidence inspected</dt><dd data-testid="case-result-inspected">{inspected.join(", ") || "None"}</dd></div>
      <div><dt>Hints used before this check</dt><dd data-testid="case-result-hints">{record.hints.length
        ? <ul>{record.hints.map((hint) => <li key={hint.result_id}>{hint.text}</li>)}</ul> : "None"}</dd></div>
    </dl>
    <details className="submitted-manifest"><summary>View case snapshot · revision {record.fixture_revision}</summary>
      <p>{record.ticket}</p>{record.evidence.map((item) => <div key={item.id}><h3>{item.title}</h3><pre tabIndex={0}>{item.content}</pre></div>)}
    </details>
  </section>;
}
