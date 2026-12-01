import { useCourseDraftSave } from "../lib/course-switch";
import { useEffect, useState } from "react";
import type { Course, CourseFinal, LessonSummary, ObjectiveMap } from "../lib/types";
import { request } from "../lib/api";
import { useSavedRecord } from "../lib/use-saved-record";
import { liveLabEntry, storageLabEntry, storageLabTitle } from "./live-lab";
import { safeSourceUrl } from "./learning";
import { useNoteMutation } from "./notes";

type CourseActions = {
  csrf: string;
  objectives: ObjectiveMap;
  onSessionError: (error: unknown) => Promise<boolean>;
  onOpenFinal: (id: string) => void;
  onLesson: (id: string, practice?: boolean) => void;
};

function OpenStatus({ error, retry }: { error: string; retry: () => void }) {
  return error ? <div className="notice error" role="alert">{error} <button className="text-button" onClick={retry}>Try again</button></div>
    : <p role="status">Opening your saved course…</p>;
}

function startFinal(previous: string | null, csrf: string, signal: AbortSignal) {
  return request<CourseFinal>("/course/finals", { method: "POST", csrf, signal, body: { previous_attempt_id: previous } });
}

export function CoursePanel({ csrf, objectives, busy, operatorLabs, onSessionError, onLesson, onExercise, onOpenFinal, onPlan, onCoach, onLiveLab, onStorageLab, onPractical }: CourseActions & {
  busy: boolean; operatorLabs: boolean; onExercise: (id: string) => void; onPlan: () => void; onCoach: () => void; onLiveLab: () => void; onStorageLab: () => void; onPractical: () => void;
}) {
  const saved = useSavedRecord<Course>("/course", onSessionError);
  const mutation = useNoteMutation(onSessionError);
  const course = saved.data;
  if (!course) return <OpenStatus error={saved.error} retry={saved.retry} />;
  const latest = course.finals[0];
  const disabled = busy || mutation.pending;
  const source = safeSourceUrl(course.source_url);
  const resumeLesson = course.lessons.find(row => row.id === course.resume.lesson_id);
  const resumeFinal = course.finals.find(row => row.id === course.resume.attempt_id);
  function openAssessment() {
    if (latest?.status === "in_progress") return onOpenFinal(latest.id);
    void mutation.run(async signal => {
      const created = await startFinal(latest?.id ?? null, csrf, signal);
      if (!signal.aborted) onOpenFinal(created.id);
    });
  }

  return <>
    <div className="page-heading"><div><h1>{course.title}</h1><p className="lead">Work through the five CKA domains with worked examples, short quizzes, and local troubleshooting practice.</p></div>
      <span className="badge">Curriculum {course.curriculum_revision}</span></div>
    <section className="course-start" aria-label="Course progress">
      <h2>{course.completed ? "Course complete" : course.started ? "Continue your course" : "Your first lesson"}</h2>
      <p>{course.completed ? "You studied every course lesson and passed the final assessment." :
        course.resume.kind === "final" ? (resumeFinal?.status === "submitted" ? "Open your saved final result to review the questions and practical feedback." : resumeFinal ? "Continue your saved final assessment." : "Your lessons are studied. Start the final assessment.") :
        resumeLesson ? (course.resume.kind === "practice" ? "Lesson quiz · " : "") + resumeLesson.title : "Choose a lesson from the syllabus."}</p>
      {!course.completed && <button className="button primary" disabled={disabled} onClick={() => {
        if (course.resume.kind === "final" && course.resume.attempt_id) onOpenFinal(course.resume.attempt_id);
        else if (resumeLesson) onLesson(resumeLesson.id, course.resume.kind === "practice");
        else openAssessment();
      }}>{course.started ? "Resume course" : "Start course"}</button>}
      <dl className="course-evidence">
        <div><dt>Lessons studied</dt><dd>{course.lessons_read} / {course.lessons.length}</dd></div>
        <div><dt>Lesson quizzes passed</dt><dd>{course.quizzes_passed} / {course.lessons.length}</dd></div>
        <div><dt>Assisted repairs</dt><dd>{course.assisted_repairs}</dd></div>
        <div><dt>Unassisted practical passes</dt><dd>{course.unassisted_practicals}</dd></div>
      </dl>
      <p className="small-note">Mark each lesson studied and pass the final assessment to complete the course. Quiz passes require 4/5. Practical counts track local checks with and without assistance.</p>
    </section>
    <nav className="button-row course-tools" aria-label="Study tools"><button className="text-button" disabled={disabled} onClick={onPlan}>Open study plan</button>
      <button className="text-button" disabled={disabled} onClick={onCoach}>Coach my next 15 minutes</button></nav>
    {operatorLabs && <>
    <section className="course-entry" aria-label="Live Kubernetes training">
      <div><h2>Repair the reporting Service</h2><p>Inspect live endpoints, fix a selector, and verify which Pods can reach the Service on an approved disposable cluster.</p></div>
      <button className="button secondary" disabled={disabled} onClick={onLiveLab}>{liveLabEntry}</button>
    </section>
    <section className="course-entry" aria-label="Live Kubernetes storage training">
      <div><h2>{storageLabTitle}</h2><p>Follow a claim to its bound volume, then compare what the writer and replacement reader observe.</p></div>
      <button className="button secondary" disabled={disabled} onClick={onStorageLab}>{storageLabEntry}</button>
    </section>
    <section className="course-entry" aria-label="Optional timed live practical">
      <div><h2>Timed live practical</h2><p>Restore a reporting workload on the disposable cluster and prove its data survives a Pod replacement. This optional assessment has a separate result in History.</p></div>
      <button className="button secondary" disabled={disabled} onClick={onPractical}>Open timed live practical</button>
    </section>
    <section className="course-entry mock-course-entry" aria-labelledby="mock-course-title">
      <div><h2 id="mock-course-title">30-minute CKA mock</h2><p>Work through four timed tickets with kubectl on a disposable Kubernetes cluster.</p></div>
      <a className="button secondary" href="#cka-mock">Open CKA mock</a>
    </section>
    </>}
    <section className="course-syllabus" aria-labelledby="course-syllabus-heading"><div className="section-title"><h2 id="course-syllabus-heading">Course syllabus</h2>
      {source && <a href={source} target="_blank" rel="noopener noreferrer">Pinned CNCF curriculum ↗</a>}</div>
      {course.domains.map(domain => {
        const domainObjectives = objectives.domains.find(item => item.id === domain.id)?.objectives ?? [];
        const exercises = new Map(domainObjectives.flatMap(item => item.exercises).map(item => [item.id, item]));
        return <section key={domain.id} className="course-domain" aria-label={domain.title}><header><h3>{domain.title}</h3>
          <span className="badge">{domain.weight_percent}% exam weight</span></header>
          <ol>{course.lessons.filter(row => row.domain_id === domain.id).map(row => <li key={row.id}><div>
            <button className="text-button course-lesson-link" disabled={disabled} onClick={() => onLesson(row.id)}>{row.title}</button>
            <small>{row.objective_ids.map(id => domainObjectives.find(item => item.id === id)?.title ?? id).join(" · ")}</small></div><span className="course-lesson-state">{row.completed ? "Studied" : "Unread"} · {row.best_score === null ? "No quiz score" : "Best " + row.best_score + "/5"}</span>
          </li>)}</ol>
          {exercises.size > 0 && <div className="course-exercises"><h4>Local practical work</h4>{Array.from(exercises.values()).map(item =>
            <button key={item.id} className="text-button" disabled={disabled} onClick={() => onExercise(item.id)}>{item.title}</button>)}</div>}
        </section>;
      })}
    </section>
    <section className="final-entry" aria-label="Final assessment"><h2>Final assessment</h2>
      <p>Answer ten questions across the five domains and complete the manifest tasks. Pass with at least 8/10 questions and every practical requirement on the same attempt.</p>
      <p className="small-note">The local grader checks submitted YAML. Troubleshooting cases use frozen snapshots. These activities run without a live Kubernetes cluster.</p>
      <button className="button primary" disabled={disabled} onClick={openAssessment}>{latest?.status === "in_progress" ? "Resume final assessment" : latest ? "Retry assessment" : "Start final assessment"}</button>
      {mutation.error && <p role="alert" className="notice error">{mutation.error} <button className="text-button" onClick={saved.retry}>Refresh course</button></p>}
      {course.finals.some(item => item.status === "submitted") && <><h3>Saved final assessments</h3><ul className="course-finals">{course.finals.filter(item => item.status === "submitted").map(item =>
        <li key={item.id}><span>{item.passed ? "Passed" : "Revisit"} · {item.score}/{item.total} knowledge · {item.fresh ? "First exposure to this form" : "Repeat form"}</span>
          <button className="text-button" data-testid={"course-result-" + item.id} onClick={() => onOpenFinal(item.id)}>Open final result</button></li>)}</ul></>}
    </section>
  </>;
}

