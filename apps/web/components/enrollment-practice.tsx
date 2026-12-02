"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { ReviewLessonLink, useRestoreQuestion } from "./question-review";
import { request } from "../lib/api";
import { isTerraformPracticePackage } from "../lib/certification-library";
import { TerraformResultExercises } from "./terraform-exercise-disclosure";
import { terraformExercise } from "./terraform-lesson-exercises";
import { LinkedFoundryReviews } from "./foundry-claim-practice";
import { criterionEvidencePath } from "./criterion-evidence";
import { CriterionPractice, type CriterionPhase } from "./criterion-practice";
import { useCourseDraftSave } from "../lib/course-switch";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import type { AI103CoachView, EnrollmentAttempt, EnrollmentProgress } from "../lib/types";

type Props = {
  root: string; path: string; csrf: string; courseTitle: string; coachPath?: string;
  attemptNumber?: number; selectedQuestion?: string; finding?: string; criterionPhase?: CriterionPhase; checkNumber?: number;
  studyNavigation?: {
    nextLessonFor: (lessonId: string) => EnrollmentProgress["lessons"][number] | undefined;
    openLesson: (lessonId: string) => void;
    pending: boolean;
    error: string;
  };
  onSessionError: (error: unknown) => Promise<boolean>; onDirty: (dirty: boolean) => void;
};
type Question = EnrollmentAttempt["questions"][number];
type Review = NonNullable<EnrollmentAttempt["review"]>[number];
type Selection = string | string[];
const criterionAssessments = new Set(["check-plan", "check-gen", "check-vision", "check-text", "check-extract", "cumulative-check", "integrated-capstone"]);
function hasReleasedCriteria(attempt: EnrollmentAttempt) {
  return attempt.pack_id === "microsoft/ai-103/2026-04-16" && attempt.pack_revision === 3 && criterionAssessments.has(attempt.lesson_id);
}

function hasCriterionPractice(attempt: EnrollmentAttempt, review?: Review) {
  return hasReleasedCriteria(attempt) && attempt.status === "submitted" && review?.correct === false;
}

function selectedCriterionPath(root: string, attempt: EnrollmentAttempt, question: Question) {
  if (!hasReleasedCriteria(attempt) || !question.item_id) return;
  const source = attempt.status === "submitted" ? { attempt: attempt.id, question: question.id } : undefined;
  return criterionEvidencePath(root, attempt.lesson_id, question.item_id, source);
}

function savedSelection(question: Question): Selection | null {
  return "selected_option_ids" in question ? question.selected_option_ids : question.selected_option_id;
}

function sameSelection(value: Selection, saved: Selection | null) {
  if (typeof value === "string" || !Array.isArray(saved)) return value === saved;
  return value.length === saved.length && value.every(id => saved.includes(id));
}

function findingLabel(selected: boolean, supported: boolean, hasEvidence: boolean) {
  if (supported && !selected) return hasEvidence ? "Missed supported claim" : "Missed correct option";
  if (supported) return "Correct selection";
  return selected ? "Extra selection" : "Correctly left unselected";
}

