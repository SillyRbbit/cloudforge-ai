"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import { ExportActions } from "./evidence-export-actions";
import type { CriterionAssessmentTarget, CriterionEvidenceView, CriterionExportSelection } from "../lib/types";
import styles from "./criterion-evidence.module.css";

type Criterion = CriterionEvidenceView["domains"][number]["criteria"][number];
type Evidence = Criterion["history"][number];
type Filter = "all" | "missed" | "independent" | "unassessed";

function unresolved(event: Evidence | null) {
  return event?.outcome === "missed" || event?.outcome === "incorrect";
}

function outcome(event: Evidence) {
  switch (event.outcome) {
    case null: return "Outcome not recorded";
    case "met": return "Criterion met";
    case "missed": return "Criterion missed";
    case "incorrect": return event.hint_used == null ? "Missed · hint use unknown" : event.hint_used ? "Missed with a hint" : "Missed";
    case "assisted": return "Hinted pass";
    case "correction": return event.hint_used == null ? "Correction · hint use unknown" : event.hint_used ? "Hinted correction" : "Correction";
    case "repeat": return event.hint_used == null ? "Repeat pass · hint use unknown" : event.hint_used ? "Repeat pass with a hint" : "Repeat pass";
    case "first_unassisted": return "Fresh first unassisted pass";
  }
}

function matches(criterion: Criterion, filter: Filter) {
  switch (filter) {
    case "missed": return unresolved(criterion.latest);
    case "independent": return criterion.independent_passes.length > 0;
    case "unassessed": return !criterion.latest;
    case "all": return true;
  }
}

function eventName(event: Evidence) {
  if (event.kind === "assessment") return "Assessment finding";
  return (event.kind === "immediate" ? "Immediate practice" : "Delayed recheck") + " · Check " + event.number;
}

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function assessmentGrade(event: Evidence) {
  if (event.outcome === "met") return "Met · 1/1";
  return event.outcome === "missed" ? "Missed · 0/1" : "Score not recorded";
}

function RecordedAt({ event }: { event: Evidence }) {
  if (event.checked_at == null) return <span className={styles.muted}>Date not recorded</span>;
  const date = new Date(event.checked_at * 1000);
  return <time dateTime={date.toISOString()}>{dateFormat.format(date)}</time>;
}

export function criterionEvidencePath(root: string, form: string, item: string, source?: { attempt: string; question: string }) {
  const criterion = root + "/criterion-evidence/" + encodeURIComponent(form) + "/" + encodeURIComponent(item);
  return source ? criterion + "/from/" + encodeURIComponent(source.attempt) + "/" + encodeURIComponent(source.question) : criterion;
}

function assessmentScope(preview: NonNullable<Criterion["assessment_preview"]>) {
  const minutes = Math.floor(preview.time_limit_seconds / 60);
  const seconds = preview.time_limit_seconds % 60;
  const limit = [minutes && minutes + " min", seconds && seconds + " sec"].filter(Boolean).join(" ");
  return `${preview.question_count} questions · ${limit} time limit`;
}

function CriterionRow({ criterion, root }: { criterion: Criterion; root: string }) {
  const { latest, history, independent_passes: independent } = criterion;
  const assessment = history.find(event => event.kind === "assessment");
  const assessments = history.filter(event => event.kind === "assessment").reverse();
  const sourceNumbers = new Map(assessments.map((event, index) => [event.href, index + 1]));
  return <article className={styles.row} data-testid={"criterion-" + criterion.item_id}
    aria-label={criterion.title + " · " + criterion.form_title}>
    <div className={styles.identity}>
      <h3>{criterion.title}</h3><p>{criterion.form_title} · {criterion.objective_id}</p>
    </div>
    <div className={styles.finding}>
      {latest ? <>
        <strong className={unresolved(latest) ? styles.missed : undefined}>{unresolved(latest) ? "Unresolved miss" : outcome(latest)}</strong>
        {latest.kind === "delayed" && <a href={latest.href}>Latest delayed recheck · Check {latest.number}</a>}
        {assessment && <a href={assessment.href}>Latest assessment finding · {assessmentGrade(assessment)}</a>}
        {latest.coach_href && <a href={latest.coach_href}>Coach me from this recheck</a>}
      </> : <><span className={styles.muted}>Unassessed</span>
        {criterion.assessment_preview && <>
          <span>{assessmentScope(criterion.assessment_preview)}</span>
          <a href={criterionEvidencePath(root, criterion.form_id, criterion.item_id)}>Assess this criterion</a>
        </>}
      </>}
    </div>
    <div className={styles.independent}>{independent.map(event =>
      <div key={event.href}><span>Independent delayed evidence</span><a href={event.href}>Fresh first unassisted pass</a><RecordedAt event={event} /></div>
    )}</div>
    {history.length > 0 && <details className={styles.history}>
      <summary>Evidence history ({history.length})</summary>
      <ol>{history.map(event => <li key={event.href}>
        <div><a href={event.href}>Submission {sourceNumbers.get(event.source_href)} · {eventName(event)}</a> · {outcome(event)}</div>
        <RecordedAt event={event} />
        {event.kind !== "assessment" && <div className={styles.links}>
          <a href={event.source_href}>Original assessment finding</a>
          {event.coach_href && <a href={event.coach_href}>Coach me from this recheck</a>}
        </div>}
      </li>)}</ol>
    </details>}
  </article>;
}

