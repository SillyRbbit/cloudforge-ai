"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import { CriterionEvidence } from "./criterion-evidence";
import { isTerraformPracticeRelease } from "../lib/certification-library";
import { terraformExercise } from "./terraform-lesson-exercises";
import { CourseCatalog } from "./certification-library";
import { StudyAgenda, studyAgendaHref } from "./study-agenda";
import { ArchivedCheckpoint } from "./checkpoint";
import { CompetencyConnections } from "./competency-connections";
import { FoundryEntry, FoundryLab } from "./foundry-lab";
import { calendarDate } from "./learning";
import { EnrollmentPlan } from "./enrollment-plan";
import { AI103CourseCoach } from "./ai103-course-coach";
import { ClaimPracticeCoach, type ClaimCoachLocation } from "./claim-practice-coach";
import { EnrollmentPractice } from "./enrollment-practice";
import type { CriterionPhase } from "./criterion-practice";

import type { CriterionExportSelection, EnrollmentProgress, EnrollmentStudyPlan,
  EnrolledLesson } from "../lib/types";
type Controls = { csrf: string; onSessionError: (error: unknown) => Promise<boolean> };
export type CourseLocation = { id: string; page: "overview" | "completion" | "resume" | "lessons" | "attempts" | "recheck-coach" | "criterion-evidence"; target: string;
  exportSelection?: CriterionExportSelection | null; sourceAttempt?: string; selectedQuestion?: string; criterionItem?: string; finding?: string; criterionPhase?: CriterionPhase; checkNumber?: number; recheck?: string };
export const catalogHref = "#certifications";
const encode = encodeURIComponent;

type FoundryLocation = { page: "foundry-lab"; id: string; target: string; cleanup: boolean; claim?: "count" | "restock" };

type SourceResultLocation = { page: "source-result"; id: string; runId: string; resultId: string };