function PracticeQuestion({ root, terraformPractice, question, number, parentLesson, review, value, disabled, change, criterionHref, findingHref }: {
  root: string; terraformPractice?: boolean; number: number; parentLesson: {id:string; title:string};
  question: Question; review?: Review; value: Selection | null; disabled: boolean;
  change: (value: Selection) => void; criterionHref?: string; findingHref?: string;
}) {
  const multi = "selected_option_ids" in question;
  const hasEvidence = multi && !!question.source_passage && !!question.ai_reply;
  const selected = Array.isArray(value) ? value : [];
  const materials = review?.review_lessons?.length ? review.review_lessons : [parentLesson];
  return <fieldset className="cert-question" id={"review-question-" + question.id} tabIndex={review ? -1 : undefined}>
    <legend>{review && <span className="path-number" aria-hidden="true">{String(number).padStart(2, "0")} </span>}{question.prompt}</legend>
    {multi && <>
      {hasEvidence && <dl className="claim-evidence">
        <div><dt>Source passage</dt><dd>{question.source_passage}</dd></div>
        <div><dt>AI reply</dt><dd>{question.ai_reply}</dd></div>
      </dl>}
      {review ? <p>{review.correct ? "1 / 1 point" : "0 / 1 point"}</p> :
        <p>{hasEvidence ? "Select every claim the passage supports." : "Select every correct option."} An exact match earns one point.</p>}
    </>}
    {question.options.map(option => {
      const feedback = review && "option_feedback" in review
        ? review.option_feedback.find(item => item.option_id === option.id) : undefined;
      return <div key={option.id}>
        <label>{multi
          ? <input disabled={disabled} type="checkbox" name={question.id} checked={selected.includes(option.id)}
              onChange={event => change(event.target.checked
                ? [...selected, option.id] : selected.filter(id => id !== option.id))} />
          : <input disabled={disabled} type="radio" name={question.id} checked={value === option.id} onChange={() => change(option.id)} />}
          {option.text}
        </label>
        {feedback && <p className="claim-feedback">
          <strong>{findingLabel(feedback.selected, feedback.supported, hasEvidence)}.</strong> {feedback.explanation}
        </p>}
      </div>;
    })}
    {review?.review_lessons?.length && <p><strong>{review.correct ? "Criterion met · 1 / 1" : "Revisit this criterion · 0 / 1"}</strong></p>}
    {review && "correct_option_id" in review && <p><strong>{review.correct ? "Correct." : "Correct answer: " +
      (question.options.find(o => o.id === review.correct_option_id)?.text ?? review.correct_option_id) + "."}</strong> <span>{review.explanation}</span></p>}
    {review && !review.correct && materials.map((lesson, index, lessons) => {
      const exercise = terraformPractice && !!review.review_lessons?.length && lessons.findIndex(target => target.id === lesson.id) === index
        && terraformExercise(lesson.id);
      return <Fragment key={lesson.id + "/" + index}>
        <p><ReviewLessonLink href={root + "/lessons/" + encodeURIComponent(lesson.id)} question={question.id} number={number}>Review {lesson.title}</ReviewLessonLink></p>
        {exercise && <>
          <p className="small-note">Optional, unscored practice on this lesson’s broader topic.</p>
          {exercise}
        </>}
      </Fragment>;
    })}
    {(findingHref || criterionHref) && <div className="button-row">
      {findingHref && <a href={findingHref}>Open scored finding</a>}
      {criterionHref && <a className="button secondary" href={criterionHref}>Practice the criterion I missed</a>}
    </div>}
  </fieldset>;
}

export function EnrollmentPractice(props: Props) {
  const record = useSavedRecord<EnrollmentAttempt>(props.path, props.onSessionError);
  if (!record.data) return record.error ? <div role="alert" className="notice error">{record.error}
    <button className="text-button" onClick={record.retry}>Try again</button></div> : <p role="status">Opening saved practice…</p>;
  if (props.finding && props.criterionPhase) {
    const attempt = record.data;
    const question = attempt.questions.find(q => q.id === props.finding);
    if (!question || !hasCriterionPractice(attempt, attempt.review?.find(r => r.item_id === props.finding))) {
      return <p role="alert">Criterion practice is unavailable for this finding.</p>;
    }
    return <>
      <CriterionPractice root={props.root} path={props.path} attempt={attempt} question={question} phase={props.criterionPhase}
        checkNumber={props.checkNumber} csrf={props.csrf} onSessionError={props.onSessionError} />
      <LinkedFoundryReviews sources={attempt.foundry_claim_sources ?? []} courseRoot={props.root} />
    </>;
  }
  if (props.finding) return <AssessmentFinding attempt={record.data} finding={props.finding} root={props.root} />;
  if (props.selectedQuestion && (!hasReleasedCriteria(record.data) || !record.data.questions.some(q => q.id === props.selectedQuestion && q.item_id))) {
    return <p role="alert">This criterion is unavailable in this assessment. <a href={props.root + "/criterion-evidence"}>All criterion evidence</a></p>;
  }
  return <TerraformResultExercises key={record.data.id}>
    <PracticeEditor {...props} initial={record.data} reload={record.retry} />
  </TerraformResultExercises>;
}

