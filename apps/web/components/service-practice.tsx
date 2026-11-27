import { useState } from "react";
import { ApiError, request } from "../lib/api";
import type { ServicePractice } from "../lib/types";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import { eventLabel, serviceStages } from "./live-lab";
import { TimedReference, workHref, workLabel } from "./practical-coach";

type Choice = "practice" | "retry";
type Props = { runId: string; eventId: string; csrf: string; onSessionError: (error: unknown) => Promise<boolean> };

export function ServicePracticePanel({ runId, eventId, csrf, onSessionError }: Props) {
  const path = `/live-lab/runs/${encodeURIComponent(runId)}/results/${encodeURIComponent(eventId)}/service-practice`;
  const saved = useSavedRecord<ServicePractice>(path, onSessionError);
  const mutation = useSavedMutation(onSessionError);
  const [updated, setUpdated] = useState<ServicePractice | null>(null);
  const [switchTo, setSwitchTo] = useState<Choice | null>(null);
  const [notice, setNotice] = useState("");
  const practice = updated ?? saved.data;
  if (!practice) return saved.error
    ? <p className="notice error" role="alert">{saved.error} <button className="text-button" onClick={saved.retry}>Try again</button></p>
    : <p role="status">Opening linked Service practice…</p>;

  function reviewChanges(latest: ServicePractice) {
    setUpdated(latest);
    setSwitchTo(null);
    setNotice("Your saved work changed. Review the current evidence before continuing.");
  }

  function choose(choice: Choice, confirmed = false) {
    void mutation.run(async signal => {
      const fresh = await request<ServicePractice>(path, {signal});
      if (signal.aborted) return;
      if (JSON.stringify(fresh) !== JSON.stringify(practice)) {
        reviewChanges(fresh);
        return;
      }
      const kind = choice === "retry" ? "practical" : "service-lab";
      const otherWork = fresh.unfinished.filter(work => work.kind !== kind);
      if (otherWork.length && !confirmed) {
        setSwitchTo(choice);
        return;
      }
      if (choice === "retry") {
        window.location.assign("#live-practical");
        return;
      }
      let linked = fresh;
      if (!fresh.service_run_id) {
        const existing = fresh.unfinished.find(work => work.kind === "service-lab");
        try {
          linked = await request<ServicePractice>(path, {method: "POST", csrf, signal, body: {
            expected_service_run_id: existing?.id ?? null,
            ...(confirmed && {confirmed_switch_ids: otherWork.map(work => work.id)}),
          }});
        } catch (error) {
          if (!(error instanceof ApiError) || error.status !== 409) throw error;
          const latest = await request<ServicePractice>(path, {signal});
          if (!signal.aborted) reviewChanges(latest);
          return;
        }
      }
      if (!signal.aborted && linked.service_run_id) {
        window.location.assign("#live-lab/" + encodeURIComponent(linked.service_run_id));
      }
    });
  }

  const { source, state, observation, observations, resolving_result: resolving } = practice;
  const labHref = practice.service_run_id && "#live-lab/" + encodeURIComponent(practice.service_run_id);
  const existing = practice.unfinished.find(work => work.kind === "service-lab");
  return <section className="live-lab-card" aria-label="Linked Service practice">
    <h2>Practice this Service routing miss, then retry</h2>
    <h3>Timed Service routing miss</h3>
    <TimedReference evidence={source} label="Open source practical result" />
    <p>{observation}</p>

    <h3>Guided Service repair lab</h3>
    {state === "available" && <>
      <p>{existing ? "Link this result to your unfinished Service repair lab and continue from its saved step."
        : "Link this result to a guided run to repair the Service and check its endpoints and client access from your terminal."}</p>
      <button className="button primary" disabled={mutation.pending} onClick={() => choose("practice")}>
        {existing ? "Link and resume Service practice" : "Link and start Service practice"}
      </button>
    </>}
    {(state === "resume" || state === "cleanup") &&
      <button className="button primary" disabled={mutation.pending} onClick={() => choose("practice")}>
        {state === "cleanup" ? "Finish Service cleanup" : "Resume linked Service practice"}
      </button>}
    {state === "complete" && <p>The guided run verified Service recovery and cleanup.</p>}
    {state === "abandoned" && <p>The guided run closed after early cleanup.</p>}
    {labHref && <>
      {(state === "complete" || state === "abandoned") && <p><a href={labHref}>Open linked Service run</a></p>}
      {observations.length > 0 ? <ol className="live-lab-events" aria-label="Guided Service observations">
        {observations.map((event, index) => <li key={event.event_id}>
          <a href={labHref + "/" + encodeURIComponent(event.event_id)}>
            {index + 1}. {serviceStages[event.stage as keyof typeof serviceStages]?.name ?? event.stage}
          </a><span>{eventLabel(event)}</span>
        </li>)}
      </ol> : <p>Waiting for the first terminal observation.</p>}
    </>}

    <h3>Timed retry</h3>
    {resolving ? <TimedReference evidence={resolving} label="Open resolving timed result" />
      : <p>A later timed submission can demonstrate that Service routing recovered.</p>}
    <button className="button secondary" disabled={mutation.pending} onClick={() => choose("retry")}>View timed practical attempts</button>
    {notice && <p className="notice" role="status">{notice}</p>}
    {mutation.error && <p className="notice error" role="alert">{mutation.error}</p>}
    {switchTo && <aside className="coach-activity" aria-label="Unfinished work">
      <h3>Your unfinished work</h3>
      <ul>{practice.unfinished.map(work => <li key={work.id}><a href={workHref(work)}>{workLabel(work)}</a></li>)}</ul>
      <p>{switchTo === "retry" ? "Switch to timed practical attempts?" : "Switch to the guided Service repair lab?"} You can return to your saved work here.</p>
      <button className="button secondary" disabled={mutation.pending} onClick={() => choose(switchTo, true)}>Switch activity</button>
      <button className="text-button" disabled={mutation.pending} onClick={() => setSwitchTo(null)}>Keep my current work</button>
    </aside>}
  </section>;
}
