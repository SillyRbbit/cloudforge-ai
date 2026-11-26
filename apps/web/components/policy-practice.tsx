import { useState } from "react";
import { request } from "../lib/api";
import type { PolicyPractice } from "../lib/types";
import { useSavedRecord, useSavedMutation } from "../lib/use-saved-record";
import { ExerciseEditor, CheckedManifest } from "./exercise";
import { resultHref, attemptLabel, practicalOutcomes, workHref, workLabel } from "./practical-coach";
import { networkPolicyId } from "./policy-comparison";

type Route = { run: string; event: string; editor: boolean; result: string | null };
type Choice = "practice" | "retry";
type Props = { route: Route; csrf: string; onDraftChange: (changed: boolean) => void; onSessionError: (error: unknown) => Promise<boolean> };

export function readPolicyPracticeRoute(hash: string): Route | null {
  const match = /^#live-practical\/([a-zA-Z0-9-]+)\/([a-zA-Z0-9-]+)\/policy-practice(?:\/(exercise)|\/checks\/([a-zA-Z0-9-]+))?$/.exec(hash);
  return match ? { run: match[1], event: match[2], editor: !!match[3], result: match[4] ?? null } : null;
}

function TimedReference({ evidence, label }: { evidence: PolicyPractice["source"]; label: string }) {
  const details = [
    evidence.attempt_number !== null && attemptLabel(evidence.attempt_number),
    evidence.variant,
    evidence.score !== null && evidence.total !== null && `${evidence.score}/${evidence.total}`,
    evidence.outcome && practicalOutcomes[evidence.outcome],
    evidence.assisted === null ? null : evidence.assisted ? "Hint requested" : "No hint requested",
  ].filter(Boolean);
  return <p><a href={resultHref(evidence.run_id, evidence.event_id)}>{label}</a>
    {details.length > 0 && <> · {details.join(" · ")}</>}</p>;
}

