import { useState } from "react";
import { request } from "../lib/api";
import type { FreshClaimView } from "../lib/types";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";

import { ClaimExercise } from "./claim-exercise";
import { DelayedClaimReview } from "./delayed-claim-review";

type Props = {
  path: string; href: string; offer: boolean; checkNumber?: number;
  outcome: "extra_unsupported" | "missed_supported"; csrf: string;
  onSessionError: (error: unknown) => Promise<boolean>;
};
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

  function start() {
    void action.run(async signal => {
      const next = await request<FreshClaimView>(path, { method: "POST", csrf, signal, body: {} });
      if (signal.aborted) return;
      if (!next.item || !next.practice_id) throw new Error("The assignment could not be confirmed. Reload fresh practice.");
      if (offer) window.location.assign(href);
      else setView(next);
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

  const correction = selected ?? view.checks.at(-1);
  return <>
    <ClaimExercise view={view} href={href} checkNumber={checkNumber} onSessionError={onSessionError} refresh={refresh}
      onCheck={(answer, expected, signal) => request<FreshClaimView>(path + "/checks", { method: "POST", csrf, signal,
        body: { answer, expected_checks: expected } })} />
    {correction?.outcome === "correction" && <DelayedClaimReview path={path + "/delayed-review"} href={href + "/delayed-review"}
      immediateHref={href} offer csrf={csrf} onSessionError={onSessionError} />}
  </>;
}