type FinalProps = CourseActions & { lessons: LessonSummary[]; id: string; onBack: () => void; onDirty: (dirty: boolean) => void };

export function CourseFinalPanel(props: FinalProps) {
  const saved = useSavedRecord<CourseFinal>("/course/finals/" + encodeURIComponent(props.id), props.onSessionError);
  return <>
    <button className="text-button back-link" onClick={props.onBack}>← Back to CKA course</button>
    {saved.data ? <FinalWorkspace {...props} initial={saved.data} /> : <OpenStatus error={saved.error} retry={saved.retry} />}
  </>;
}

function FinalWorkspace({ initial, onDirty, onOpenFinal, onSessionError, csrf, objectives, lessons, onLesson, onBack }: FinalProps & { initial: CourseFinal }) {
  const [attempt, setAttempt] = useState(initial);
  const [pendingAnswers, setPendingAnswers] = useState<Record<string, string>>({});
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState("");
  const mutation = useNoteMutation(onSessionError);
  const path = "/course/finals/" + encodeURIComponent(attempt.id);
  const dirty = Object.keys(edits).length > 0;
  useEffect(() => {
    onDirty(dirty);
    if (!dirty) return;
    const guard = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", guard);
    return () => { window.removeEventListener("beforeunload", guard); onDirty(false); };
  }, [dirty, onDirty]);

  useCourseDraftSave(dirty && !mutation.pending && !mutation.conflict ? () => save("drafts") : null);

  function save(action: "answers" | "drafts" | "submit", responses: Record<string, string> = {}) {
    return mutation.run(async signal => {
      setPendingAnswers(responses);
      let current = attempt;
      if (action !== "submit" || dirty) {
        current = await request<CourseFinal>(path + "/draft", { method: "PUT", csrf, signal,
          body: { revision: current.revision, responses, manifests: action === "answers" ? {} : edits } });
        if (signal.aborted) return;
        setAttempt(current);
        if (action !== "answers") { setEdits({}); onDirty(false); }
      }
      if (action === "submit") {
        const checked = await request<CourseFinal>(path + "/submit", { method: "POST", csrf, signal, body: { revision: current.revision } });
        if (signal.aborted) return;
        setAttempt(checked);
        window.scrollTo({ top: 0 });
      } else setNotice(action === "answers" ? "Answer saved to your account." : "Practical drafts saved to your account.");
    }).finally(() => setPendingAnswers({}));
  }

  function reload() {
    if (dirty && !window.confirm("Replace your unsaved practical edits with the latest saved drafts?")) return;
    void mutation.run(async signal => {
      const latest = await request<CourseFinal>(path, { signal });
      if (!signal.aborted) { setAttempt(latest); setEdits({}); onDirty(false); setNotice("Showing the latest saved assessment."); }
    });
  }

  const error = mutation.error && <div className="notice error" role="alert"><p>{mutation.error}</p>
    <button className="text-button" onClick={reload}>Refresh saved assessment</button></div>;
  if (attempt.status === "submitted") {
    const missed = new Set(attempt.revisit_objective_ids);
    const revisit = objectives.domains.flatMap(item => item.objectives).filter(item => missed.has(item.id));
    return <>
      <div className="page-heading"><div><p className="eyebrow">CKA COURSE</p><h1>Final assessment result</h1>
        <p className="lead">{attempt.fresh ? "First exposure to this form" : "Repeat form"} · Form {attempt.form_id}, revision {attempt.form_revision}</p></div>
        <span className={"badge " + (attempt.passed ? "teal" : "amber")}>{attempt.passed ? "Passed" : "Revisit"}</span></div>
      <section className="course-start" aria-label="Final outcome"><h2>{attempt.passed ? "Final assessment passed" : "What to revisit"}</h2>
        <dl className="course-evidence"><div><dt>Knowledge questions</dt><dd>{attempt.score} / {attempt.total}</dd></div>
          <div><dt>Manifest checked</dt><dd>{attempt.capstone_passed ? "Passed" : "Revisit"}</dd></div></dl>
        <p>You need {attempt.pass_score}/{attempt.total} on knowledge and every manifest requirement to pass.</p>
        {revisit.length > 0 && <ul className="course-remediation">{revisit.map(item => <li key={item.id}><strong>{item.title}</strong>
          {item.lesson_ids.map(id => <button className="text-button" key={id} onClick={() => onLesson(id)}>Review {lessons.find(row => row.id === id)?.title ?? id}</button>)}</li>)}</ul>}
        <div className="button-row"><button className="button primary" onClick={onBack}>View course progress</button>
          <button className="button secondary" disabled={mutation.pending} onClick={() => void mutation.run(async signal => {
            const course = await request<Course>("/course", { signal });
            const latest = course.finals[0];
            const next = latest?.status === "in_progress" ? latest : await startFinal(latest?.id ?? null, csrf, signal);
            if (!signal.aborted) onOpenFinal(next.id);
          })}>Retry assessment</button></div>
        {error}
      </section>
      <section className="final-review" aria-label="Practical feedback"><h2>Practical feedback</h2>
        {attempt.tasks.map(task => <article key={task.id}><h3>{task.title}</h3><ul>
          {(attempt.findings ?? []).filter(finding => finding.task_id === task.id).map(finding => <li key={finding.id}><strong>{finding.passed ? "Passed" : "Revisit"} · {finding.label}</strong><p>{finding.message}</p></li>)}</ul>
          <details><summary>Your submitted YAML</summary><pre>{task.manifest || "No YAML submitted"}</pre></details></article>)}</section>
      <section className="final-review" aria-label="Knowledge review"><h2>Knowledge review</h2>{attempt.questions.map(q => {
        const finding = attempt.review?.find(item => item.id === q.id);
        if (!finding) return null;
        const source = safeSourceUrl(finding.source_url);
        return <article key={q.id}><h3>{q.prompt}</h3><p><strong>{finding.correct ? "Correct" : "Revisit"}</strong> · {q.objective_id}</p>
          <p>Your answer · {q.options.find(o => o.id === q.selected_option_id)?.text ?? "Unanswered"}<br/>Correct answer · {q.options.find(o => o.id === finding.correct_option_id)?.text}</p>
          <p>{finding.explanation}</p>{source && <a href={source} target="_blank" rel="noopener noreferrer">Kubernetes source ↗</a>}</article>;
      })}</section>
    </>;
  }

  return <>
    <div className="page-heading"><div><p className="eyebrow">CKA COURSE</p><h1>Final assessment</h1>
      <p className="lead">{attempt.total} knowledge questions and {attempt.tasks.length} practical tasks. Your saved work can be resumed at any time.</p></div>
      <span className="badge">{attempt.fresh ? "Fresh form" : "Repeat form"}</span></div>
    <p className="small-note">Pass with {attempt.pass_score}/{attempt.total} knowledge answers and every practical requirement. Answer explanations appear after submission.</p>
    <section className="final-questions" aria-label="Knowledge questions"><h2>Knowledge questions</h2>
      {attempt.questions.map((q, i) => <fieldset key={q.id} className="question-fieldset" disabled={mutation.pending || mutation.conflict}>
        <legend>{i + 1}. {q.prompt}</legend><div className="answer-options">{q.options.map(option =>
          <label key={option.id} className={"answer-option" + ((pendingAnswers[q.id] ?? q.selected_option_id) === option.id ? " selected" : "")}>
            <input type="radio" name={q.id} checked={(pendingAnswers[q.id] ?? q.selected_option_id) === option.id} value={option.id}
              onChange={() => save("answers", { [q.id]: option.id })}/><span>{option.text}</span></label>)}</div>
      </fieldset>)}</section>
    <section className="final-tasks manifest-editor" aria-label="Practical tasks"><h2>Practical tasks</h2><p>The server checks each manifest locally against the task requirements.</p>
      {attempt.tasks.map(task => <section key={task.id}><h3><label htmlFor={"final-task-" + task.id}>{task.title}</label></h3>
        <p className="exercise-instructions">{task.instructions}</p><textarea id={"final-task-" + task.id} rows={12} spellCheck={false}
          autoCapitalize="off" autoCorrect="off" disabled={mutation.pending} value={edits[task.id] ?? task.manifest}
          onChange={event => { const next = { ...edits }; if (event.target.value === task.manifest) delete next[task.id]; else next[task.id] = event.target.value; setEdits(next); setNotice(""); }} /></section>)}
      <button className="button secondary" disabled={!dirty || mutation.pending || mutation.conflict} onClick={() => save("drafts")}>Save practical drafts</button>
    </section>
    <p className="manifest-save-status" role="status">{mutation.pending ? "Saving your assessment…" : dirty ? "Unsaved practical edits" : notice}</p>
    {error}
    <div className="final-submit"><p>{attempt.questions.filter(q => q.selected_option_id).length} of {attempt.total} questions answered. Submitting grades the saved answers and practical drafts and closes this attempt.</p>
      <button className="button primary" disabled={mutation.pending || mutation.conflict} onClick={() => save("submit")}>Submit final assessment</button></div>
  </>;
}
