"use client";

import { useEffect, useState } from "react";
import { request } from "../lib/api";
import { useCourseDraftSave } from "../lib/course-switch";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import type { EnrollmentAttempt } from "../lib/types";

type Props = {
  path: string; csrf: string; courseTitle: string;
  onSessionError: (error: unknown) => Promise<boolean>; onDirty: (dirty: boolean) => void;
};

export function EnrollmentPractice(props: Props) {
  const record = useSavedRecord<EnrollmentAttempt>(props.path, props.onSessionError);
  if (!record.data) return record.error ? <div role="alert" className="notice error">{record.error}
    <button className="text-button" onClick={record.retry}>Try again</button></div> : <p role="status">Opening saved practice…</p>;
  return <PracticeEditor {...props} initial={record.data} reload={record.retry} />;
}

function PracticeEditor({ path, csrf, onDirty, onSessionError, courseTitle, initial, reload }: Props & { initial: EnrollmentAttempt; reload: () => void }) {
  const [attempt, setAttempt] = useState(initial);
  const [edits, setEdits] = useState<Record<string,string>>({});
  const [status, setStatus] = useState("");
  const mutation = useSavedMutation(onSessionError);
  const dirty = Object.keys(edits).length > 0;
  const active = attempt.status === "in_progress";
  useEffect(() => {
    onDirty(dirty);
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => { window.removeEventListener("beforeunload", warn); onDirty(false); };
  }, [dirty,onDirty]);
  function save(submit: boolean) {
    return mutation.run(async signal=>{
      let latest = attempt;
      for (const [id, option] of Object.entries(edits)) {
        latest = await request<EnrollmentAttempt>(path + "/responses/" + encodeURIComponent(id), {
          method: "PUT", csrf, signal, body: {option_id:option, revision:latest.revision},
        });
        if (signal.aborted) return;
        setAttempt(latest);
        setEdits(prior=>{ const rest={...prior}; delete rest[id]; return rest; });
      }
      if (submit && latest.status === "in_progress") {
        latest = await request<EnrollmentAttempt>(path + "/submit", {method:"POST",csrf,signal,body:{revision:latest.revision}});
        if (signal.aborted) return;
        setAttempt(latest);
      }
      onDirty(false);
      setStatus(submit ? "" : "Answers saved to your account.");
    });
  }
  useCourseDraftSave(dirty && active && !mutation.pending && !mutation.conflict ? () => save(false) : null);
  return <section aria-label="Course practice"><div className="page-heading"><div><p className="eyebrow">{courseTitle} · {attempt.lesson_title}</p>
    <h1>{active ? "Knowledge practice" : "Practice result"}</h1></div></div>
    {active ? <p>Deadline <time dateTime={attempt.deadline_at}>{new Date(attempt.deadline_at).toLocaleString()}</time></p>
      : <div className="course-start"><h2>{attempt.score} / {attempt.total}</h2><p>{attempt.status === "expired" ? "Time expired" : "Submitted"} · Knowledge check</p></div>}
    {attempt.questions.map(q=>{
      const review=attempt.review?.find(r=>r.item_id===q.id);
      return <fieldset key={q.id} className="cert-question" disabled={!active || mutation.pending || mutation.conflict}><legend>{q.prompt}</legend>
        {q.options.map(option=><label key={option.id}><input type="radio" name={q.id} checked={(edits[q.id] ?? q.selected_option_id)===option.id}
          onChange={()=>{setStatus(""); setEdits(prev=>{const next={...prev}; if(option.id===q.selected_option_id) delete next[q.id]; else next[q.id]=option.id; return next;});}} />{option.text}</label>)}
        {review && <p><strong>{review.correct ? "Correct." : "Correct answer: " + (q.options.find(o=>o.id===review.correct_option_id)?.text ?? review.correct_option_id) + "."}</strong> <span>{review.explanation}</span></p>}
      </fieldset>;
    })}
    {active && <div className="button-row"><button className="button secondary" disabled={!dirty || mutation.pending || mutation.conflict} onClick={()=>void save(false)}>Save answers</button>
      <button className="button primary" disabled={mutation.pending || mutation.conflict} onClick={()=>void save(true)}>Submit practice</button></div>}
    {mutation.error && <div role="alert" className="notice error"><p>{mutation.error}</p>
      <button className="text-button" onClick={()=>{if(!dirty || window.confirm("Replace your unsaved selections with the latest saved answers?")) reload();}}>Refresh saved answers</button></div>}
    {(status || dirty) && <p role="status">{dirty ? "Unsaved answers" : status}</p>}
  </section>;
}
