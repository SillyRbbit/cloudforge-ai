import { useEffect, useState } from "react";
import type { LiveLabRun } from "../lib/types";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import type { LiveLabRoute } from "./live-lab";
import { PracticalCoaching, practicalOutcomes, practicalRequirements, resultHref } from "./practical-coach";

import { ServicePracticePanel } from "./service-practice";
import { StoragePracticePanel } from "./storage-practice";

type Open = (route: LiveLabRoute | null) => void;
type SessionError = (error: unknown) => Promise<boolean>;
type Practical = NonNullable<LiveLabRun["practical"]>;
type Result = NonNullable<Practical["result"]>;
type LabEvent = LiveLabRun["events"][number];
const collection = "/live-lab/runs";
const listing = collection + "?lab_type=practical";
const stepTitles: Record<string, string> = {prepare: "Prepare the namespace", preflight: "Check prerequisites", setup: "Set up the practical", cleanup: "Verify cleanup"};
const date = (iso: string) => new Date(iso).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "medium"});
const eventTitles: Record<string, string> = {preflight: "Cluster checks", setup: "Starting evidence", hint: "Hint requested", submit: "Submitted result", cleanup: "Cleanup evidence"};
function title(event: LabEvent) {
  if (event.status === "expired") return "Deadline reached";
  return (eventTitles[event.stage] ?? event.stage) + (event.status === "blocked" ? " · blocked" : "");
}

function stateLabel(p: Practical) {
  if (p.result) return p.result.outcome ? practicalOutcomes[p.result.outcome] : "Submitted result";
  return {preparing: "Awaiting setup", running: "In progress", submitted: "Submitted", expired: "Time expired", abandoned: "Closed early"}[p.state];
}

function LoadStatus({error, retry}: {error: string; retry: () => void}) {
  return error ? <p className="notice error" role="alert">{error} <button className="text-button" onClick={retry}>Try again</button></p>
    : <p role="status">Opening your practical…</p>;
}

function Rows({runs, onOpen}: {runs: LiveLabRun[]; onOpen: Open}) {
  return <ul className="live-lab-runs">{runs.map(run => {
    const p = run.practical;
    if (!p) return null;
    return <li key={run.id}><div><strong>Attempt {p.attempt_number} · {stateLabel(p)}</strong>
      <p>{date(run.created_at)} · {run.next_stage === "cleanup" ? "Cleanup pending" : run.events.some(e => e.stage === "cleanup" && e.status === "verified") ? "Cleanup verified" : "Saved attempt"}</p></div>
      <div className="button-row"><button className="button secondary" onClick={() => onOpen({labId: run.id, eventId: null})}>Open attempt {p.attempt_number}</button>
        {p.result && <button className="text-button" onClick={() => onOpen({labId: run.id, eventId: p.result!.event_id})}>Review result {p.attempt_number}</button>}</div></li>;
  })}</ul>;
}

export function PracticalHistory({onOpen, onSessionError}: {onOpen: Open; onSessionError: SessionError}) {
  const saved = useSavedRecord<{runs: LiveLabRun[]}>(listing, onSessionError);
  return <section className="live-lab-card" aria-label="Timed live practical history"><h2>Timed live practical history</h2>
    {saved.data ? saved.data.runs.length ? <Rows runs={saved.data.runs} onOpen={onOpen} /> : <p>Your optional practical attempts will appear here.</p>
      : <LoadStatus error={saved.error} retry={saved.retry} />}
    <button className="text-button" onClick={() => onOpen(null)}>Open timed live practical</button>
  </section>;
}