export function PolicyPracticePanel({ route, csrf, onDraftChange, onSessionError }: Props) {
  const path = `/live-lab/runs/${encodeURIComponent(route.run)}/results/${encodeURIComponent(route.event)}/policy-practice`;
  const base = resultHref(route.run, route.event) + "/policy-practice";
  const loaded = useSavedRecord<PolicyPractice>(path, onSessionError);
  const mutation = useSavedMutation(onSessionError);
  const [updated, setUpdated] = useState<PolicyPractice | null>(null);
  const [switchTo, setSwitchTo] = useState<Choice | null>(null);
  const [notice, setNotice] = useState("");
  const practice = updated ?? loaded.data;
  if (!practice) return loaded.error
    ? <div className="notice error" role="alert"><p>{loaded.error}</p><button className="text-button" onClick={loaded.retry}>Try again</button></div>
    : <p role="status">Opening linked NetworkPolicy practice…</p>;

  const { source, observation, exercise_id: exerciseId, accepted, results, resolving_result: resolving } = practice;
  const checkedHref = (id: string) => base + "/checks/" + encodeURIComponent(id);
  const sourceEvidence = <><TimedReference evidence={source} label="Open source practical result" /><p>{observation}</p></>;
  if (exerciseId !== networkPolicyId) return <p role="alert">The original NetworkPolicy exercise is unavailable.</p>;
  if (route.editor || route.result) {
    if (!accepted || (route.result && !results.some(check => check.id === route.result))) {
      return <section className="live-lab-card"><h1>Linked check unavailable</h1>
        <p><a href={base}>Return to linked NetworkPolicy practice</a></p></section>;
    }
    if (route.result) return <>
      <section className="live-lab-card" aria-label="Linked NetworkPolicy practice">
        <a href={base}>Return to linked NetworkPolicy practice</a>
        {sourceEvidence}
        <p><a href={base + "/exercise"}>Reopen current NetworkPolicy draft</a></p>
      </section>
      <CheckedManifest exerciseId={exerciseId} resultId={route.result} csrf={csrf}
        hideBack onBack={() => window.location.assign(base)} onSessionError={onSessionError} />
    </>;
    return <ExerciseEditor exerciseId={exerciseId} csrf={csrf} onDraftChange={onDraftChange} onSessionError={onSessionError}
      repairEvidence={<section className="live-lab-card" aria-label="Timed worker-isolation miss"><h2>Timed worker-isolation miss</h2>
        {sourceEvidence}<p>Submitting this manifest attaches its local check to the saved miss.</p></section>}
      policyPracticeSource={{ run_id: route.run, event_id: route.event }} backLabel="Return to linked NetworkPolicy practice"
      onMap={() => window.location.assign(base)}
      onChecked={id => window.location.assign(checkedHref(id))}
      onResult={id => window.location.assign(results.some(check => check.id === id)
        ? checkedHref(id) : `#exercise/${encodeURIComponent(exerciseId)}/${encodeURIComponent(id)}`)} />;
  }

  function choose(choice: Choice, confirmed = false) {
    void mutation.run(async signal => {
      const latest = await request<PolicyPractice>(path, { signal });
      if (signal.aborted) return;
      if (JSON.stringify(latest) !== JSON.stringify(practice)) {
        setUpdated(latest);
        setSwitchTo(null);
        setNotice("Your saved work changed. Review the updated evidence before continuing.");
        return;
      }
      if (!confirmed && latest.unfinished.some(work => choice === "practice" || work.kind !== "practical")) {
        setSwitchTo(choice);
        return;
      }
      if (choice === "retry") {
        window.location.assign("#live-practical");
        return;
      }
      if (!latest.accepted) {
        await request<PolicyPractice>(path, { method: "POST", body: {}, csrf, signal });
      }
      if (!signal.aborted) window.location.assign(base + "/exercise");
    });
  }

  return <section className="live-lab-card" aria-label="Linked NetworkPolicy practice">
    <h1>Practice this NetworkPolicy miss, then retry</h1>
    <h2>Timed worker-isolation miss</h2>{sourceEvidence}
    <h2>NetworkPolicy manifest practice</h2>
    <p>Use the original networking-02 exercise and your current saved draft. The local grader checks the manifest. A timed submission measures worker isolation on the cluster.</p>
    <button className="button primary" disabled={mutation.pending} onClick={() => choose("practice")}>
      {accepted ? "Resume linked NetworkPolicy practice" : "Link and open NetworkPolicy practice"}
    </button>
    {results.length > 0 && <ul aria-label="Linked manifest checks">{results.map(check => <li key={check.id}>
      <a href={checkedHref(check.id)}>Open manifest check</a> · {check.label} · {check.score}/{check.total}
      <p><time dateTime={check.checked_at}>{new Date(check.checked_at).toLocaleString()}</time> · Exercise revision {check.exercise_revision}
        {" · "}Grader revision {check.grader_revision}{check.reused_result && " · Existing saved check"}</p>
    </li>)}</ul>}
    <h2>Timed retry</h2>
    {resolving ? <TimedReference label="Open resolving timed result" evidence={resolving} />
      : <p>Worker isolation has no resolving timed submission recorded for this miss.</p>}
    <button className="button secondary" disabled={mutation.pending} onClick={() => choose("retry")}>View timed practical attempts</button>
    {mutation.error && <p className="notice error" role="alert">{mutation.error}</p>}
    {notice && <p className="notice" role="status">{notice}</p>}
    {switchTo && <aside className="coach-activity" aria-label="Unfinished work">
      <h3>Your unfinished work</h3>
      <ul>{practice.unfinished.map(work => <li key={work.id}><a href={workHref(work)}>{workLabel(work)}</a></li>)}</ul>
      <p>{switchTo === "retry" ? "Switch to timed practical attempts?" : "Switch to NetworkPolicy practice?"} You can resume your saved work here.</p>
      <button className="button secondary" disabled={mutation.pending} onClick={() => choose(switchTo, true)}>Switch activity</button>
      <button className="text-button" disabled={mutation.pending} onClick={() => setSwitchTo(null)}>Keep my current work</button>
    </aside>}
  </section>;
}