export function courseLocation(hash: string, search: string): "catalog" | "agenda" | "invalid" | CourseLocation | SourceResultLocation | FoundryLocation | ClaimCoachLocation | null {
  const referringEnrollment = new URLSearchParams(search).get("fromEnrollment");
  if (referringEnrollment && hash.startsWith("#checkpoint/")) {
    const source = /^#checkpoint\/([^/]+)\/result\/([^/]+)$/.exec(hash);
    if (!source) return "invalid";
    return { page: "source-result", id: referringEnrollment, runId: source[1], resultId: source[2] };
  }
  if (hash === catalogHref) return "catalog";
  if (hash === studyAgendaHref.slice(1)) return "agenda";
  if (!/^#enrollments(?:\/|$)/.test(hash)) return null;
  try {
    const [, id, page, target, ...more] = hash.slice(1).split("/").map(decodeURIComponent);
    if (!id) return "invalid";
    if (page === "coach" && target && !more.length) return { id, page: "overview", target };
    if ((page === "completion" || page === "criterion-evidence") && !target && !more.length) return { id, page, target: "" };
    if (page === "criterion-evidence" && target === "export") {
      if (!more.length) return { id, page, target, exportSelection: null };
      const [form_id, item_id, attempt_id, question_id, phase, number] = more;
      const delayed = more.length === 6 && phase === "delayed" && /^[1-9]\d*$/.test(number) && Number.isSafeInteger(Number(number));
      if (form_id && item_id && attempt_id && question_id && (more.length === 4 || delayed)) {
        return { id, page, target, exportSelection: { form_id, item_id, attempt_id, question_id, delayed_check_number: delayed ? Number(number) : null } };
      }
      return "invalid";
    }
    if (page === "criterion-evidence" && target && more[0]) {
      if (more.length === 1) return { id, page, target, criterionItem: more[0] };
      if (more.length === 4 && more[1] === "from" && more[2] && more[3]) {
        return { id, page, target, criterionItem: more[0], sourceAttempt: more[2], selectedQuestion: more[3] };
      }
      return "invalid";
    }
    if (page === "attempts" && target && more.length === 2 && more[0] === "for-criterion" && more[1]) {
      return { id, page, target, selectedQuestion: more[1] };
    }
    if (page === "attempts" && target && more[0] === "findings" && more[1]) {
      const finding = more[1];
      if (more.length === 2) return { id, page, target, finding };
      if (more[2] === "criterion-practice" && (more[3] === "immediate" || more[3] === "delayed")) {
        const criterionPhase = more[3];
        if (more.length === 4) return { id, page, target, finding, criterionPhase };
        const coach = criterionPhase === "delayed" && more.length === 7 && more[6] === "coach";
        if ((more.length === 6 || coach) && more[4] === "checks" && /^[1-9]\d*$/.test(more[5]) && Number.isSafeInteger(Number(more[5]))) {
          if (coach) return { id, page: "recheck-coach", target: "course", recheck: hash.slice(0, hash.lastIndexOf("/")) };
          return { id, page, target, finding, criterionPhase, checkNumber: Number(more[5]) };
        }
      }
      return "invalid";
    }
    if (page === "attempts" && target && more[0] === "coach") {
      if (more.length === 1) return { page: "claim-coach", id, attempt: target };
      if (more[1] === "claims" && more[2] && more[3]) {
        const detail = { page: "claim-coach" as const, id, attempt: target, claim: { question: more[2], option: more[3] } };
        if (more.length === 4) return detail;
        if (more[4] === "fresh-practice") {
          const delayed = more[5] === "delayed-review";
          const review = delayed ? { ...detail, fresh: true, delayed: true } : { ...detail, fresh: true };
          const rest = more.slice(delayed ? 6 : 5);
          if (!rest.length) return review;
          const recheckCoach = delayed && rest.length === 3 && rest[2] === "coach";
          if ((rest.length === 2 || recheckCoach) && rest[0] === "checks" && /^[1-9]\d*$/.test(rest[1]) && Number.isSafeInteger(Number(rest[1]))) {
            return { ...review, check: Number(rest[1]), recheckCoach };
          }
        }
      }
      return "invalid";
    }
    if (page === "foundry-lab" && target && more.length === 2 && more[0] === "claims" && (more[1] === "count" || more[1] === "restock")) {
      return { id, page, target, claim: more[1], cleanup: false };
    }
    if (page === "foundry-lab" && (more.length === 0 || (target && more.length === 1 && more[0] === "cleanup"))) {
      return { id, page, target: target ?? "", cleanup: more.length === 1 };
    }
    if (more.length) return "invalid";
    if (!page && !target) return { id, page: "overview", target: "" };
    if (page === "resume" && !target) return { id, page, target: "" };
    if ((page === "lessons" || page === "attempts") && target) return { id, page, target };
  } catch { /* Invalid local bookmark. */ }
  return "invalid";
}

function Loading({ error, retry }: { error: string; retry: () => void }) {
  return error ? <div className="notice error" role="alert"><p>{error}</p><button className="text-button" onClick={retry}>Try again</button></div>
    : <p role="status">Opening your course records…</p>;
}

function CourseHeading({ title, context }: { title: string; context?: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus({ preventScroll: true }); }, [title]);
  return <div className="page-heading"><div>{context && <p className="eyebrow">{context}</p>}
    <h1 tabIndex={-1} ref={heading}>{title}</h1></div></div>;
}

function resumeUrl(progress: EnrollmentProgress, root: string) {
  const {kind, target_id, lesson_id} = progress.resume;
  if (progress.course.is_cka) {
    if (kind === "final" && target_id) return "/?course=cka#course/final/" + encode(target_id);
    if (kind === "practice" && lesson_id) return "/?course=cka#practice/" + encode(lesson_id) + (target_id && target_id !== lesson_id ? "/" + encode(target_id) : "");
    if (kind === "lesson" && (lesson_id || target_id)) return "/?course=cka#lesson/" + encode((lesson_id || target_id)!);
    return "/?course=cka#course";
  }
  if (kind === "practice" && target_id) return root + "/attempts/" + encode(target_id);
  if (kind === "lesson" && (lesson_id || target_id)) return root + "/lessons/" + encode((lesson_id || target_id)!);
  return root;
}

