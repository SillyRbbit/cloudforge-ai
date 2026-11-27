"use client";

import { useState } from "react";
import { useSavedRecord } from "../lib/use-saved-record";
import type { CriterionEvidenceView } from "../lib/types";
import styles from "./criterion-evidence.module.css";

type Criterion = CriterionEvidenceView["domains"][number]["criteria"][number];
type Evidence = Criterion["history"][number];
type Filter = "all" | "missed" | "independent" | "unassessed";

function unresolved(event: Evidence | null) {
  return event?.outcome === "missed" || event?.outcome === "incorrect";
}

function outcome(event: Evidence) {
  switch (event.outcome) {
    case "met": return "Criterion met";
    case "missed": return "Criterion missed";
    case "incorrect": return event.hint_used ? "Missed with a hint" : "Missed";
    case "assisted": return "Hinted pass";
    case "correction": return event.hint_used ? "Hinted correction" : "Correction";
    case "repeat": return event.hint_used ? "Repeat pass with a hint" : "Repeat pass";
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
  return event.outcome === "met" ? "Met · 1/1" : "Missed · 0/1";
}

function RecordedAt({ event }: { event: Evidence }) {
  if (event.checked_at == null) return <span className={styles.muted}>Date not recorded</span>;
  const date = new Date(event.checked_at * 1000);
  return <time dateTime={date.toISOString()}>{dateFormat.format(date)}</time>;
}

function CriterionRow({ criterion }: { criterion: Criterion }) {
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
      </> : <span className={styles.muted}>Unassessed</span>}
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

export function CriterionEvidence({ path, onSessionError }: {
  path: string; onSessionError: (error: unknown) => Promise<boolean>;
}) {
  const saved = useSavedRecord<CriterionEvidenceView>(path, onSessionError);
  const [domainId, setDomainId] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  if (!saved.data) return saved.error ? <div role="alert" className="notice error">{saved.error}{" "}
    <button className="text-button" onClick={saved.retry}>Reload evidence</button></div> : <p role="status">Loading criterion evidence…</p>;
  const domains = saved.data.domains;
  const visible = domains.filter(domain => !domainId || domain.id === domainId).map(domain =>
    ({ ...domain, criteria: domain.criteria.filter(criterion => matches(criterion, filter)) })).filter(domain => domain.criteria.length);
  const count = visible.reduce((total, domain) => total + domain.criteria.length, 0);
  const total = domains.reduce((sum, domain) => sum + domain.criteria.length, 0);
  return <div className={styles.evidence}>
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
        <CriterionRow key={criterion.item_id} criterion={criterion} />)}
    </section>)}
    {!count && <div className={styles.empty}><p>No criteria match these filters.</p>
      <button className="button secondary" onClick={() => { setDomainId(""); setFilter("all"); }}>Clear filters</button></div>}
  </div>;
}