function List({csrf, onOpen, onSessionError}: {csrf: string; onOpen: Open; onSessionError: SessionError}) {
  const list = useSavedRecord<{runs: LiveLabRun[]}>(listing, onSessionError);
  const mutation = useSavedMutation(onSessionError);
  if (!list.data) return <LoadStatus error={list.error} retry={list.retry} />;
  const runs = list.data.runs;
  const unfinished = runs.find(run => run.next_stage !== null);
  function start() {
    void mutation.run(async signal => {
      const created = await request<LiveLabRun>(collection, {method: "POST", csrf, signal,
        body: {lab_type: "practical", previous_run_id: runs[0]?.id}});
      if (!signal.aborted) onOpen({labId: created.id, eventId: null});
    });
  }
  return <><section className="live-lab-card"><h2>{unfinished ? "Continue your practical" : "Before you start"}</h2>
    <p>Use the approved disposable cluster in your local terminal. The server starts the 20-minute clock when setup succeeds. You get one graded submission per attempt.</p>
    {unfinished ? <button className="button primary" onClick={() => onOpen({labId: unfinished.id, eventId: null})}>Resume practical</button>
      : <button className="button primary" disabled={mutation.pending} onClick={start}>{runs.length ? "Start another practical" : "Start timed practical"}</button>}
    {mutation.error && <p className="notice error" role="alert">{mutation.error}</p>}</section>
    {runs.length > 0 && <section className="live-lab-card"><h2>Your attempts</h2><Rows runs={runs} onOpen={onOpen} /></section>}</>;
}

function Clock({p, refresh}: {p: Practical; refresh: () => void}) {
  const [remaining, setRemaining] = useState<number | null>(null);
  useEffect(() => {
    if (!p.adapter_available || p.state !== "running" || !p.server_now || !p.deadline_at) return;
    const start = performance.now();
    const windowMs = Date.parse(p.deadline_at) - Date.parse(p.server_now);
    let timer: number | undefined;
    const tick = () => {
      const seconds = Math.max(0, Math.ceil((windowMs - (performance.now() - start)) / 1000));
      setRemaining(seconds);
      if (!seconds) {window.clearInterval(timer); refresh();}
    };
    timer = window.setInterval(tick, 500); tick();
    return () => window.clearInterval(timer);
  }, [p.adapter_available, p.state, p.server_now, p.deadline_at, refresh]);
  if (!p.deadline_at) return <p>The clock starts after successful setup.</p>;
  return <div>{p.adapter_available && p.state === "running" && remaining !== null && <p><strong role="timer">{Math.floor(remaining / 60)}:{String(remaining % 60).padStart(2, "0")} remaining</strong></p>}
    <p>Submission deadline · <time dateTime={p.deadline_at}>{date(p.deadline_at)}</time></p></div>;
}

function AttemptDetails({p, fixtureRevision}: {p: Practical; fixtureRevision: number}) {
  return <><p>Attempt {p.attempt_number} · Scenario {p.variant} · Fixture revision {fixtureRevision}</p>
    <p className="small-note">Lab adapter · <code>{p.adapter_id}</code> · Revision {p.adapter_revision}</p></>;
}

function Grade({result, onLesson}: {result: Result; onLesson: (id: string) => void}) {
  const score = result.score != null && result.total != null
    ? `${result.score} / ${result.total} requirements met`
    : result.score != null ? `${result.score} requirements met` : "Score unavailable";
  return <section aria-label="Practical assessment result"><h2>{result.outcome ? practicalOutcomes[result.outcome] : "Recorded practical findings"}</h2>
    <p><strong>{score}</strong>{result.checked_at && <> · Checked {date(result.checked_at)}</>}</p>
    <ul>{result.requirements.map(row => <li key={row.id}><strong>{practicalRequirements[row.id]} · {row.passed ? "Met" : "Missed"}</strong>
      <p>{row.feedback}</p><button className="text-button" onClick={() => onLesson(row.review_lesson_id)}>Review {practicalRequirements[row.id].toLowerCase()} lesson</button></li>)}</ul>
  </section>;
}