function EnrollmentWorkspace({ route, csrf, onSessionError, onDirty, operatorLabs }: Controls & {
  operatorLabs: boolean; route: CourseLocation; onDirty: (dirty: boolean) => void;
}) {
  const api = "/enrollments/" + encode(route.id);
  const root = "#" + api.slice(1);
  const state = useSavedRecord<EnrollmentProgress>(api + "/progress", onSessionError);
  const mutation = useSavedMutation(onSessionError);
  const [planVersion, setPlanVersion] = useState(0);
  const [coachVersion, setCoachVersion] = useState(0);
  const resume = state.data && resumeUrl(state.data, root);
  useEffect(() => {
    if (route.page === "resume" && resume) window.location.replace(resume);
  }, [route.page, resume]);
  if (!state.data) return <Loading {...state} />;
  if (route.page === "resume") return <p role="status">Opening your saved activity…</p>;
  const {course, lessons, attempts, study_path: studyPath} = state.data;
  const hasCoach = course.vendor_id === "microsoft" && course.certification_id === "ai-103"
    && course.exam_version === "2026-04-16" && course.enrolled_revision === 3;
  const terraformRecord = isTerraformPracticeRelease(course, course.enrolled_revision);
  if (!hasCoach && ((route.page === "overview" && route.target) || (route.page === "completion" && !terraformRecord) || route.page === "recheck-coach" || route.page === "criterion-evidence" || route.finding || route.selectedQuestion)) {
    return <><h1>Course link unavailable</h1><a href={root}>Course overview</a></>;
  }
  const pathIndex = studyPath?.indexOf(route.target) ?? -1;
  const nextId = pathIndex >= 0 ? studyPath?.[pathIndex + 1] : undefined;
  const nextLesson = lessons.find(l => l.id === nextId);
  const firstLesson = lessons.find(l => l.id === studyPath?.[0]);
  const context = course.vendor_id.toUpperCase() + " · " + course.exam_version + " · Release " + course.enrolled_revision;
  const coach = <AI103CourseCoach key={coachVersion} scope={route.target || "course"} enrollmentId={route.id}
    recheck={route.recheck} csrf={csrf} onSessionError={onSessionError} onPlanChanged={() => setPlanVersion(v => v + 1)} />;
  function openLesson(lessonId: string) {
    void mutation.run(async signal => {
      await request(api + "/position", {method:"PUT", csrf, signal, body:{lesson_id:lessonId}});
      if (!signal.aborted) window.location.assign(course.is_cka ? "/?course=cka#lesson/" + encode(lessonId) : root + "/lessons/" + encode(lessonId));
    });
  }
  return <>
    <nav aria-label="Course navigation" className="course-tools button-row">{route.page !== "overview" && <span className="small-note">{course.title} · {course.exam_version}</span>}{route.page !== "overview" && <a className="text-button" href={root}>Course overview</a>}
      <a className="text-button" href={catalogHref}>Switch course</a></nav>
    {route.page === "recheck-coach" ? coach
      : route.page === "criterion-evidence" ? <>
        {!route.criterionItem && <CourseHeading title={route.exportSelection !== undefined ? "Export my AI-103 criterion evidence" : "My AI-103 evidence by criterion"} context={context} />}
        <CriterionEvidence exportSelection={route.exportSelection} path={api + "/criterion-evidence"} root={root} formId={route.target} itemId={route.criterionItem}
          sourceAttempt={route.sourceAttempt} selectedQuestion={route.selectedQuestion} csrf={csrf} onSessionError={onSessionError} />
      </>
      : route.page === "completion" && terraformRecord ? <TerraformStudyRecord key={api} progress={state.data}
        root={root} api={api} onSessionError={onSessionError} />
      : route.page === "completion" ? <CourseRecord progress={state.data} root={root} />
      : route.page === "lessons" ? <PortableLesson terraformPractice={terraformRecord} id={route.target} nextLesson={nextLesson} openLesson={openLesson} api={api} root={root} courseTitle={course.title} csrf={csrf} onSessionError={onSessionError} />
      : route.page === "attempts" ? <EnrollmentPractice root={root} path={api + "/attempts/" + encode(route.target)} finding={route.finding} selectedQuestion={route.selectedQuestion}
        criterionPhase={route.criterionPhase} checkNumber={route.checkNumber} courseTitle={course.title} csrf={csrf} onDirty={onDirty} onSessionError={onSessionError}
        coachPath={hasCoach ? api + "/coach" : undefined} />
      : <>
        <CourseHeading title={course.title} context={context} />
        <section className="course-start" aria-label="Course progress"><h2>Your progress</h2>
          <p>{state.data.lessons_completed} of {course.lesson_count} lessons studied · {attempts.filter(a=>a.status !== "in_progress").length} saved practice results</p>
          {studyPath && <p>Lessons track self-reported study. Scenario checks score your decisions using supplied local evidence. Live service operations require separate verification.</p>}
          <div className="button-row">{firstLesson && !attempts.length && !state.data.lessons_completed && state.data.resume.lesson_id === firstLesson.id
            ? <button className="button primary" disabled={mutation.pending} onClick={() => openLesson(firstLesson.id)}>Start course</button>
            : resume && resume !== root && <a className="button primary" href={resume}>Resume activity</a>}
            {terraformRecord && <a href={root + "/completion"}>My Terraform study record</a>}
            {hasCoach && <EvidenceEntry root={root} />}
            {course.is_cka && <a className="text-button" href="/?course=cka#course">Open CKA course</a>}</div>
        </section>
        {mutation.error && <p role="alert" className="notice error">{mutation.error}</p>}
        {hasCoach && <>
          {coach}
          {operatorLabs && <FoundryEntry enrollmentId={route.id} onSessionError={onSessionError} />}
        </>}
        <CompetencyConnections enrollmentId={route.id} onSessionError={onSessionError} />
        <section aria-label="Course lessons"><h2>{studyPath ? "Study path" : "Lessons"}</h2><div className="cert-grid">{lessons.map(l=><article key={l.id} className="cert-card" aria-label={l.title}>
          {studyPath && <p className="eyebrow">{studyPath.includes(l.id) ? `Step ${studyPath.indexOf(l.id) + 1} of ${studyPath.length}` : "Supplementary practice"}</p>}
          <h3>{l.title}</h3>{l.domains?.length === 1 && <p>{l.domains[0]}</p>}<p>{l.completed ? "Studied · " : ""}{l.question_count} practice questions</p>
          <button className="button secondary" disabled={mutation.pending} onClick={()=>openLesson(l.id)}>{l.practice_only ? "Open practice" : "Open lesson"}</button>
        </article>)}</div></section>
        {!course.is_cka && <EnrollmentPlan enrollmentId={route.id} csrf={csrf} onDirty={onDirty} onOpenLesson={openLesson}
          refreshVersion={planVersion} onDateSaved={() => setCoachVersion(v => v + 1)} lessons={lessons.filter(l=>!l.practice_only)}
          allowSavedStudyActions={terraformRecord} />}
        {attempts.length > 0 && <section aria-label="Saved practice" className="course-syllabus"><h2>Saved practice</h2>
          <ul className="cert-attempts">{attempts.map(a=><li key={a.id}><span>{lessons.find(l=>l.id===a.lesson_id)?.title ?? a.lesson_id}
            {" · "}{a.status === "in_progress" ? "In progress" : `${a.score} / ${a.total}`}</span>
            <a className="text-button" href={course.is_cka ? (a.status === "in_progress" ? "/?course=cka#practice/" + encode(a.lesson_id) + "/" + encode(a.id) : "/#history/" + encode(a.id) + "/" + encode(a.lesson_id)) : root + "/attempts/" + encode(a.id)}>{a.status === "in_progress" ? "Resume practice" : "Open result"}</a></li>)}</ul>
        </section>}
      </>}
  </>;
}

