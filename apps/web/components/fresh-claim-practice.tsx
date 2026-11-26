import { useState } from "react";
import { request } from "../lib/api";
import type { FreshClaimView } from "../lib/types";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";

type Check = FreshClaimView["checks"][number];
type Props = {
  path: string; href: string; offer: boolean; checkNumber?: number;
  outcome: "extra_unsupported" | "missed_supported"; csrf: string;
  onSessionError: (error: unknown) => Promise<boolean>;
};
const classifications: Record<Check["outcome"], string> = {
  first_unassisted: "Correct first unassisted answer",
  correction: "Corrected answer",
  repeat: "Correct on repeat practice",
  incorrect: "Incorrect answer",
};

function Result({ check, href, latest }: { check: Check; href: string; latest: boolean }) {
  return <section className="foundry-answer" aria-label="Fresh claim result">
    <h2>{classifications[check.outcome]}</h2>
    <p>Check {check.number} · Your answer: {check.answer ? "Yes, supported" : "No, unsupported"}</p>
    <p>{check.explanation}</p>
    {!check.correct && latest && <a className="button secondary" href={href}>Correct my answer</a>}
  </section>;
}

export function FreshClaimPractice(props: Props) {
  const saved = useSavedRecord<FreshClaimView>(props.path, props.onSessionError);
  if (!saved.data) return saved.error ? <p className="notice error" role="alert">{saved.error} <button className="text-button" onClick={saved.retry}>Reload fresh practice</button></p>
    : <p role="status">Opening fresh claim practice…</p>;
  return <FreshClaimBody {...props} initial={saved.data} refresh={saved.retry} />;
}

function FreshClaimBody({ path, href, offer, checkNumber, outcome, csrf, onSessionError, initial, refresh }: Props & {
  initial: FreshClaimView; refresh: () => void;
}) {
  const action = useSavedMutation(onSessionError);
  const [view, setView] = useState(initial);
  const [answer, setAnswer] = useState<boolean | null>(null);
  const checkHref = (number: number) => href + "/checks/" + number;

  function start() {
    void action.run(async signal => {
      const next = await request<FreshClaimView>(path, { method: "POST", csrf, signal, body: {} });
      if (signal.aborted) return;
      if (!next.item || !next.practice_id) throw new Error("The assignment could not be confirmed. Reload fresh practice.");
      if (offer) window.location.assign(href);
      else setView(next);
    });
  }

  function submit(expected: number) {
    if (answer === null) return;
    void action.run(async signal => {
      const next = await request<FreshClaimView>(path + "/checks", { method: "POST", csrf, signal,
        body: { answer, expected_checks: expected } });
      if (signal.aborted) return;
      const confirmed = next.checks.find(check => check.number === expected + 1);
      if (!confirmed || confirmed.answer !== answer) throw new Error("The answer could not be confirmed. Reopen the saved checks before trying again.");
      window.location.assign(checkHref(confirmed.number));
    });
  }

  const error = action.error && <p className="notice error" role="alert">{action.error} <button className="text-button" onClick={refresh}>Reload fresh practice</button></p>;
  const selected = checkNumber === undefined ? undefined : view.checks.find(check => check.number === checkNumber);
  if (checkNumber !== undefined && !selected) {
    return <p role="alert">This check is unavailable for this practice. <a href={href}>Open fresh claim practice</a></p>;
  }
  if (offer || !view.item) return <section aria-label="Optional fresh claim practice">
    <h2>Practice with another passage</h2>
    {view.item ? <a className="button secondary" href={href}>Reopen fresh claim practice</a> : <>
      <p>{outcome === "extra_unsupported"
        ? "Use another passage to check whether its wording supports the claim before selecting it."
        : "Use another passage to look for wording that supports a claim you might otherwise leave out."}</p>
      <button className="button secondary" disabled={action.pending} onClick={start}>Try one fresh claim</button>
    </>}
    {error}
  </section>;

  const latest = view.checks.at(-1);
  const item = view.item;
  return <section aria-label="Fresh claim practice">
    <p>Local knowledge practice · Item <code>{item.id}</code> · Revision {item.revision}
      {view.prior_exposure && " · Previously seen item"}</p>
    <dl className="foundry-fields"><div><dt>Practice passage</dt><dd>{item.passage}</dd></div>
      <div><dt>Claim to check</dt><dd>{item.claim}</dd></div></dl>
    {selected ? <Result check={selected} href={href} latest={selected.number === latest?.number} />
      : latest?.correct ? <p>{classifications[latest.outcome]} · <a href={checkHref(latest.number)}>Open saved fresh claim result</a></p>
        : <form className="foundry-form" onSubmit={event => { event.preventDefault(); submit(view.checks.length); }}>
          <fieldset disabled={action.pending || action.conflict}><legend>Does this passage support the claim?</legend>
            <label><input type="radio" name="fresh-claim-answer" checked={answer === true} onChange={() => setAnswer(true)} /> Yes, the passage supports the claim</label>
            <label><input type="radio" name="fresh-claim-answer" checked={answer === false} onChange={() => setAnswer(false)} /> No, the passage does not support the claim</label>
          </fieldset>
          <button className="button primary" disabled={answer === null || action.pending || action.conflict}>Check answer</button>
        </form>}
    {error}
    {view.checks.length > 0 && <nav aria-label="Fresh claim check history"><h3>Saved fresh claim checks</h3>
      <ul>{view.checks.map(check => <li key={check.number}><a href={checkHref(check.number)} aria-current={selected?.number === check.number ? "page" : undefined}>
        Open check {check.number}</a> · {classifications[check.outcome]}</li>)}</ul>
    </nav>}
  </section>;
}