function Evidence({event}: {event: LabEvent}) {
  const fields = Object.entries(event.fields).filter(([, value]) => value != null);
  const label = event.status === "assisted" ? "Assistance record" : event.status === "expired" ? "Server deadline" : event.status === "blocked" ? "Blocked check" : "Live cluster evidence";
  return <section aria-label="Practical observations"><h2>{title(event)}</h2><p>{date(event.at)} · {label}</p>
    {event.reason && <p>Finding · {event.reason.replaceAll("_", " ")}</p>}
    <dl>{fields.map(([key, value]) => <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{Array.isArray(value) ? value.join(", ") || "None" : typeof value === "boolean" ? value ? "Yes" : "No" : String(value)}</dd></div>)}</dl></section>;
}

function Command({id, command}: {id: string; command: string}) {
  if (!/^[a-f0-9-]{36}$/.test(id)) return null;
  return <pre aria-label="Terminal command"><code>{`.venv/bin/python scripts/cka-live-lab.py ${id} ${command}`}</code></pre>;
}

function Saved({route, csrf, onOpen, onLesson, onSessionError}: {route: LiveLabRoute; csrf: string; onOpen: Open; onLesson: (id: string) => void; onSessionError: SessionError}) {
  const path = collection + "/" + encodeURIComponent(route.labId);
  const saved = useSavedRecord<LiveLabRun>(path, onSessionError);
  const mutation = useSavedMutation(onSessionError);
  const run = saved.data;
  if (!run) return <LoadStatus error={saved.error} retry={saved.retry} />;
  const p = run.practical;
  if (run.lab_type !== "practical" || !p) return <p role="alert">Open this record from its lab in History.</p>;
  const event = route.eventId ? run.events.find(e => e.id === route.eventId) : null;
  const coachEvent = event && (p.result?.event_id === event.id || event.status === "expired");
  const storageMiss = event && p.result?.event_id === event.id && p.result.requirements.some(r => r.id === "volume" && !r.passed);
  const serviceMiss = event && p.result?.event_id === event.id && p.result.requirements.some(r => r.id === "service" && !r.passed);
  if (route.practicalPage === "storage-practice") {
    return storageMiss ? <StoragePracticePanel runId={run.id} eventId={event.id} csrf={csrf} onSessionError={onSessionError} />
      : <p role="alert">This record has no graded storage miss.</p>;
  }
  if (route.practicalPage === "coach" && coachEvent) return <PracticalCoaching runId={run.id} eventId={event.id} practical={p} onSessionError={onSessionError} />;
  if (route.eventId) return <><button className="text-button" onClick={() => onOpen({labId: run.id, eventId: null})}>← Back to attempt</button>
    {event ? <article className="live-lab-card" aria-label="Saved practical record">
      <AttemptDetails p={p} fixtureRevision={run.fixture_revision} />
      {p.result?.event_id === event.id && <><p>{p.assisted ? "Submitted with a requested hint." : "Submitted without a hint."}</p>
        <Grade result={p.result} onLesson={onLesson} /></>}
      {coachEvent && <button className="button secondary" onClick={() => onOpen({labId: run.id, eventId: event.id, practicalPage: "coach"})}>Coach me from my live practical</button>}
      {p.result?.event_id === event.id && p.result.requirements.some(row => row.id === "policy" && !row.passed) &&
        <a className="text-button" href={resultHref(run.id, event.id) + "/policy-practice"}>Practice this NetworkPolicy miss, then retry</a>}
      {serviceMiss && <a className="text-button" href={resultHref(run.id, event.id) + "/service-practice"}>Practice this Service routing miss, then retry</a>}
      {storageMiss && <button className="text-button" onClick={() => onOpen({labId: run.id, eventId: event.id, practicalPage: "storage-practice"})}>Practice this storage miss, then retry</button>}
      <Evidence event={event} /></article> : <p role="alert">This record is unavailable in this attempt.</p>}</>;
  const stage = run.preparation_status === "needed" && run.next_stage === "preflight" ? "prepare" : run.next_stage;
  function hint() {
    void mutation.run(async signal => {
      await request(path + "/hint", {method: "POST", csrf, signal, body: {}});
      if (!signal.aborted) saved.retry();
    });
  }
  return <><section className="live-lab-card" aria-label="Practical ticket"><AttemptDetails p={p} fixtureRevision={run.fixture_revision} />
    <h2>{p.ticket}</h2><ul>{p.success_criteria.map(s => <li key={s}>{s}</li>)}</ul>
    <p><strong>{stateLabel(p)}</strong> · {p.assisted ? "Hint requested" : "No hint requested"}</p><Clock p={p} refresh={saved.retry} />
    {p.state === "expired" && <p>The submission window closed. This attempt has no graded result.</p>}
    {p.hint && <p><strong>Saved hint</strong> · {p.hint}</p>}
    {p.result && <button className="button secondary" onClick={() => onOpen({labId: run.id, eventId: p.result!.event_id})}>Review submitted result</button>}
    </section>
    {stage && !p.adapter_available && <p role="status" className="notice">This attempt requires its recorded lab adapter to continue. You can still open its saved observations below.</p>}
    {stage && p.adapter_available && <section className="live-lab-card" aria-label="Current practical step">
      {stage === "submit" && p.state === "running" ? <><h2>Inspect and submit</h2>
        <p>Inspect the live workload, network and storage in your terminal. Inspection leaves the attempt open.</p>
        <Command id={run.id} command="inspect" /><p>View the submission options, then submit your chosen changes once before the deadline.</p>
        <Command id={run.id} command="submit --help" />
        {!p.assisted && <><p>Requesting a hint marks this attempt as assisted.</p><button className="text-button" disabled={mutation.pending} onClick={hint}>Request a hint</button></>}
      </> : <><h2>{stepTitles[stage] ?? "Check saved state"}</h2>
        <p>{stage === "prepare" ? "Use the local terminal to prepare the isolated namespace for this attempt." : stage === "preflight" ? "Confirm that this cluster can run the practical." : stage === "setup" ? "Run setup when you are ready to begin the timed attempt." : "Remove the resources owned by this attempt and record cleanup before starting another."}</p>
        <Command id={run.id} command={stage} /></>}
      <div className="button-row"><button className="button secondary" onClick={saved.retry}>Refresh observations</button></div>
      {mutation.error && <p role="alert" className="notice error">{mutation.error}</p>}
    </section>}
    {!stage && <button className="button secondary" onClick={() => onOpen(null)}>Return to practical attempts</button>}
    <section className="live-lab-card"><h2>Attempt history</h2>
      {run.events.length ? <ol className="live-lab-events">{run.events.map(e => <li key={e.id}><span>{title(e)}</span>
        <button className="text-button" onClick={() => onOpen({labId: run.id, eventId: e.id})}>Open {title(e).toLowerCase()}</button></li>)}</ol>
        : <p>Waiting for the first terminal observation.</p>}</section></>;
}

export function PracticalPanel({route, csrf, onOpen, onCourse, onLesson, onSessionError}: {route: LiveLabRoute | null; csrf: string; onOpen: Open; onCourse: () => void; onLesson: (id: string) => void; onSessionError: SessionError}) {
  return <div className="live-lab"><button className="text-button back-link" onClick={onCourse}>← Back to CKA course</button>
    <header className="page-heading"><div><h1>Timed live practical</h1><p className="lead">Service access, network isolation and persistent storage on the approved local cluster.</p></div></header>
    {route?.practicalPage === "service-practice" && route.eventId
      ? <ServicePracticePanel runId={route.labId} eventId={route.eventId} csrf={csrf} onSessionError={onSessionError} />
      : route ? <Saved route={route} csrf={csrf} onOpen={onOpen} onSessionError={onSessionError} onLesson={onLesson} /> : <List csrf={csrf} onOpen={onOpen} onSessionError={onSessionError} />}</div>;
}