type EvidenceProps = {
  path: string; root: string; csrf: string; onSessionError: (error: unknown) => Promise<boolean>;
};

function exportPath(root: string, selection: CriterionExportSelection) {
  const finding = [selection.form_id, selection.item_id, selection.attempt_id, selection.question_id].map(encodeURIComponent).join("/");
  const check = selection.delayed_check_number;
  return root + "/criterion-evidence/export/" + finding + (check == null ? "" : "/delayed/" + check);
}

function CriterionExport({ domains, selection, path, root, csrf, onSessionError }: EvidenceProps & {
  domains: CriterionEvidenceView["domains"]; selection: CriterionExportSelection | null;
}) {
  const base = root + "/criterion-evidence/export";
  const prefix = root + "/attempts/";
  const options = domains.flatMap(domain => domain.criteria.flatMap(criterion => {
    const sources = criterion.history.filter(event => event.kind === "assessment");
    return sources.flatMap((event, index) => {
      if (!event.href.startsWith(prefix)) return [];
      const match = /^([^/]+)\/findings\/([^/]+)$/.exec(event.href.slice(prefix.length));
      if (!match) return [];
      const value = exportPath(root, { form_id: criterion.form_id, item_id: criterion.item_id, attempt_id: match[1],
        question_id: match[2], delayed_check_number: null });
      const label = [criterion.form_title, criterion.title, "Submission " + (sources.length - index), assessmentGrade(event)].join(" · ");
      return [{ value, label, criterion, event }];
    });
  }));
  const findingPath = selection && exportPath(root, { ...selection, delayed_check_number: null });
  const finding = options.find(option => option.value === findingPath);
  const checks = finding?.criterion.history.filter(event => event.kind === "delayed" && event.source_href === finding.event.href) ?? [];
  const number = selection?.delayed_check_number;
  const missingCheck = number != null && !checks.some(event => event.number === number);
  return <section className="evidence-export" aria-label="Criterion evidence export">
    <a href={root + "/criterion-evidence"}>All criterion evidence</a>
    {selection && (!finding || missingCheck) && <p role="alert" className="notice error">
      The saved selection is unavailable. Choose another finding or delayed check.
    </p>}
    {!options.length ? <p>A submitted assessment finding is needed for an export.</p> : <>
      <label>Scored assessment finding
        <select value={finding?.value ?? ""} onChange={event => { window.location.hash = event.target.value || base; }}>
          <option value="">Choose a finding</option>
          {options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
      </label>
      {finding && selection && <>
        <p><a href={finding.event.href}>Open selected finding</a> · <RecordedAt event={finding.event} /></p>
        <label>Delayed check (optional)
          <select value={number ?? ""} disabled={!checks.length && !missingCheck} onChange={event => {
            window.location.hash = exportPath(root, { ...selection, delayed_check_number: event.target.value ? Number(event.target.value) : null });
          }}>
            <option value="">Finding only</option>
            {missingCheck && <option value={number} disabled>Unavailable · Check {number}</option>}
            {checks.map(check => <option key={check.href} value={check.number!}>Check {check.number} · {outcome(check)}</option>)}
          </select>
        </label>
      </>}
      {selection && finding && !missingCheck ? <ExportActions key={JSON.stringify([path, selection, csrf])}
        path={path} csrf={csrf} onSessionError={onSessionError} selection={selection} filename="cloudforge-ai103-criterion-evidence-v1.json" />
        : <button className="button secondary" disabled>Preview JSON</button>}
    </>}
  </section>;
}

function SelectedCriterion({ criterion, root, path, csrf, onSessionError, reload, pinned }: EvidenceProps & {
  criterion: Criterion; reload: () => void; pinned?: Evidence;
}) {
  const mutation = useSavedMutation(onSessionError);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus({ preventScroll: true }); }, []);
  const preview = criterion.assessment_preview;
  function openAssessment() {
    if (!preview) return;
    void mutation.run(async signal => {
      const start = await request<CriterionAssessmentTarget>(
        path + "/" + encodeURIComponent(criterion.form_id) + "/" + encodeURIComponent(criterion.item_id) + "/start",
        { method: "POST", csrf, signal, body: {
          previous_attempt_id: preview.previous_attempt_id, resume_attempt_id: preview.resume_attempt_id,
        } });
      if (!signal.aborted) window.location.hash = root + "/attempts/" + encodeURIComponent(start.attempt_id)
        + "/for-criterion/" + encodeURIComponent(start.question_id);
    });
  }
  return <>
    <a href={root + "/criterion-evidence"}>All criterion evidence</a>
    <div className="page-heading"><div><p className="eyebrow">{criterion.form_title} · {criterion.objective_id}</p>
      <h1 ref={heading} tabIndex={-1}>{criterion.title}</h1></div></div>
    {pinned && <p className="course-start">Selected submission · {assessmentGrade(pinned)} · <RecordedAt event={pinned} />
      {" "}<a href={pinned.href}>Open my scored finding</a></p>}
    {preview ? <section className="course-start" aria-label="Assessment preview">
      <h2>{criterion.form_title}</h2>
      <p>{assessmentScope(preview)}</p>
      <p>{preview.resume_attempt_id
        ? "Resume the full assessment with your saved answers and original deadline."
        : "You’ll take the full assessment. The timer begins when you start."}</p>
      <button className="button primary" onClick={openAssessment} disabled={mutation.pending || mutation.conflict}>
        {preview.resume_attempt_id ? "Resume assessment" : "Start assessment"}</button>
      {mutation.error && <p role="alert" className="notice error">{mutation.error}{" "}
        {mutation.conflict && <button className="text-button" onClick={reload}>Refresh preview</button>}</p>}
    </section> : <CriterionRow criterion={criterion} root={root} />}
  </>;
}

