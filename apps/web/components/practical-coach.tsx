import { useState } from "react";
import type { LiveLabRun, PolicyPractice, PracticalCoach } from "../lib/types";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import { networkPolicyId } from "./policy-comparison";

type Evidence = NonNullable<PracticalCoach["source"]>;
type Activity = NonNullable<PracticalCoach["activity"]> | "practical";
type Unfinished = PracticalCoach["unfinished"][number];
type Practical = NonNullable<LiveLabRun["practical"]>;

export const practicalOutcomes: Record<Evidence["outcome"], string> = {
  first_unassisted: "First unassisted pass", assisted_pass: "Assisted pass",
  retry_pass: "Retry pass", repeat_pass: "Repeat pass", miss: "Requirements to revisit",
};

export const practicalRequirements = {
  service: "Reporting client access", policy: "Worker isolation", volume: "Persistent data",
};

const actions: Record<Activity, string> = {
  "service-lab": "Open guided Service repair lab",
  "network-policy": "Practice this NetworkPolicy miss, then retry",
  "storage-lab": "Practice this storage miss, then retry",
  practical: "View timed practical attempts",
};

const labRoutes = { "service-lab": "#live-lab", "pod-lab": "#pod-lab", "rollout-lab": "#rollout-lab", "storage-lab": "#storage-lab", practical: "#live-practical" };

export function attemptLabel(number: number) {
  const kind = number === 1 ? "first attempt" : number === 2 ? "retry" : "repeat";
  return `Attempt ${number} · ${kind}`;
}

export function resultHref(runId: string, eventId: string) {
  return `#live-practical/${encodeURIComponent(runId)}/${encodeURIComponent(eventId)}`;
}

