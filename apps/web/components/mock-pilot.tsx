import { useEffect, useState } from "react";
import type { components } from "../../../packages/contracts/schema";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";

type Attempt = components["schemas"]["MockView"];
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
  const mutation = useSavedMutation(onSessionError);
  const run = saved.data?.find(item => item.id === id);
  const link = "#cka-mock/" + id;
  const active = run?.tasks.find(item => item.id === task) ?? run?.tasks[0];
  const cmd = (action: string) => `.venv/bin/python scripts/cka_mock_terminal.py ${action} ${id}`;
  function action(start: boolean) {
    void mutation.run(async signal => {
      const item = await request<Attempt>(start ? path + "/" + id + "/start" : path, { method: "POST", csrf, body: {}, signal });
      if (signal.aborted) return;
      if (id === item.id) saved.retry();
      else window.location.hash = "cka-mock/" + item.id;
    });
  }
  return <section className="live-lab-card">
    <a href="#course">Back to CKA course</a>
    <h1>CloudForge CKA mock pilot</h1>
    {mutation.error && <p role="alert">{mutation.error}</p>}
    {saved.error && <p role="alert">{saved.error}</p>}
    {!saved.data && !saved.error && <p role="status">Opening saved attempts…</p>}
    {saved.data && !id && <>
      <p>Four tasks · 100 points · 30 minutes. Prepare a disposable cluster, then start the timer when you are ready.</p>
      <button className="button primary" disabled={mutation.pending} onClick={() => action(false)}>
        {saved.data[0] && !saved.data[0].cleaned ? "Open current attempt" : "Prepare a mock attempt"}</button>
      {saved.data.length > 0 && <><h2>Saved attempts</h2><ul>{saved.data.map(item =>
        <li key={item.id}><a href={"#cka-mock/" + item.id}>{item.state} · {item.id}</a></li>)}</ul></>}
    </>}
    {id && saved.data && !run && <p role="alert">This attempt could not be found. <a href="#cka-mock">Open saved attempts</a></p>}
    {run && <>
      <p>Attempt <code>{run.id}</code> · Fixture {run.fixture_revision} · {run.state}</p>
      {run.state === "preparing" && <><h2>Prepare the environment</h2><p>In the approved operator terminal, run setup and refresh this attempt. The timer starts when you select Start.</p><code>{cmd("setup")}</code></>}
      {run.state === "prepared" && <><p>The terminal confirmed the fixtures on the approved cluster.</p>
        <button className="button primary" disabled={mutation.pending} onClick={() => action(true)}>Start 30-minute mock</button></>}
      {run.state === "running" && active && <>
        <Countdown run={run} /><p>Deadline <time dateTime={run.deadline!}>{new Date(run.deadline!).toLocaleString()}</time></p>
        <details><summary>Open your learner terminal</summary>
          <p>In the operator terminal, create a private learner kubeconfig.</p>
          <pre>{'mkdir -p -m 700 "$HOME/.kube"\n' + cmd("access") + ' --output "$HOME/.kube/cloudforge-' + id + '.yaml"'}</pre>
          <p>In a separate learner shell, select that file before running kubectl.</p>
          <pre>{'export KUBECONFIG="$HOME/.kube/cloudforge-' + id + '.yaml"'}</pre>
        </details>
        <nav aria-label="Mock tasks"><ol>{run.tasks.map(item =>
          <li key={item.id}><a aria-current={item.id === active.id ? "step" : undefined} href={link + "/" + item.id}>{item.title} · {item.points} points</a></li>)}</ol></nav>
        <h2>{active.title}</h2><p>{active.request}</p><p>Namespace <code>{run.namespace}</code></p>
        <details><summary>Submit for grading</summary><p>Finish your kubectl changes. Run this command in the operator terminal before the deadline. It withdraws learner access and records the cluster observations. Then refresh this attempt.</p>
          <code>{cmd("submit")}</code></details>
      </>}
      {run.state === "grading" && <><Countdown run={run} /><h2>Submission in progress</h2><p>Refresh to see the result. If the terminal check stopped, resume it before the same deadline.</p>
        <code>{cmd("submit")}</code></>}
      {run.state === "expired" && <p>The deadline passed without a complete grade. No points were awarded.</p>}
      {run.result && <><h2>Saved result · {run.result.points}/{run.result.total}</h2>
        <p>Observed {new Date(run.result.checked_at).toLocaleString()}</p>
        {run.result.findings.map(item => <section key={item.task}><h3>{run.tasks.find(t => t.id === item.task)?.title ?? item.task} · {item.points} points</h3>
          <p>{item.observation}</p><p>{item.explanation}</p></section>)}</>}
      {!run.cleaned && !["running", "grading"].includes(run.state) && <details><summary>Clean up this attempt</summary><code>{cmd("cleanup")}</code></details>}
      {run.cleaned && <p>Terminal cleanup recorded.</p>}
      <p><a href="#cka-mock">All mock attempts</a></p>
    </>}
    {(id || saved.error) && <button className="button secondary" disabled={mutation.pending} onClick={saved.retry}>Refresh attempt</button>}
  </section>;
}