function AssessmentFinding({ attempt, finding, root }: { attempt: EnrollmentAttempt; finding: string; root: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus({ preventScroll: true }); }, []);
  useRestoreQuestion(attempt.id);
  const question = attempt.questions.find(q => q.id === finding);
  const review = attempt.review?.find(r => r.item_id === finding);
  const resultHref = root + "/attempts/" + encodeURIComponent(attempt.id);
  if (attempt.status !== "submitted" || !question || !review) return <p role="alert">This submitted finding is unavailable.
    {" "}<a href={resultHref}>Open saved assessment</a></p>;
  const returnHref = selectedCriterionPath(root, attempt, question);
  return <section aria-label="Saved assessment finding">
    <div className="page-heading"><div><p className="eyebrow">{attempt.lesson_title} · Release {attempt.pack_revision}</p>
      <h1 ref={heading} tabIndex={-1}>Saved assessment finding</h1></div></div>
    <p>{review.correct ? "Correct" : "Missed"} · Submitted assessment {attempt.score} / {attempt.total}</p>
    <PracticeQuestion root={root} question={question} number={attempt.questions.indexOf(question) + 1} parentLesson={{id:attempt.lesson_id,title:attempt.lesson_title}} review={review} value={savedSelection(question)} disabled change={() => {}} />
    <nav aria-label="Assessment finding actions" className="button-row"><a href={resultHref}>Open full submitted result</a>
      {returnHref && <a href={returnHref}>Return to selected criterion</a>}
      {hasCriterionPractice(attempt, review) && <a className="button secondary"
        href={resultHref + "/findings/" + encodeURIComponent(finding) + "/criterion-practice/immediate"}>Practice the criterion I missed</a>}
      <a href={root + "/lessons/" + encodeURIComponent(attempt.lesson_id)}>Open assessment for another attempt</a></nav>
    <LinkedFoundryReviews sources={attempt.foundry_claim_sources ?? []} courseRoot={root} />
  </section>;
}

function RecommendedNextActivity({ root, coachPath, onSessionError }: Pick<Props, "root" | "onSessionError"> & { coachPath: string }) {
  const coach = useSavedRecord<AI103CoachView>(coachPath, onSessionError);
  const recommendation = coach.data?.recommendation;
  if (!recommendation && !coach.error) return <p role="status">Finding your next activity…</p>;
  return <nav className="button-row" aria-label="Recommended next activity">
    <span className="small-note">Recommended next activity</span>
    <a className="button primary" href={recommendation?.href ?? root + "/coach/course"}>
      {recommendation?.title ?? "Open course coach"}
    </a>
  </nav>;
}