function EvidenceEntry({ root }: { root: string }) {
  return <a href={root + "/criterion-evidence"}>Show my AI-103 evidence by criterion</a>;
}

function TerraformAttemptLink({ attempt, href, number }: {
  attempt: EnrollmentProgress["attempts"][number]; href: string; number: number;
}) {
  if (attempt.status === "in_progress") return <>
    <a href={href}>Resume practice · Attempt {number}</a>
    {" · Deadline "}<time dateTime={attempt.deadline_at}>{new Date(attempt.deadline_at).toLocaleString()}</time>
  </>;
  return <a href={href}>Attempt {number} · {attempt.status === "expired" ? "Expired" : "Submitted"}
    {attempt.score !== null && ` · ${attempt.score} / ${attempt.total}`}</a>;
}

type RecordProps = { progress: EnrollmentProgress; root: string };

function TerraformStudyRecord({ progress, root, api, onSessionError }: RecordProps & Pick<Controls, "onSessionError"> & { api: string }) {
  const plan = useSavedRecord<EnrollmentStudyPlan>(api + "/study-plan", onSessionError);
  return <CourseRecord progress={progress} root={root} terraformPlan={plan} />;
}

function CourseRecord({ progress, root, terraformPlan }: RecordProps & {
  terraformPlan?: ReturnType<typeof useSavedRecord<EnrollmentStudyPlan>>;
}) {
  const terraform = terraformPlan !== undefined;
  const dates = new Map(terraformPlan?.data?.entries.map(entry => [entry.lesson_id, entry.scheduled_date]));
  const path = progress.study_path ?? [];
  return <>
    <CourseHeading title={terraform ? "My Terraform study record" : "Course completion record"} context={progress.course.title} />
    {terraform
      ? <p>Study marks record lessons you marked as studied. Optional browser exercises leave study marks and scores unchanged.</p>
      : <><p>Study marks are self-reported. Each score opens the saved local assessment.</p><p><EvidenceEntry root={root} /></p></>}
    {terraform && progress.attempts.length === 0 && <p>No saved practice attempts yet.</p>}
    {terraformPlan?.error && <div className="notice error" role="alert">
      Study dates could not be loaded. <button type="button" className="text-button" onClick={terraformPlan.retry}>Retry study dates</button>
    </div>}
    <ul className={terraform ? "course-syllabus study-record" : "course-syllabus"}>{path.map(id => {
      const lesson = progress.lessons.find(row => row.id === id);
      if (!lesson) return null;
      const results = progress.attempts.filter(a => a.lesson_id === id);
      const assessment = terraform && (id.startsWith("check-") || id === "cumulative-check" || id === "integrated-capstone");
      const scheduledDate = dates.get(id);
      const studyMark = lesson.completed ? "Marked studied" : "No study mark";
      return <li key={id}><a href={root + "/lessons/" + encode(id)}>{lesson.title}</a>
        {" · "}{assessment ? "Assessment" : studyMark}
        {scheduledDate && <> · Scheduled for <time dateTime={scheduledDate}>{calendarDate(scheduledDate)}</time></>}
        {results.length > 0 && <ul>{results.map((a, index) => {
          const href = root + "/attempts/" + encode(a.id);
          return <li key={a.id}>{terraform
            ? <TerraformAttemptLink attempt={a} href={href} number={results.length - index} />
            : <a href={href}>{a.status === "in_progress" ? "Resume assessment" : (a.status === "expired" ? "Expired" : "Submitted") + " · " + a.score + " / " + a.total}</a>}
          </li>;
        })}</ul>}
      </li>;
    })}</ul>
  </>;
}