export function CriterionEvidence({ path, root, formId, itemId, sourceAttempt, selectedQuestion, exportSelection, csrf, onSessionError }: EvidenceProps & {
  formId: string; itemId?: string; sourceAttempt?: string; selectedQuestion?: string; exportSelection?: CriterionExportSelection | null;
}) {
  const saved = useSavedRecord<CriterionEvidenceView>(path, onSessionError);
  const [domainId, setDomainId] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  if (!saved.data) return saved.error ? <div role="alert" className="notice error">{saved.error}{" "}
    <button className="text-button" onClick={saved.retry}>Reload evidence</button></div> : <p role="status">Loading criterion evidence…</p>;
  const domains = saved.data.domains;
  if (exportSelection !== undefined) return <CriterionExport domains={domains} selection={exportSelection} path={path}
    root={root} csrf={csrf} onSessionError={onSessionError} />;
  if (itemId) {
    const criterion = domains.flatMap(domain => domain.criteria).find(row => row.item_id === itemId && row.form_id === formId);
    if (!criterion) return <p role="alert">This criterion is unavailable. <a href={root + "/criterion-evidence"}>All criterion evidence</a></p>;
    const sourceHref = sourceAttempt && selectedQuestion
      ? root + "/attempts/" + encodeURIComponent(sourceAttempt) + "/findings/" + encodeURIComponent(selectedQuestion) : undefined;
    const pinned = sourceHref ? criterion.history.find(e => e.kind === "assessment" && e.href === sourceHref) : undefined;
    if (sourceHref && !pinned) return <p role="alert">This criterion has no such saved finding. <a href={root + "/criterion-evidence"}>All criterion evidence</a></p>;
    return <SelectedCriterion criterion={criterion} pinned={pinned} root={root} path={path} csrf={csrf}
      onSessionError={onSessionError} reload={saved.retry} />;
  }
  const visible = domains.filter(domain => !domainId || domain.id === domainId).map(domain =>
    ({ ...domain, criteria: domain.criteria.filter(criterion => matches(criterion, filter)) })).filter(domain => domain.criteria.length);
  const count = visible.reduce((total, domain) => total + domain.criteria.length, 0);
  const total = domains.reduce((sum, domain) => sum + domain.criteria.length, 0);
  return <div className={styles.evidence}>
    <p><a href={root + "/criterion-evidence/export"}>Export my AI-103 criterion evidence</a></p>
    <div className={styles.filters}>
      <div><label htmlFor="criterion-domain">Domain</label><select id="criterion-domain" value={domainId} onChange={e => setDomainId(e.target.value)}>
        <option value="">All domains</option>{domains.map(domain => <option key={domain.id} value={domain.id}>{domain.title}</option>)}
      </select></div>
      <div><label htmlFor="criterion-filter">Evidence filter</label><select id="criterion-filter" value={filter} onChange={e => setFilter(e.target.value as Filter)}>
        <option value="all">All criteria</option><option value="missed">Unresolved misses</option>
        <option value="independent">Independent delayed passes</option><option value="unassessed">Unassessed</option>
      </select></div>
    </div>
    <p role="status" className={styles.count}>{count} of {total} criteria shown</p>
    {visible.map(domain => <section key={domain.id} aria-label={domain.title} className={styles.domain}>
      <h2>{domain.title}</h2>{domain.criteria.map(criterion =>
        <CriterionRow key={criterion.item_id} criterion={criterion} root={root} />)}
    </section>)}
    {!count && <div className={styles.empty}><p>No criteria match these filters.</p>
      <button className="button secondary" onClick={() => { setDomainId(""); setFilter("all"); }}>Clear filters</button></div>}
  </div>;
}
