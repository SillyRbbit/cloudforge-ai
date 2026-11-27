"use client";

import { useState } from "react";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import type { AI103CoachView, AI103CoachCommand, AI103Activity, AI103PlannedBlock } from "../lib/types";
import { calendarDate } from "./learning";

type Controls = { csrf: string; onSessionError: (error: unknown) => Promise<boolean> };
type Props = Controls & {
  enrollmentId: string; scope: string; recheck?: string; onPlanChanged: () => void;
};
type Command = Pick<AI103CoachCommand, "command" | "scheduled_date" | "weekly_minutes" | "block_id">;

function Deadline({ activity }: { activity: AI103Activity }) {
  return activity.deadline_at && <p>Deadline <time dateTime={activity.deadline_at}>
    {new Date(activity.deadline_at).toLocaleString()}</time></p>;
}

export function PlannedCoachBlocks({ blocks, finish, busy }: {
  blocks: AI103PlannedBlock[]; finish?: (id: string) => void; busy?: boolean;
}) {
  if (!blocks.length) return null;
  return <section aria-label="Planned coach blocks"><h3>Planned coach blocks</h3>
    <ul className="ai103-blocks">{blocks.map(block => <li key={block.id}>
      <strong>{block.activity.title}</strong>
      <p><time dateTime={block.scheduled_date}>{calendarDate(block.scheduled_date)}</time> · 15 minutes</p>
      <p>{block.activity.reason}</p>
      <div className="button-row"><a href={block.activity.href}>Open planned activity</a>
        {block.activity.evidence_href && <a href={block.activity.evidence_href}>Open supporting result</a>}
        {finish && <button type="button" className="text-button" disabled={busy}
          onClick={() => finish(block.id)}>Finish study block</button>}
      </div>
    </li>)}</ul>
  </section>;
}

export function AI103CourseCoach(props: Props) {
  const query = new URLSearchParams({ scope: props.scope });
  if (props.recheck) query.set("recheck", props.recheck);
  const path = "/enrollments/" + encodeURIComponent(props.enrollmentId) + "/coach?" + query;
  const saved = useSavedRecord<AI103CoachView>(path, props.onSessionError);
  return <section className="panel overlay-card ai103-coach" aria-label="Coach my next 15 minutes">
    {props.recheck ? <h1>Coach me after my criterion recheck</h1> : <h2>Coach my next 15 minutes</h2>}
    {saved.data ? <CoachControls {...props} initial={saved.data} path={path} refresh={saved.retry} />
      : saved.error ? <div role="alert" className="notice error">{saved.error} <button className="text-button" onClick={saved.retry}>Reload coach</button>
        {(props.scope !== "course" || props.recheck) && <> · <a href={"#enrollments/" + encodeURIComponent(props.enrollmentId)}>Open course coach</a></>}</div>
      : <p role="status">Loading your saved learning evidence…</p>}
  </section>;
}