function PortableLesson({ terraformPractice, id, api, root, courseTitle, csrf, onSessionError, nextLesson, openLesson }: Controls & {
  terraformPractice: boolean; id: string; api: string; root: string; courseTitle: string;
  nextLesson?: EnrollmentProgress["lessons"][number]; openLesson: (id: string) => void;
}) {
  const path = api + "/lessons/" + encode(id);
  const record = useSavedRecord<EnrolledLesson>(path, onSessionError);
  const mutation = useSavedMutation(onSessionError);
  const startKey = useRef<string | null>(null);
  if (!record.data) return <Loading {...record} />;
  const lesson = record.data;
  function start() {
    void mutation.run(async signal=>{
      startKey.current ??= crypto.randomUUID();
      const a = await request<{id:string}>(api + "/attempts",{method:"POST",csrf,signal,body:{lesson_id:id},idempotencyKey:startKey.current});
      if (!signal.aborted) window.location.hash=root + "/attempts/" + encode(a.id);
    });
  }
  return <><CourseHeading title={lesson.title} context={courseTitle} />
    {!lesson.practice_only && <article className="portable-lesson"><p className="lead">{lesson.learning_outcome}</p>
      {lesson.prerequisites?.length && <nav aria-label="Prerequisite lessons"><h2>Before this lesson</h2><ul>
        {lesson.prerequisites.map(p => <li key={p.id}><a href={root + "/lessons/" + encode(p.id)}>{p.title}</a></li>)}
      </ul></nav>}
      {lesson.sources ? lesson.body.split(/\n\s*\n/).map((text, i) => <p key={i}>{text}</p>) : <p>{lesson.body}</p>}
      <h2>Worked example</h2>{lesson.sources ? lesson.worked_example.split(/\n\s*\n/).map((text, i) => <p key={i}>{text}</p>) : <p>{lesson.worked_example}</p>}
      {!!lesson.sources?.length && <details><summary>Sources and revisions</summary><ul>{lesson.sources.map(source =>
        <li key={source.id}><a href={source.url} target="_blank" rel="noreferrer">{source.id.replaceAll("-", " ")}</a>{" · "}<code>{source.revision}</code></li>
      )}</ul></details>}</article>}
    {terraformPractice && !lesson.practice_only && terraformExercise(lesson.id)}
    <div className="button-row">{!lesson.practice_only && <button className="button secondary" disabled={mutation.pending}
      onClick={()=>void mutation.run(async signal=>{await request(path + "/completion",{method:"PUT",csrf,signal,body:{completed:!lesson.completed}}); if (!signal.aborted) record.retry();})}>
      {lesson.completed ? "Mark as unread" : "Mark as studied"}</button>}
      {lesson.question_count > 0 && <button className="button primary" disabled={mutation.pending} onClick={start}>Start practice</button>}</div>
    {nextLesson && <p><button className="text-button" onClick={() => openLesson(nextLesson.id)}>Continue to {nextLesson.title}</button></p>}
    {mutation.error && <p className="notice error" role="alert">{mutation.error}</p>}
  </>;
}