function PracticeEditor({ root, path, csrf, attemptNumber, selectedQuestion, onDirty, onSessionError, courseTitle, coachPath, studyNavigation, initial, reload }: Props & { initial: EnrollmentAttempt; reload: () => void }) {
  const [attempt, setAttempt] = useState(initial);
  const [edits, setEdits] = useState<Record<string, Selection>>({});
  const [status, setStatus] = useState("");
  const mutation = useSavedMutation(onSessionError);
  const dirty = Object.keys(edits).length > 0;
  const active = attempt.status === "in_progress";
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const title = heading.current;
    if (!title) return;
    const focused = document.activeElement;
    // A saved result can arrive after the learner has moved to a course shortcut.
    if (focused === document.body || focused === title.closest("main")) {
      title.focus({ preventScroll: true });
    }
  }, [attempt.id]);
  useRestoreQuestion(attempt.id);
  const wasActive = useRef(active);
  const navigation = isTerraformPracticePackage(attempt.pack_id, attempt.pack_revision) ? studyNavigation : undefined;
  const nextLesson = navigation?.nextLessonFor(attempt.lesson_id);
  const selected = selectedQuestion ? attempt.questions.find(q => q.id === selectedQuestion) : undefined;
  const returnHref = selected && selectedCriterionPath(root, attempt, selected);
  useEffect(() => {
    if (wasActive.current && !active) {
      heading.current?.scrollIntoView({ block: "start" });
      heading.current?.focus({ preventScroll: true });
    }
    wasActive.current = active;
  }, [active]);
  useEffect(() => {
    onDirty(dirty);
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => { window.removeEventListener("beforeunload", warn); onDirty(false); };
  }, [dirty, onDirty]);

  function change(question: Question, value: Selection) {
    setStatus("");
    setEdits(prior => {
      const next = { ...prior };
      if (sameSelection(value, savedSelection(question))) delete next[question.id];
      else next[question.id] = value;
      return next;
    });
  }

  function save(submit: boolean) {
    return mutation.run(async signal => {
      let latest = attempt;
      for (const [id, selection] of Object.entries(edits)) {
        const answer = Array.isArray(selection) ? { option_ids: selection } : { option_id: selection };
        latest = await request<EnrollmentAttempt>(path + "/responses/" + encodeURIComponent(id), {
          method: "PUT", csrf, signal, body: { ...answer, revision: latest.revision },
        });
        if (signal.aborted) return;
        setAttempt(latest);
        setEdits(prior => { const rest = { ...prior }; delete rest[id]; return rest; });
      }
      if (submit && latest.status === "in_progress") {
        latest = await request<EnrollmentAttempt>(path + "/submit", { method: "POST", csrf, signal, body: { revision: latest.revision } });
        if (signal.aborted) return;
        setAttempt(latest);
      }
      onDirty(false);
      setStatus(submit ? "" : "Answers saved to your account.");
    });
  }
  useCourseDraftSave(dirty && active && !mutation.pending && !mutation.conflict ? () => save(false) : null);
  return <section aria-label="Course practice"><div className="page-heading"><div><p className="eyebrow">{courseTitle} · {attempt.lesson_title} · Release {attempt.pack_revision}</p>
    <h1 ref={heading} tabIndex={-1}>{active ? "Knowledge practice" : "Practice result"}</h1></div></div>
    {active ? <p>Deadline <time dateTime={attempt.deadline_at}>{new Date(attempt.deadline_at).toLocaleString()}</time></p>
      : <div className="course-start"><h2>{attempt.score} / {attempt.total}</h2><p>{attempt.status === "expired" ? "Time expired" : "Submitted"} · Knowledge check{attemptNumber && ` · Attempt ${attemptNumber}`} · Started <time dateTime={attempt.started_at}>{new Date(attempt.started_at).toLocaleString()}</time></p>
        {coachPath && attempt.pack_revision === 3 && attempt.status === "submitted" &&
          <RecommendedNextActivity root={root} coachPath={coachPath} onSessionError={onSessionError} />}
        {!navigation && <a href={root + "/lessons/" + encodeURIComponent(attempt.lesson_id)}>Review or retry this activity</a>}
        {navigation && <>
          <nav aria-label="Practice result actions" className="button-row">
            {nextLesson
              ? <button type="button" className="button primary" disabled={navigation.pending} onClick={() => navigation.openLesson(nextLesson.id)}>
                  Continue to {nextLesson.title}
                </button>
              : <a className="button primary" href={root + "/completion"}>Open my Terraform study record</a>}
            <a href={root + "/lessons/" + encodeURIComponent(attempt.lesson_id)}>Review or retry this activity</a>
          </nav>
          {navigation.error && <p role="alert" className="notice error">{navigation.error}</p>}
        </>}
      </div>}
    {selected && returnHref && <nav className="button-row" aria-label="Selected criterion">
      {attempt.status === "submitted" && <a href={root + "/attempts/" + encodeURIComponent(attempt.id) + "/findings/" + encodeURIComponent(selected.id)}>Open my scored finding</a>}
      <a href={returnHref}>Return to selected criterion</a>
    </nav>}
    {attempt.claim_retry_of && <p>Retry of a saved assessment · <a href={root + "/attempts/" + encodeURIComponent(attempt.claim_retry_of)}>Open original practice result</a></p>}
    {attempt.status === "submitted" && attempt.lesson_id === "supported-claims" && attempt.pack_revision === 3 && !!attempt.foundry_claim_sources?.length &&
      <p><a className="button secondary" href={root + "/attempts/" + encodeURIComponent(attempt.id) + "/coach"}>Coach me from my claim-practice result</a></p>}
    <LinkedFoundryReviews sources={attempt.foundry_claim_sources ?? []} courseRoot={root} />
    {attempt.review?.some(row => row.review_lessons?.length) && <h2>Scored criteria</h2>}
    {attempt.questions.map((question, index) => {
      const review = attempt.review?.find(r => r.item_id === question.id);
      const findingHref = hasReleasedCriteria(attempt) && attempt.status === "submitted" && review
        ? root + "/attempts/" + encodeURIComponent(attempt.id) + "/findings/" + encodeURIComponent(question.id) : undefined;
      return <PracticeQuestion terraformPractice={attempt.status === "submitted" && isTerraformPracticePackage(attempt.pack_id, attempt.pack_revision)}
        root={root} number={index + 1} parentLesson={{id:attempt.lesson_id,title:attempt.lesson_title}} findingHref={findingHref} key={question.id} question={question} review={review}
        criterionHref={findingHref && hasCriterionPractice(attempt, review) ? findingHref + "/criterion-practice/immediate" : undefined}
        value={edits[question.id] ?? savedSelection(question)} disabled={!active || mutation.pending || mutation.conflict}
        change={value => change(question, value)} />;
    })}
    {active && <div className="button-row"><button className="button secondary" disabled={!dirty || mutation.pending || mutation.conflict} onClick={() => void save(false)}>Save answers</button>
      <button className="button primary" disabled={mutation.pending || mutation.conflict} onClick={() => void save(true)}>Submit practice</button></div>}
    {mutation.error && <div role="alert" className="notice error"><p>{mutation.error}</p>
      <button className="text-button" onClick={() => { if (!dirty || window.confirm("Replace your unsaved selections with the latest saved answers?")) reload(); }}>Refresh saved answers</button></div>}
    {(status || dirty) && <p role="status">{dirty ? "Unsaved answers" : status}</p>}
  </section>;
}