function CoachControls({ initial, path, scope, enrollmentId, recheck, csrf, onSessionError, onPlanChanged, refresh }: Props & {
  initial: AI103CoachView; path: string; refresh: () => void;
}) {
  const [view, setView] = useState(initial);
  const [planning, setPlanning] = useState(false);
  const [notice, setNotice] = useState("");
  const action = useSavedMutation(onSessionError);
  const busy = action.pending || action.conflict;
  const { active, recommendation, unfinished } = view;
  const root = "#enrollments/" + encodeURIComponent(enrollmentId);
  const finish = recommendation.kind === "finish_recheck";
  const terminal = finish || recommendation.kind === "complete";
  const current = active?.href === recommendation.href && active.evidence_href === recommendation.evidence_href;
  const booked = view.blocks.find(({ activity }) => activity.kind === recommendation.kind &&
    activity.href === recommendation.href && activity.evidence_href === recommendation.evidence_href);
  const switching = !!active || !!(unfinished &&
    (unfinished.href !== recommendation.href || unfinished.evidence_href !== recommendation.evidence_href));

  function send(command: Command) {
    setNotice("");
    void action.run(async signal => {
      const next = await request<AI103CoachView>(path, { method: "POST", csrf, signal,
        body: { ...command, decision_key: view.decision_key, session_revision: view.session_revision } });
      if (signal.aborted) return;
      setView(next);
      if (command.command === "start" || command.command === "switch") {
        if (!next.active) throw new Error("The activity could not be confirmed. Reload the coach to see your saved session.");
        window.location.assign(next.active.href);
      } else if (command.command === "end") {
        setNotice("Coaching session ended.");
      } else if (command.command === "defer") {
        setPlanning(false);
        setNotice("Review deferred for this session. Its study plan date is unchanged.");
      } else {
        onPlanChanged();
        if (command.command === "plan") {
          setPlanning(false);
          setNotice("Study block saved to your plan.");
        } else if (command.command === "budget") {
          setNotice("Weekly budget saved.");
        } else {
          setNotice("Study block finished.");
        }
      }
    });
  }

  return <>
    {recheck && <p><a href={recheck}>Open this recheck result</a></p>}
    <label>Coaching focus<select value={scope} disabled={action.pending} onChange={event =>
      window.location.assign(root + "/coach/" + encodeURIComponent(event.target.value))}>
      {!view.scopes.some(s => s.id === "course") && <option value="course">Entire course</option>}
      {view.scopes.map(s => <option key={s.id} value={s.id}>{s.title}</option>)}
    </select></label>
    <section className="ai103-recommendation" aria-label="Recommended activity">
      <h3>{recommendation.title}</h3><p>{recommendation.reason}</p>
      <Deadline activity={recommendation} />
      {recommendation.evidence_href && <p><a href={recommendation.evidence_href}>Open supporting result</a></p>}
      {recommendation.criterion_practice_href && <p><a href={recommendation.criterion_practice_href}>Practice the criterion I missed</a></p>}
      <div className="button-row">
        {terminal ? <a className="button primary" href={recommendation.href}>{finish ? "Finish this recheck" : "View course progress"}</a>
          : !current && <button className="button primary" disabled={busy}
            onClick={() => send({ command: switching ? "switch" : "start" })}>
            {switching ? "Switch to recommendation" : "Start recommended activity"}
          </button>}
        {!terminal && !booked && !planning && <button className="button secondary" disabled={busy}
          onClick={() => { setNotice(""); setPlanning(true); }}>Plan for later</button>}
        {view.can_defer && <button className="text-button" disabled={busy} onClick={() => send({ command: "defer" })}>Defer for this session</button>}
      </div>
      {booked && <p>Planned for <time dateTime={booked.scheduled_date}>{calendarDate(booked.scheduled_date)}</time>.</p>}
    </section>
    {active && <section aria-label="Current coaching session"><h3>Current coaching session</h3>
      <p>{active.title}</p><Deadline activity={active} />
      <div className="button-row"><a className="button secondary" href={active.href}>Resume coached activity</a>
        {!current && active.evidence_href && <a href={active.evidence_href}>Open session evidence</a>}
        <button className="text-button" disabled={busy} onClick={() => send({ command: "end" })}>End coaching session</button></div>
    </section>}
    {!active && view.has_deferrals && <button className="text-button" disabled={busy}
      onClick={() => send({ command: "end" })}>End coaching session</button>}
    {unfinished && unfinished.href !== active?.href && <section aria-label="Unfinished work"><h3>Unfinished work</h3>
      <p>{unfinished.title}</p><Deadline activity={unfinished} />
      <a href={unfinished.href}>{unfinished.kind === "study_lesson" ? "Resume unfinished lesson"
        : unfinished.kind === "resume_lab" ? "Resume unfinished Foundry lab" : "Resume unfinished assessment"}</a>
    </section>}
    {planning && <PlanOffer view={view} busy={busy} send={send} cancel={() => { setPlanning(false); setNotice(""); }} />}
    {notice && <p role="status">{notice}</p>}
    {action.error && <p role="alert" className="notice error">{action.error} <button className="text-button" onClick={refresh}>Reload coach</button></p>}
    <PlannedCoachBlocks blocks={view.blocks} busy={busy} finish={id => send({ command: "finish_block", block_id: id })} />
  </>;
}

function PlanOffer({ view, busy, send, cancel }: {
  view: AI103CoachView; busy: boolean; send: (command: Command) => void; cancel: () => void;
}) {
  const [budget, setBudget] = useState(view.weekly_minutes ? String(view.weekly_minutes) : "");
  const [chosen, setChosen] = useState("");
  const dates = Object.keys(view.dates).sort();
  const day = dates.includes(chosen) ? chosen : dates[0];
  const budgetEdited = Number(budget) !== view.weekly_minutes;
  return <section className="ai103-plan-offer" aria-label="Plan for later"><h3>Plan for later</h3>
    <form onSubmit={event => { event.preventDefault(); send({ command: "budget", weekly_minutes: Number(budget) }); }}>
      <label>Weekly budget in minutes<input type="number" min={15} max={600} step={1} inputMode="numeric" required
        value={budget} disabled={busy} onChange={event => setBudget(event.target.value)} /></label>
      <button className="button secondary" disabled={busy || !budgetEdited}>Save weekly budget</button>
    </form>
    {!!dates.length && <label>Study block date<select value={day} disabled={busy || budgetEdited} onChange={e => setChosen(e.target.value)}>
      {dates.map(date => <option key={date} value={date}>{calendarDate(date)}</option>)}
    </select></label>}
    <p>{(day && view.dates[day]) || view.date_reason}</p>
    <div className="button-row">{day && <button className="button primary" disabled={busy || budgetEdited}
      onClick={() => send({ command: "plan", scheduled_date: day })}>Accept study block</button>}
      <button className="text-button" disabled={busy} onClick={cancel}>Skip</button></div>
  </section>;
}
