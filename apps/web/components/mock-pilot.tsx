import { useEffect, useRef, useState } from "react";
import type { components } from "../../../packages/contracts/schema";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";

type Attempt = components["schemas"]["MockView"];
type Availability = components["schemas"]["MockAvailability"];
const path = "/cka/mock-exams";

function Countdown({ run }: { run: Attempt }) {
  const [remaining, setRemaining] = useState<number | null>(null);
  useEffect(() => {
    const elapsed = performance.now();
    const duration = Date.parse(run.deadline!) - Date.parse(run.observed_at);
    const tick = () => setRemaining(Math.max(0, Math.ceil((duration - performance.now() + elapsed) / 1000)));
    tick();
    const interval = window.setInterval(tick, 500);
    return () => window.clearInterval(interval);
  }, [run]);
  return <p role="timer">{remaining === 0 ? "Time expired" : remaining === null ? "Checking time…" :
    `Time remaining · ${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, "0")}`}</p>;
}

export function MockPilot({ id, task, csrf, onSessionError }: {
  id: string; task: string; csrf: string; onSessionError: (reason: unknown) => Promise<boolean>;
}) {
  const saved = useSavedRecord<Attempt[]>(path, onSessionError);
  const availability = useSavedRecord<Availability>(path + "/availability", onSessionError);
  const terminalAvailable = availability.data?.terminal_available === true;
  const mutation = useSavedMutation(onSessionError);
  const run = saved.data?.find(item => item.id === id);
  const [form, setForm] = useState<"A" | "B" | null>(null);
  const current = saved.data?.find(item => !item.cleaned);
  const currentFixture = availability.data?.forms?.some(option => option.fixture_revision === run?.fixture_revision);
  const canOperate = terminalAvailable && currentFixture;
  const link = "#cka-mock/" + id;
  const active = run?.tasks.find(item => item.id === task) ?? run?.tasks[0];
  const heading = useRef<HTMLHeadingElement>(null);
  const showingTicket = canOperate && run?.state === "running" && active?.id === task;
  useEffect(() => {
    if (showingTicket) {
      heading.current?.focus({ preventScroll: true });
      heading.current?.parentElement?.scrollIntoView({ block: "nearest" });
    }
  }, [task, showingTicket]);
  const cmd = (action: string) => `.venv/bin/python scripts/cka_mock_terminal.py ${action} ${id}`;
  function action(start: boolean) {
    if (!start && !form) return;
    void mutation.run(async signal => {
      const item = await request<Attempt>(start ? path + "/" + id + "/start" : path, { method: "POST", csrf, body: start ? {} : { form }, signal });
      if (signal.aborted) return;
      if (id === item.id) saved.retry();
      else window.location.hash = "cka-mock/" + item.id;
    });
  }
  function refresh() {
    saved.retry();
    if (!availability.data) availability.retry();
  }
  return <section className="live-lab-card mock-pilot">
    <a href="#course">Back to CKA course</a>
    <h1>CloudForge CKA mock pilot</h1>
    {mutation.error && <p role="alert">{mutation.error}</p>}
    {saved.error && <p role="alert">{saved.error}</p>}
    {availability.error && <p role="alert">{availability.error}</p>}
    {!availability.data && !availability.error && <p role="status">Checking the local terminal requirement…</p>}
    {availability.data && !terminalAvailable &&
      <p>The local mock requires a file-backed SQLite learner database. Saved attempts are available below.</p>}
    {!saved.data && !saved.error && <p role="status">Opening saved attempts…</p>}
    {saved.data && !id && <>
      <p>Four tickets · 100 points · 30 minutes.</p>
      {terminalAvailable && (current
        ? <a className="button primary" href={"#cka-mock/" + current.id}>Open current attempt</a>
        : <><fieldset className="mock-forms"><legend>Choose a mock form</legend>
          {availability.data?.forms.map(option => <label key={option.form}>
            <input type="radio" name="mock-form" checked={form === option.form}
              onChange={() => setForm(option.form)} />Form {option.form}
          </label>)}
        </fieldset>
          <p>Reserve your form first. A facilitator prepares the cluster. Your timer begins when you select Start.</p>
          <button className="button primary" disabled={!form || mutation.pending} onClick={() => action(false)}>
            {form ? `Reserve Form ${form}` : "Reserve a form"}
          </button></>)}
      {saved.data.length > 0 && <><h2>Saved attempts</h2><ul>{saved.data.map(item =>
        <li key={item.id}><a href={"#cka-mock/" + item.id}>{item.form ? "Form " + item.form : "Unknown form"} · {item.state} · {item.id}</a></li>)}</ul></>}
    </>}
    {id && saved.data && !run && <p role="alert">This attempt could not be found. <a href="#cka-mock">Open saved attempts</a></p>}
    {run && <>
      <p>{run.form ? "Form " + run.form : "Unknown form"} · Attempt <code>{run.id}</code> · Fixture {run.fixture_revision} · {run.state}</p>
      {terminalAvailable && !currentFixture && !run.cleaned && !run.result && run.state !== "expired" &&
        <p>This fixture revision has been retired. Clean up when the attempt is eligible to start a new mock.</p>}
      {canOperate && run.state === "preparing" && <><h2>Prepare the environment</h2><p>In the approved operator terminal, run setup and refresh this attempt. The timer starts when you select Start.</p><code>{cmd("setup")}</code></>}
      {canOperate && run.state === "prepared" && <><p>The terminal confirmed the fixtures on the approved cluster.</p>
        <button className="button primary" disabled={mutation.pending} onClick={() => action(true)}>Start 30-minute mock</button></>}
      {canOperate && run.state === "running" && active && <>
        <div className="mock-clock"><Countdown run={run} /><p>Deadline <time dateTime={run.deadline!}>{new Date(run.deadline!).toLocaleString()}</time></p></div>
        <details><summary>Open your learner terminal</summary>
          <p>In the operator terminal, create a private learner kubeconfig as soon as you start. Kubernetes may prevent a replacement late in the exam.</p>
          <pre>{'mkdir -p -m 700 "$HOME/.kube"\n' + cmd("access") + ' --output "$HOME/.kube/cloudforge-' + id + '.yaml"'}</pre>
          <p>In a separate learner shell, select that file before running kubectl.</p>
          <pre>{'export KUBECONFIG="$HOME/.kube/cloudforge-' + id + '.yaml"'}</pre>
        </details>
        <div className="mock-workspace">
          <nav aria-label="Mock tickets"><ol>{run.tasks.map((item, index) =>
            <li key={item.id}><a aria-current={item.id === active.id ? "step" : undefined} href={link + "/" + item.id}>
              <span>{index + 1}. {item.title}</span>
              {item.id === active.id && <strong>Current ticket</strong>}
            </a></li>)}</ol></nav>
          <section className="mock-instructions" aria-labelledby="mock-ticket-heading">
            <p>Ticket {run.tasks.indexOf(active) + 1} of {run.tasks.length} · {active.points} points</p>
            <h2 id="mock-ticket-heading" ref={heading} tabIndex={-1}>{active.title}</h2>
            <p>{active.request}</p><p>Namespace <code>{run.namespace}</code></p>
          </section>
        </div>
        <details><summary>Submit for grading</summary><p>Finish your kubectl changes. Run this command in the operator terminal before the deadline. It withdraws learner access and records the cluster observations. Then refresh this attempt.</p>
          <code>{cmd("submit")}</code></details>
      </>}
      {canOperate && run.state === "grading" && <><Countdown run={run} /><h2>Submission in progress</h2><p>Refresh to see the result. If the terminal check stopped, resume it before the same deadline.</p>
        <code>{cmd("submit")}</code></>}
      {run.state === "expired" && <p>The deadline passed without a complete grade. No points were awarded.</p>}
      {run.result && <><h2>Saved result · {run.result.points}/{run.result.total}</h2>
        <p>Observed {new Date(run.result.checked_at).toLocaleString()}</p>
        {run.result.findings.map(item => <section key={item.task}><h3>{run.tasks.find(t => t.id === item.task)?.title ?? item.task} · {item.points} points</h3>
          <p>{item.status === "unavailable" && <strong>Grading evidence unavailable. </strong>}{item.observation}</p><p>{item.explanation}</p></section>)}</>}
      {terminalAvailable && !run.cleaned && !["running", "grading"].includes(run.state) && <details><summary>Clean up this attempt</summary><code>{cmd("cleanup")}</code></details>}
      {run.cleaned && <p>Terminal cleanup recorded.</p>}
      <p><a href="#cka-mock">All mock attempts</a></p>
    </>}
    {(id || saved.error || availability.error) && <button className="button secondary" disabled={mutation.pending} onClick={refresh}>Refresh attempt</button>}
  </section>;
}
