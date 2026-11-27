import { useState } from "react";
import type { FreshClaimView } from "../lib/types";
import { useSavedMutation } from "../lib/use-saved-record";

type Check = FreshClaimView["checks"][number];

const classifications: Record<Check["outcome"], string> = {
  first_unassisted: "Correct first unassisted answer",
  correction: "Corrected answer",
  repeat: "Correct on repeat practice",
  incorrect: "Incorrect answer",
};

function Result({ check, href, latest, delayed }: { check: Check; href: string; latest: boolean; delayed: boolean }) {
  return <section className="foundry-answer" aria-label={delayed ? "Delayed claim result" : "Fresh claim result"}>
    <h2>{classifications[check.outcome]}</h2>
    <p>Check {check.number} · Your answer: {check.answer ? "Yes, supported" : "No, unsupported"}</p>
    <p>{check.explanation}</p>
    {delayed && <a className="button secondary" href={href + "/checks/" + check.number + "/coach"}>Coach me after my recheck</a>}
    {!check.correct && latest && <a className="button secondary" href={href}>Correct my answer</a>}
  </section>;
}

export function ClaimExercise({ view, href, checkNumber, delayed = false, available = true, onCheck, refresh, onSessionError }: {
  view: FreshClaimView; href: string; checkNumber?: number; delayed?: boolean; available?: boolean;
  onCheck: (answer: boolean, expected: number, signal: AbortSignal) => Promise<FreshClaimView>;
  refresh: () => void; onSessionError: (error: unknown) => Promise<boolean>;
}) {
  const action = useSavedMutation(onSessionError);
  const [answer, setAnswer] = useState<boolean | null>(null);
  const checkHref = (number: number) => href + "/checks/" + number;
  function submit(expected: number) {
    if (answer === null) return;
    void action.run(async signal => {
      const next = await onCheck(answer, expected, signal);
      if (signal.aborted) return;
      const confirmed = next.checks.find(check => check.number === expected + 1);
      if (!confirmed || confirmed.answer !== answer) throw new Error("The answer could not be confirmed. Reopen the saved checks before trying again.");
      window.location.assign(checkHref(confirmed.number));
    });
  }

  const error = action.error && <p className="notice error" role="alert">{action.error} <button className="text-button" onClick={refresh}>Reload practice</button></p>;
  const selected = checkNumber === undefined ? undefined : view.checks.find(check => check.number === checkNumber);
  if (checkNumber !== undefined && !selected) {
    return <p role="alert">This check is unavailable for this practice. <a href={href}>{delayed ? "Open delayed claim review" : "Open fresh claim practice"}</a></p>;
  }
  const latest = view.checks.at(-1);
  const item = view.item;
  if (!item) return null;
  return <section aria-label={delayed ? "Delayed claim exercise" : "Fresh claim practice"}>
    <p>Local knowledge practice · Item <code>{item.id}</code> · Revision {item.revision}
      {view.prior_exposure && " · Previously seen item"}</p>
    <dl className="foundry-fields"><div><dt>Practice passage</dt><dd>{item.passage}</dd></div>
      <div><dt>Claim to check</dt><dd>{item.claim}</dd></div></dl>
    {selected ? <Result check={selected} href={href} latest={selected.number === latest?.number} delayed={delayed} />
      : latest?.correct ? <p>{classifications[latest.outcome]} · <a href={checkHref(latest.number)}>{delayed ? "Open saved delayed claim result" : "Open saved fresh claim result"}</a></p>
        : !available ? <p>The next check opens on the scheduled date.</p>
        : <form className="foundry-form" onSubmit={event => { event.preventDefault(); submit(view.checks.length); }}>
          <fieldset disabled={action.pending || action.conflict}><legend>Does this passage support the claim?</legend>
            <label><input type="radio" name="fresh-claim-answer" checked={answer === true} onChange={() => setAnswer(true)} /> Yes, the passage supports the claim</label>
            <label><input type="radio" name="fresh-claim-answer" checked={answer === false} onChange={() => setAnswer(false)} /> No, the passage does not support the claim</label>
          </fieldset>
          <button className="button primary" disabled={answer === null || action.pending || action.conflict}>Check answer</button>
        </form>}
    {error}
    {view.checks.length > 0 && <nav aria-label={delayed ? "Delayed claim check history" : "Fresh claim check history"}><h3>{delayed ? "Saved delayed checks" : "Saved fresh claim checks"}</h3>
      <ul>{view.checks.map(check => <li key={check.number}><a href={checkHref(check.number)} aria-current={selected?.number === check.number ? "page" : undefined}>
        {delayed ? "Open delayed check" : "Open check"} {check.number}</a> · {classifications[check.outcome]}</li>)}</ul>
    </nav>}
  </section>;
}
