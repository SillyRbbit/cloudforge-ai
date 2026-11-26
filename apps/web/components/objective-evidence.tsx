"use client";

import { useEffect, useRef, useState } from "react";
import { EvidenceExport } from "./objective-export";
import { request } from "../lib/api";
import type { ObjectiveEvidence } from "../lib/types";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";

const enabledObjectives = ["troubleshooting-05", "networking-02", "storage-03"];

export function hasObjectiveEvidence(id: string | null): id is string {
  return id !== null && enabledObjectives.includes(id);
}

export function evidenceRoute(hash: string) {
  return /^#objectives\/([a-z0-9-]+)\/evidence$/.exec(hash)?.[1] ?? null;
}

export function evidenceHash(id: string) {
  return `#objectives/${encodeURIComponent(id)}/evidence`;
}

function withReturn(href: string | null, objective: string) {
  if (!href || !href.startsWith("#") && !href.startsWith("?")) return null;
  const url = new URL(href, window.location.origin + window.location.pathname);
  if (!url.hash) return null;
  url.searchParams.set("fromObjective", objective);
  return url.search + url.hash;
}

const evidenceLabels = {
  study: "Self-reported study", knowledge: "Knowledge assessment", manifest: "Static manifest check",
  snapshot: "Supplied snapshot", render: "Local render", guided_live: "Guided live observation",
  timed_live: "Timed live practical finding", cleanup: "Cleanup observation",
};

function EvidenceLink({ href, label, objective }: { href: string | null; label: string; objective: string }) {
  const target = withReturn(href, objective);
  return target ? <a className="text-button" href={target}>{label}</a>
    : <span className="muted">{label} · Link unavailable</span>;
}

export function ObjectiveEvidencePanel({ id, csrf, onSessionError }: {
  id: string; csrf: string; onSessionError: (error: unknown) => Promise<boolean>;
}) {
  const path = `/objectives/${encodeURIComponent(id)}/evidence`;
  const saved = useSavedRecord<ObjectiveEvidence>(path, onSessionError);
  const recheck = useSavedMutation(onSessionError);
  const [updated, setUpdated] = useState<ObjectiveEvidence | null>(null);
  const data = updated ?? saved.data;
  const [notice, setNotice] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const itemRefs = useRef(new Map<string, HTMLElement>());

  useEffect(() => { heading.current?.focus({ preventScroll: true }); }, [id, !!data]);

  async function openNext() {
    if (!data?.next_action) return;
    await recheck.run(async signal => {
      const latest = await request<ObjectiveEvidence>(path, { signal });
      if (signal.aborted) return;
      if (JSON.stringify(latest) !== JSON.stringify(data)) {
        setUpdated(latest);
        setNotice("Your evidence changed. Review the updated next activity.");
        return;
      }
      const target = withReturn(latest.next_action?.href ?? null, id);
      if (target) window.location.assign(target);
    });
  }

  return <section className="objective-detail" aria-label="Objective evidence">
    <a className="text-button" href={`#objectives/${encodeURIComponent(id)}`}>Back to objective map</a>
    <header className="page-heading"><div><p className="eyebrow">CKA / {id}</p>
      <h1 ref={heading} tabIndex={-1}>{data?.title ?? "Objective evidence"}</h1></div></header>
    {!data && (saved.error ? <div className="notice error" role="alert">
      {saved.missing ? "Evidence is unavailable for this objective." : saved.error}
      {!saved.missing && <button className="text-button" onClick={saved.retry}>Try again</button>}
    </div> : <p role="status">Opening saved evidence…</p>)}
    {data && <>
      <section className="objective-source" aria-labelledby="evidence-coverage"><div><h2 id="evidence-coverage">Content coverage</h2>
        <p>{data.coverage.completed_lessons} of {data.coverage.lesson_count} directly mapped lessons studied · {data.coverage.question_count} practice questions · {data.coverage.exercise_count} exercises</p>
        <ul>{data.coverage.lessons.map(link => <li key={link.href}><EvidenceLink {...link} objective={id} /></li>)}</ul>
      </div></section>
      <section className="objective-source" aria-labelledby="evidence-action"><div><h2 id="evidence-action">Next activity</h2>
        {notice && <p className="notice" role="status">{notice}</p>}
        {recheck.error && <p className="notice error" role="alert">{recheck.error}</p>}
        {data.next_action ? <><p>{data.next_action.reason}</p>
          {withReturn(data.next_action.href, id) ? <button className="button primary" disabled={recheck.pending} onClick={() => void openNext()}>{data.next_action.label}</button>
            : <p>Activity link unavailable.</p>}</> : <p>No next activity is available for this objective.</p>}
      </div></section>
      <section aria-labelledby="evidence-findings"><h2 id="evidence-findings">Unresolved findings</h2>
        {data.items.some(item => item.finding === "miss" && !item.resolved_by) ? <ul>
          {data.items.filter(item => item.finding === "miss" && !item.resolved_by).map(item => <li key={item.id}>
            <button className="text-button" onClick={() => itemRefs.current.get(item.id)?.focus()}>{item.title} · {item.outcome}</button>
          </li>)}</ul> : <p>No unresolved findings recorded.</p>}
      </section>
      <section aria-labelledby="evidence-results"><h2 id="evidence-results">Saved evidence</h2>
        {data.items.length === 0 && <p>No saved evidence for this objective yet.</p>}
        {data.items.map(item => <article className="objective-record" key={item.id} tabIndex={-1}
          ref={node => { if (node) itemRefs.current.set(item.id, node); else itemRefs.current.delete(item.id); }}>
          <div className="objective-record-meta"><strong>{evidenceLabels[item.kind]}</strong>
            {item.at && <time dateTime={item.at}>{new Date(item.at).toLocaleString()}</time>}</div>
          <h3>{item.title}</h3><p><strong>{item.outcome}</strong></p><p>{item.detail}</p>
          {(item.assistance || item.exposure) && <p>{[item.assistance, item.exposure].filter(Boolean).join(" · ")}</p>}
          {item.versions.length > 0 && <p className="muted">{item.versions.join(" · ")}</p>}
          <div className="objective-record-links"><EvidenceLink label="Open saved evidence" href={item.href} objective={id} />
            {item.related.map(link => <EvidenceLink key={link.label + link.href} {...link} objective={id} />)}
            {item.resolved_by && <span>Resolved by <EvidenceLink {...item.resolved_by} objective={id} /></span>}
          </div>
        </article>)}
      </section>
      <EvidenceExport items={data.items} path={path} csrf={csrf} onSessionError={onSessionError} />
      <section aria-labelledby="evidence-remaining"><h2 id="evidence-remaining">Remaining scope</h2>
        <ul>{data.remaining.map(text => <li key={text}>{text}</li>)}</ul>
      </section>
    </>}
  </section>;
}
