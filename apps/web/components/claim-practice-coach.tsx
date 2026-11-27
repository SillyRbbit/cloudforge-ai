import { useEffect, useRef } from "react";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import type { EnrollmentAttempt, EnrollmentProgress, FoundryClaimCoach } from "../lib/types";
import { DelayedClaimReview } from "./delayed-claim-review";
import { FreshClaimPractice } from "./fresh-claim-practice";
import { LinkedFoundryReviews } from "./foundry-claim-practice";

export type ClaimCoachLocation = { page: "claim-coach"; id: string; attempt: string; claim?: { question: string; option: string }; fresh?: boolean; delayed?: boolean; check?: number; recheckCoach?: boolean };
type Controls = { csrf: string; onSessionError: (error: unknown) => Promise<boolean> };

const encode = encodeURIComponent;

function LoadStatus({ error, retry }: { error: string; retry: () => void }) {
  return error ? <div className="notice error" role="alert">{error} <button className="text-button" onClick={retry}>Try again</button></div>
    : <p role="status">Opening saved claim coaching…</p>;
}

function ReviewOrigin({ path, root, onSessionError }: { path: string; root: string; onSessionError: Controls["onSessionError"] }) {
  const source = useSavedRecord<EnrollmentAttempt>(path, onSessionError);
  if (!source.data) return <LoadStatus {...source} />;
  return <LinkedFoundryReviews sources={source.data.foundry_claim_sources ?? []} courseRoot={root} />;
}

function Retry({ data, path, root, refresh, csrf, onSessionError, recheck = false }: Controls & {
  data: FoundryClaimCoach; path: string; root: string; refresh: () => void; recheck?: boolean;
}) {
  const action = useSavedMutation(onSessionError);
  const href = (id: string) => root + "/attempts/" + encode(id);
  if (data.retry_attempt_id) return <p><a href={href(data.retry_attempt_id)}>
    {data.retry_status === "in_progress" ? "Resume retry" : "Open retry result"}</a>
    {data.retry_status === "in_progress" && data.retry_deadline_at && <> · Deadline <time dateTime={data.retry_deadline_at}>{new Date(data.retry_deadline_at).toLocaleString()}</time></>}</p>;
  if (data.retry_blocked_reason) return <p>{data.retry_blocked_reason} <button className="text-button" onClick={refresh}>Refresh coaching</button></p>;
  function accept() {
    void action.run(async signal => {
      const response = await request<FoundryClaimCoach>(path + "/retry", { method: "POST", csrf, signal,
        body: { expected_resume_id: data.resume_candidate_id } });
      if (signal.aborted) return;
      if (!response.retry_attempt_id) throw new Error("The retry was not confirmed. Refresh coaching to reopen the saved result.");
      window.location.assign(href(response.retry_attempt_id));
    });
  }
  return <section aria-label="Optional retry"><h3>Try the assessment again</h3>
    <p>{data.resume_candidate_id ? "Resume your existing assessment with its saved choices" : "Start a separate assessment"}
      {data.resume_candidate_id && data.resume_candidate_deadline_at && <> and deadline of <time dateTime={data.resume_candidate_deadline_at}>{new Date(data.resume_candidate_deadline_at).toLocaleString()}</time></>}.</p>
    <button className="button secondary" disabled={action.pending} onClick={accept}>{recheck
      ? (data.resume_candidate_id ? "Resume full assessment" : "Start full assessment retry") : "Start or resume retry"}</button>
    {action.error && <p className="notice error" role="alert">{action.error} <button className="text-button" onClick={refresh}>Refresh coaching</button></p>}
  </section>;
}

// A historical retry may already be closed while a later assessment is still open.
// Navigate to that draft without changing its association with its original source.
function OtherAssessment({ course, root, onSessionError }: Pick<Controls, "onSessionError"> & { course: string; root: string }) {
  const saved = useSavedRecord<EnrollmentProgress>(course + "/progress", onSessionError);
  if (!saved.data) return <LoadStatus {...saved} />;
  const open = saved.data.attempts.filter(a => a.lesson_id === "supported-claims" && a.status === "in_progress");
  return open.length ? <>{open.map(a => <p key={a.id}><a href={root + "/attempts/" + encode(a.id)}>Resume full assessment</a>
    {" · Deadline "}<time dateTime={a.deadline_at}>{new Date(a.deadline_at).toLocaleString()}</time></p>)}</>
    : <a href={root + "/lessons/supported-claims"}>Open full assessment options</a>;
}