export function TimedReference({ evidence, label }: { evidence: Omit<PolicyPractice["source"], "prior_exposure">; label: string }) {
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

function EvidenceLinks({ coach }: {coach: PracticalCoach}) {
  const refs = new Map<string, Evidence>();
  for (const ref of [coach.source, coach.evidence, ...coach.resolutions.map(row => row.evidence)]) {
    if (ref) refs.set(ref.event_id, ref);
  }
  return <ul aria-label="Saved practical results">{Array.from(refs.values(), ref => {
    const resolved = coach.resolutions.filter(row => row.evidence.event_id === ref.event_id);
    const supportsMiss = coach.state === "recommended" && coach.evidence?.event_id === ref.event_id;
    let role = ref.event_id === coach.source?.event_id ? "Source result" : "Supporting result";
    if (resolved.length) role = supportsMiss ? "Supporting and resolving result" : "Resolving result";
    return <li key={ref.event_id}>
      <a href={resultHref(ref.run_id, ref.event_id)}>{role} · {attemptLabel(ref.attempt_number)} · {ref.variant}</a>
      <div>{ref.score}/{ref.total} · {practicalOutcomes[ref.outcome]} · {ref.assisted ? "Hint requested" : "No hint requested"}</div>
      {resolved.length > 0 && <p>Resolved · {resolved.map(row => practicalRequirements[row.requirement]).join(", ")}</p>}
    </li>;
  })}</ul>;
}

export function workHref(work: Unfinished) {
  if (work.kind === "coach") return `?coach=${encodeURIComponent(work.id)}#coach`;
  return `${labRoutes[work.kind]}/${encodeURIComponent(work.id)}`;
}

export function workLabel(work: Unfinished) {
  if (work.kind === "coach") return `Resume coach session · ${work.scope ?? "workloads-02"}`;
  return { "pod-lab": "Resume Pod incident lab", "rollout-lab": "Resume Deployment rollout lab", "service-lab": "Resume guided Service repair lab", "storage-lab": "Resume storage persistence lab", practical: "Resume timed practical" }[work.kind];
}

function activityHref(activity: Activity, unfinished: Unfinished[]) {
  if (activity === "network-policy") return `#exercise/${networkPolicyId}`;
  const existing = unfinished.find(work => work.kind === activity);
  return existing && activity !== "practical" ? workHref(existing) : labRoutes[activity];
}

export function PracticalCoaching({runId, eventId, practical, onSessionError}: {
  runId: string; eventId: string; practical: Practical; onSessionError: (error: unknown) => Promise<boolean>;
}) {
  const path = `/live-lab/runs/${encodeURIComponent(runId)}/coach`;
  const saved = useSavedRecord<PracticalCoach>(path, onSessionError);
  const check = useSavedMutation(onSessionError);
  const [updated, setUpdated] = useState<PracticalCoach | null>(null);
  const [notice, setNotice] = useState("");
  const [switchTo, setSwitchTo] = useState<Activity | null>(null);
  const coach = updated ?? saved.data;
  if (!coach) return saved.error
    ? <p role="alert" className="notice error">{saved.error} <button className="text-button" onClick={saved.retry}>Try again</button></p>
    : <p role="status">Checking your saved practical results…</p>;

  function choose(activity: Activity, confirmSwitch = false) {
    void check.run(async signal => {
      const fresh = await request<PracticalCoach>(path, {signal});
      if (signal.aborted) return;
      // A separate terminal or browser tab may have graded an attempt or opened new work.
      if (JSON.stringify(fresh) !== JSON.stringify(coach)) {
        setUpdated(fresh);
        setSwitchTo(null);
        setNotice("Your saved work changed. Review the updated coaching before choosing an activity.");
        return;
      }
      setNotice("");
      if (activity === "network-policy" && fresh.evidence) {
        window.location.assign(resultHref(fresh.evidence.run_id, fresh.evidence.event_id) + "/policy-practice");
        return;
      }
      if (activity === "storage-lab" && fresh.evidence) {
        window.location.assign(resultHref(fresh.evidence.run_id, fresh.evidence.event_id) + "/storage-practice");
        return;
      }
      if (!confirmSwitch && fresh.unfinished.some(work => work.kind !== activity)) setSwitchTo(activity);
      else window.location.assign(activityHref(activity, fresh.unfinished));
    });
  }

  const activity = coach.activity;
  return <section className="live-lab-card" aria-label="Practical coaching">
    <h2>Coach me from my live practical</h2>
    {notice && <p role="status">{notice}</p>}
    {check.error && <p className="notice error" role="alert">{check.error}</p>}
    <p className="coach-reason">{coach.reason}</p>
    {coach.source ? <EvidenceLinks coach={coach} />
      : <p><a href={resultHref(runId, eventId)}>Expiry record · {attemptLabel(practical.attempt_number)} · {practical.variant}</a>
        <br />Ungraded · {practical.assisted ? "Hint requested" : "No hint requested"}</p>}
    <div className="button-row">
      {activity && <button className="button primary" disabled={check.pending} onClick={() => choose(activity)}>{actions[activity]}</button>}
      <button className="button secondary" disabled={check.pending} onClick={() => choose("practical")}>{actions.practical}</button>
    </div>
    {practical.result?.requirements.some(r => r.id === "service" && !r.passed) &&
      <p><a href={resultHref(runId, eventId) + "/service-practice"}>Practice this Service routing miss, then retry</a></p>}
    {practical.result?.requirements.some(r => r.id === "policy" && !r.passed) &&
      (activity !== "network-policy" || coach.evidence?.event_id !== eventId) &&
      <p><a href={resultHref(runId, eventId) + "/policy-practice"}>View NetworkPolicy practice for this result</a></p>}
    {practical.result?.requirements.some(r => r.id === "volume" && !r.passed) &&
      (activity !== "storage-lab" || coach.evidence?.event_id !== eventId) &&
      <p><a href={resultHref(runId, eventId) + "/storage-practice"}>View storage practice for this result</a></p>}
    {coach.unfinished.length > 0 && <aside className="coach-activity" aria-label="Unfinished work">
      <h3>Your unfinished work</h3>
      <ul>{coach.unfinished.map(work => <li key={work.id}><a href={workHref(work)}>{workLabel(work)}</a></li>)}</ul>
      {switchTo && <div><p>{actions[switchTo]} now? You can return to your saved work here.</p>
        <div className="button-row"><button className="button secondary" disabled={check.pending} onClick={() => choose(switchTo, true)}>Switch activity</button>
          <button className="text-button" disabled={check.pending} onClick={() => setSwitchTo(null)}>Keep my current work</button></div></div>}
    </aside>}
  </section>;
}