export function CertificationPanel({ location, operatorLabs, ...controls }: Controls & {
  operatorLabs: boolean; location: NonNullable<ReturnType<typeof courseLocation>>; onDirty: (dirty:boolean)=>void;
}) {
  if (location === "invalid") return <><h1>Course link unavailable</h1><a href={catalogHref}>Certification catalog</a></>;
  if (location === "catalog") return <CourseCatalog {...controls} />;
  if (location === "agenda") return <StudyAgenda onSessionError={controls.onSessionError} />;
  if (location.page === "claim-coach") return <ClaimPracticeCoach location={location} csrf={controls.csrf} onSessionError={controls.onSessionError} />;
  if (location.page === "foundry-lab" && !operatorLabs) return <>
    <h1>Operator access required</h1><p>This activity is reserved for the operator.</p>
    <a href={"#enrollments/" + encode(location.id)}>Course overview</a>
  </>;
  if (location.page === "foundry-lab") return <FoundryLab enrollmentId={location.id} attemptId={location.target}
    cleanup={location.cleanup} claim={location.claim} csrf={controls.csrf} onSessionError={controls.onSessionError} />;
  if (location.page === "source-result") return <>
    <nav className="course-tools" aria-label="Course navigation">
      <a className="text-button" href={"/#enrollments/" + encode(location.id)}>Return to course overview</a>
    </nav>
    <ArchivedCheckpoint runId={location.runId} resultId={location.resultId} onSessionError={controls.onSessionError} />
  </>;
  return <EnrollmentWorkspace route={location} operatorLabs={operatorLabs} {...controls} />;
}