export function ClaimPracticeCoach({ location, csrf, onSessionError }: Controls & { location: ClaimCoachLocation }) {
  const course = "/enrollments/" + encode(location.id);
  const root = "#" + course.slice(1);
  const result = "/attempts/" + encode(location.attempt);
  const resultHref = root + result;
  const coachHref = resultHref + "/coach";
  const path = course + result + "/claim-practice-coach";
  const saved = useSavedRecord<FoundryClaimCoach>(path, onSessionError);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (saved.data) heading.current?.focus({ preventScroll: true }); }, [saved.data]);
  const data = saved.data;
  const finding = data?.finding;
  const detail = location.claim;
  const exact = detail && finding && detail.question === finding.question_id && detail.option === finding.option_id;
  const suffix = detail ? "/claims/" + encode(detail.question) + "/" + encode(detail.option) : "";
  const claimHref = coachHref + suffix;
  return <div className="foundry-lab">
    <nav className="course-tools button-row" aria-label="Practice navigation"><a href={resultHref}>Open submitted practice result</a>
      {location.fresh && <a href={claimHref}>Open original scored claim</a>}
      <a href={root}>Course overview</a></nav>
    {!data ? <LoadStatus {...saved} /> : <>
      <section className="cert-card" aria-label="Claim-practice coaching">
        <p className="eyebrow">AI-103 · Submitted knowledge check · {data.score} / {data.total}</p>
        <h1 ref={heading} tabIndex={-1}>{location.recheckCoach ? "Coach me after my AI-103 recheck" : location.delayed ? "Delayed claim review" : location.fresh ? "Fresh claim practice" : detail ? "Review the scored claim" : "Coach me from my claim-practice result"}</h1>
        {detail && !exact ? <p role="alert">This claim does not match the saved recommendation. <a href={coachHref}>Open saved coaching</a></p>
          : <>{!location.fresh && <p>{data.action}</p>}
            {data.outcome === "complete" ? <a className="button primary" href={resultHref}>Finish</a>
              : finding && (!exact ? <>
                <a className="button primary" href={coachHref + "/claims/" + encode(finding.question_id) + "/" + encode(finding.option_id)}>Review this claim</a>
                {data.retry_attempt_id && <Retry data={data} path={path} root={root} csrf={csrf} refresh={saved.retry} onSessionError={onSessionError} />}
              </> : <>
                {!location.fresh && <section aria-label="Saved claim evidence" className="foundry-answer">
                  <h2>{data.outcome === "extra_unsupported" ? "Extra unsupported selection" : "Missed supported claim"}</h2>
                  <dl className="foundry-fields"><div><dt>Original passage</dt><dd>{finding.passage}</dd></div>
                    <div><dt>Scored claim</dt><dd>{finding.claim}</dd></div>
                    <div><dt>Saved feedback</dt><dd>{finding.feedback}</dd></div></dl>
                </section>}
                {location.delayed ? <DelayedClaimReview path={path + suffix + "/fresh-practice/delayed-review"}
                  href={claimHref + "/fresh-practice/delayed-review"} immediateHref={claimHref + "/fresh-practice"}
                  checkNumber={location.check} csrf={csrf} onSessionError={onSessionError}
                  coaching={location.recheckCoach ? { finishHref: root, assessment: <>
                    <Retry data={data} path={path} root={root} csrf={csrf} refresh={saved.retry} onSessionError={onSessionError} recheck />
                    {((data.retry_attempt_id && data.retry_status !== "in_progress") || data.retry_blocked_reason) &&
                      <OtherAssessment course={course} root={root} onSessionError={onSessionError} />}
                  </> } : undefined} />
                  : <FreshClaimPractice path={path + suffix + "/fresh-practice"} href={claimHref + "/fresh-practice"}
                  offer={!location.fresh} checkNumber={location.check} outcome={data.outcome} csrf={csrf} onSessionError={onSessionError} />}
                {!location.recheckCoach && <Retry data={data} path={path} root={root} csrf={csrf} refresh={saved.retry} onSessionError={onSessionError} />}
              </>)}
          </>}
      </section>
      <ReviewOrigin root={root} path={course + result} onSessionError={onSessionError} />
    </>}
  </div>;
}
