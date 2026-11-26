import { useState } from "react";
import { ApiError, request } from "../lib/api";
import type { StoragePractice } from "../lib/types";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import { attemptLabel, practicalOutcomes, resultHref, workHref, workLabel } from "./practical-coach";

type Choice = "link" | "resume" | "retry";
type SessionError = (error: unknown) => Promise<boolean>;

const guidance: Record<StoragePractice["state"], string> = {
  available: "Link this timed result to guided practice replacing a Pod and reading its marker from the original volume.",
  resume: "Continue the linked storage run from its saved step.",
  cleanup: "The linked run is waiting for storage cleanup. Open the run to verify cleanup in the terminal.",
  complete: "Guided practice verified that the replacement Pod read the original marker from the same bound volume. You can revisit the evidence or choose a timed attempt.",
  abandoned: "The linked run closed after early cleanup. Its recorded observations are available below.",
  resolved: "A later timed submission passed the storage requirement. Open that submission to see the evidence.",
  superseded: "A newer timed submission also missed the storage requirement. Open the newer finding to practice it.",
};

export function StoragePracticePanel({ runId, eventId, csrf, onSessionError }: {
  runId: string; eventId: string; csrf: string; onSessionError: SessionError;
}) {
  const path = `/live-lab/runs/${encodeURIComponent(runId)}/results/${encodeURIComponent(eventId)}/storage-practice`;
  const saved = useSavedRecord<StoragePractice>(path, onSessionError);
  const mutation = useSavedMutation(onSessionError);
  const [updated, setUpdated] = useState<StoragePractice | null>(null);
  const [switchTo, setSwitchTo] = useState<Choice | null>(null);
  const [notice, setNotice] = useState("");
  const practice = updated ?? saved.data;
  if (!practice) return saved.error
    ? <p className="notice error" role="alert">{saved.error} <button className="text-button" onClick={saved.retry}>Try again</button></p>
    : <p role="status">Opening storage practice…</p>;

  function changed(view: StoragePractice) {
    setUpdated(view);
    setSwitchTo(null);
    setNotice("Your saved work changed. Review the current evidence before continuing.");
  }

  function choose(choice: Choice, confirmed = false) {
    void mutation.run(async signal => {
      const fresh = await request<StoragePractice>(path, {signal});
      if (signal.aborted) return;
      if (JSON.stringify(fresh) !== JSON.stringify(practice)) {
        changed(fresh);
        return;
      }
      const kind = choice === "retry" ? "practical" : "storage-lab";
      if (!confirmed && fresh.unfinished.some(item => item.kind !== kind)) {
        setSwitchTo(choice);
        return;
      }
      if (choice === "retry") {
        window.location.assign("#live-practical");
        return;
      }
      let current = fresh;
      if (choice === "link" && fresh.state === "available") {
        try {
          current = await request<StoragePractice>(path, {method: "POST", csrf, signal,
            body: {expected_storage_run_id: fresh.unfinished.find(work => work.kind === "storage-lab")?.id ?? null}});
        } catch (reason) {
          if (!(reason instanceof ApiError) || reason.status !== 409) throw reason;
          const latest = await request<StoragePractice>(path, {signal});
          if (!signal.aborted) changed(latest);
          return;
        }
        if (signal.aborted) return;
      }
      if (current.storage_run_id && (current.state === "resume" || current.state === "cleanup")) {
        window.location.assign("#storage-lab/" + encodeURIComponent(current.storage_run_id));
      } else {
        changed(current);
      }
    });
  }

  const { source, state, resolving_result: resolving } = practice;
  const storageHref = practice.storage_run_id && "#storage-lab/" + encodeURIComponent(practice.storage_run_id);
  const availableRun = practice.unfinished.find(work => work.kind === "storage-lab");
  return <section className="live-lab-card" aria-label="Linked storage practice">
    <h2>Practice this storage miss, then retry</h2>
    <p><a href={resultHref(source.run_id, source.event_id)}>Open source practical result</a> · {source.variant} · {attemptLabel(source.attempt_number)}</p>
    <p>Timed result · {source.score}/{source.total} · {source.assisted ? "Hint requested" : "No hint requested"}</p>
    <p>{guidance[state]}</p>
    {notice && <p role="status">{notice}</p>}
    {mutation.error && <p role="alert" className="notice error">{mutation.error}</p>}

    {state === "available" && <>
      <p>{availableRun ? "Your unfinished storage run will be linked to this result." : "Accept to create a guided storage run for this result. You start the cluster steps from your terminal."}</p>
      <button className="button primary" disabled={mutation.pending} onClick={() => choose("link")}>
        {availableRun ? "Link and resume storage practice" : "Link and start storage practice"}
      </button>
    </>}
    {(state === "resume" || state === "cleanup") && <button className="button primary" disabled={mutation.pending} onClick={() => choose("resume")}>
      {state === "cleanup" ? "Finish storage cleanup" : "Resume linked storage practice"}
    </button>}
    {resolving && <p><a href={resultHref(resolving.run_id, resolving.event_id)}>Open resolving timed result</a>
      <br />{attemptLabel(resolving.attempt_number)} · {resolving.score}/{resolving.total} · {practicalOutcomes[resolving.outcome]} · {resolving.assisted ? "Hint requested" : "No hint requested"}</p>}
    {state === "superseded" && <p><a href={resultHref(practice.latest_result.run_id, practice.latest_result.event_id) + "/storage-practice"}>Open latest storage miss</a></p>}
    {storageHref && <div className="button-row">
      {practice.replacement_event_id && <a href={storageHref + "/" + encodeURIComponent(practice.replacement_event_id)}>Review verified marker readback</a>}
      {practice.cleanup_event_id && <a href={storageHref + "/" + encodeURIComponent(practice.cleanup_event_id)}>Review cleanup evidence</a>}
      {state !== "resume" && state !== "cleanup" && <a href={storageHref}>Open linked storage run</a>}
    </div>}
    {state === "complete" && <button className="button secondary" disabled={mutation.pending} onClick={() => choose("retry")}>View timed practical attempts</button>}
    {switchTo && <aside className="coach-activity" aria-label="Unfinished work">
      <h3>Your unfinished work</h3>
      <ul>{practice.unfinished.map(work => <li key={work.id}><a href={workHref(work)}>{workLabel(work)}</a></li>)}</ul>
      <p>{switchTo === "retry" ? "Switch to timed practical attempts?" : "Switch to the linked storage practice?"} You can resume your saved work here.</p>
      <div className="button-row">
        <button className="button secondary" disabled={mutation.pending} onClick={() => choose(switchTo, true)}>Switch activity</button>
        <button className="text-button" disabled={mutation.pending} onClick={() => setSwitchTo(null)}>Keep my current work</button>
      </div>
    </aside>}
  </section>;
}
