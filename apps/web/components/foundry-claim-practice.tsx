import { useEffect, useRef } from "react";
import { ApiError, request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import type { FoundryAttempt, FoundryClaimSource, FoundryClaimView } from "../lib/types";

const cleanupText = "Delete the Azure resources you created for this lab to avoid ongoing charges. Open the Azure portal, delete this lab’s dedicated resource group and any resources you created separately for this attempt, then verify they’re gone.";
export function CleanupReminder() {
  return <p className="foundry-reminder">{cleanupText}</p>;
}

type QuestionId = FoundryAttempt["questions"][number]["id"];
type Controls = { csrf: string; onSessionError: (error: unknown) => Promise<boolean> };

function SourceEvidence({ source }: { source: FoundryClaimSource }) {
  return <>
    <p><strong>Your judgment of the agent · Unsupported</strong></p>
    <dl className="foundry-fields">
      <div><dt>Inventory note</dt><dd>{source.document}</dd></div>
      <div><dt>Original question</dt><dd>{source.question}</dd></div>
      <div><dt>Agent reply</dt><dd>{source.answer}</dd></div>
    </dl>
    <p>{source.evidence_label} · Response <code>{source.response_id}</code> · Reviewed <time dateTime={source.reviewed_at}>{new Date(source.reviewed_at).toLocaleString()}</time></p>
  </>;
}

function PracticeOffer({ path, courseRoot, csrf, onSessionError }: Controls & { path: string; courseRoot: string }) {
  const saved = useSavedRecord<FoundryClaimView>(path, onSessionError);
  const action = useSavedMutation(onSessionError);
  const view = saved.data;
  if (!view) return saved.error ? <div className="notice error" role="alert">{saved.error} <button className="text-button" onClick={saved.retry}>Try again</button></div>
    : <p role="status">Opening the flagged response…</p>;
  const quiz = (id: string) => courseRoot + "/attempts/" + encodeURIComponent(id);
  function accept() {
    if (!view) return;
    const expected = view.resume_candidate_id;
    void action.run(async signal => {
      const result = await request<FoundryClaimView>(path, { method: "POST", csrf, signal, body: { expected_resume_id: expected } });
      if (!result.practice_attempt_id) throw new ApiError(409, "MISSING_PRACTICE", "Reopen the practice offer to check its saved link.");
      if (!signal.aborted) window.location.assign(quiz(result.practice_attempt_id));
    });
  }
  const linked = view.practice_attempt_id;
  const closed = linked && view.practice_status !== "in_progress";
  return <>
    <SourceEvidence source={view.source} />
    <h3>Which claims does the evidence support?</h3>
    {linked ? <>
      {closed ? <p>Your knowledge practice · {view.practice_status === "expired" ? "Expired" : "Submitted"}{view.score !== null && view.total !== null && <> · Score {view.score} / {view.total}</>}</p>
        : <p>Linked knowledge practice · In progress{view.deadline_at && <> · Deadline <time dateTime={view.deadline_at}>{new Date(view.deadline_at).toLocaleString()}</time></>}</p>}
      <a className="button secondary" href={quiz(linked)}>{closed ? "Open linked practice result" : "Resume claim practice"}</a>
    </> : <>
      <p>{view.source.question_id === "restock"
        ? "You flagged the reply to the restock question, and the inventory note gives no restock date. Try the release 3 assessment to practice identifying which claims a passage supports."
        : "You flagged the reply to the count question. Compare it with the 12 amber lamps in the inventory note, then try the release 3 assessment on supported claims."}</p>
      {view.resume_candidate_id && <p>Your existing practice will keep its saved selections{view.resume_candidate_deadline_at &&
        <> and deadline of <time dateTime={view.resume_candidate_deadline_at}>{new Date(view.resume_candidate_deadline_at).toLocaleString()}</time></>}.</p>}
      <button className="button secondary" disabled={action.pending} onClick={accept}>Start or resume claim practice</button>
    </>}
    {action.error && <div className="notice error" role="alert">{action.error} <button className="text-button" onClick={saved.retry}>Refresh practice offer</button></div>}
  </>;
}

export function FoundryClaimPractice({ attempt, path, attemptHref, courseRoot, claim, ...controls }: Controls & {
  attempt: FoundryAttempt; path: string; attemptHref: string; courseRoot: string; claim?: QuestionId;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (claim) heading.current?.focus(); }, [claim]);
  const flagged = attempt.questions.filter(q =>
    (q.id === "count" ? attempt.review?.supported_answer : attempt.review?.missing_answer) === "unsupported"
    && attempt.answers.some(answer => answer.question_id === q.id));
  if (!flagged.length && !claim) return null;
  const chosen = claim ?? (flagged.length === 1 ? flagged[0].id : null);
  return <section className="cert-card" aria-labelledby="foundry-flagged-claim">
    <h2 id="foundry-flagged-claim" ref={heading} tabIndex={-1}>Practice the claim I flagged</h2>
    {flagged.length > 1 && <label className="foundry-form">Flagged response
      <select value={chosen ?? ""} onChange={event => window.location.assign(attemptHref + (event.target.value ? "/claims/" + event.target.value : ""))}>
        <option value="">Choose the response to practice from</option>
        {flagged.map(q => <option key={q.id} value={q.id}>{q.prompt}</option>)}
      </select></label>}
    {chosen && (flagged.some(q => q.id === chosen)
      ? <PracticeOffer key={chosen} path={path + "/answers/" + chosen + "/practice"} courseRoot={courseRoot} {...controls} />
      : <p role="alert">This saved review has no unsupported judgment for the requested response.</p>)}
  </section>;
}

export function LinkedFoundryReviews({ courseRoot, sources }: { courseRoot: string; sources: FoundryClaimSource[] }) {
  if (!sources.length) return null;
  return <section className="cert-card foundry-lab" aria-label="Linked Foundry reviews"><h2>Linked Foundry reviews</h2>
    {sources.map(source => {
      const attemptHref = courseRoot + "/foundry-lab/" + encodeURIComponent(source.foundry_attempt_id);
      return <article key={source.foundry_attempt_id + "/" + source.question_id} className="foundry-answer">
        <SourceEvidence source={source} />
        <p><a href={attemptHref + "/claims/" + source.question_id}>Open reviewed response</a></p>
        <p><strong>{source.cleanup_state === "verified" ? "Cleanup verified" : "Cleanup pending"}</strong> · <code>{source.resource_group}</code> · <a href={attemptHref + "/cleanup"}>Review cleanup</a></p>
      </article>;
    })}
    {sources.some(source => source.cleanup_state === "pending") && <CleanupReminder />}
  </section>;
}
