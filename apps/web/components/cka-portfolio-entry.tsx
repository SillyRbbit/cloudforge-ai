import { useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";
import type { components } from "../../../packages/contracts/schema";
import styles from "./cka-portfolio-entry.module.css";

type Entry = components["schemas"]["ObjectiveExportDocument"];
type Finding = Entry["miss"];
const absent = "Not recorded";
const tasks = {
  volume: "Verify that a replacement Pod can read the original data marker from the same bound volume.",
  service: "Verify that the intended client can reach the Service and that both ready targets are the intended API Pods.",
  policy: "Verify that the worker cannot reach either healthy API listener on TCP port 8080.",
};

export function readPortfolioEntry(text: string): Entry {
  // This is the authenticated export endpoint's serialized document, already validated on the server.
  const entry: Entry = JSON.parse(text);
  if (entry.schema_version !== 1 || entry.course.certification_id !== "cka" || entry.evidence_type !== "timed_live") {
    throw new Error("This evidence format is unavailable for portfolio preview.");
  }
  return entry;
}

function fields(rows: [string, string | number | boolean | null][]) {
  return <dl className={styles.facts}>{rows.map(([label, value]) =>
    <div key={label}><dt>{label}</dt><dd>{typeof value === "boolean" ? (value ? "Yes" : "No") : value ?? absent}</dd></div>
  )}</dl>;
}

function observations(o: Finding["observation"]) {
  if ("marker_recovered" in o) return fields([
    ["Original marker recovered", o.marker_recovered], ["Replacement mount type", o.replacement_mount],
    ["Marker present on replacement", o.marker_present],
  ]);
  if ("ready_endpoints" in o) return fields([
    ["Ready Service endpoints", o.ready_endpoints], ["Only intended API targets", o.api_targets_only],
    ["Client access succeeded", o.client_access],
  ]);
  return fields([
    ["Healthy API listeners verified", o.api_listeners_verified], ["Worker connections denied", o.worker_denied_count],
    ["Worker denied on both listeners", o.worker_denied],
  ]);
}

function FindingCard({ title, record }: { title: string; record: Finding }) {
  const p = record.provenance;
  const assistance = p.assistance === null ? null : p.assistance === "hint_requested" ? "Hint requested" : "No hint requested";
  const date = p.checked_at && new Date(p.checked_at).toLocaleString("en-US", {
    dateStyle: "medium", timeStyle: "long", timeZone: "UTC",
  });
  return <section className={styles.card} aria-label={title}>
    <h3>{title}</h3>
    <strong className={styles.outcome}>{record.finding === "met" ? "Requirement met" : "Requirement missed"}</strong>
    {fields([["Checked", date], ["Attempt", p.attempt_number]])}
    <h4>Verifier observations</h4>
    {observations(record.observation)}
    <h4>Record details</h4>
    {fields([
      ["Assistance", assistance], ["Prior exposure", p.prior_exposure], ["Scenario", p.variant],
      ["Overall attempt outcome", p.attempt_outcome?.replaceAll("_", " ") ?? null],
      ["Fixture revision", p.fixture_revision], ["Verifier", p.adapter_id], ["Verifier revision", p.adapter_revision],
      ["Package revision at submission", p.package_revision], ["Evidence record", p.event_id],
    ])}
  </section>;
}

export function CkaPortfolioEntry({ entry, onDismiss }: { entry: Entry; onDismiss: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current!;
    element.showModal();
    heading.current?.focus();
    return () => element.close();
  }, []);

  return createPortal(<dialog ref={dialog} className={styles.sheet} aria-label="CKA portfolio entry"
    onCancel={event => { event.preventDefault(); onDismiss(); }}>
    <header className={styles.header}>
      <p className={styles.course}>CloudForge · Certified Kubernetes Administrator</p>
      <h2 ref={heading} tabIndex={-1}>{entry.objective.title}</h2>
      <p className={styles.task}>{tasks[entry.requirement]}</p>
      <p className={styles.meta}>Timed practical · {entry.objective.id} · Exam {entry.course.exam_version}
        {" · Enrollment package revision "}{entry.course.enrollment_package_revision} at preview</p>
    </header>
    <div className={styles.pair}>
      <FindingCard title="Original timed finding" record={entry.miss} />
      <FindingCard title="Recorded resolution" record={entry.resolution} />
    </div>
    <div className={styles.actions}>
      <button className="button primary" onClick={() => window.print()}>Print / Save PDF</button>
      <button className="button secondary" onClick={onDismiss}>Close preview</button>
    </div>
  </dialog>, document.body);
}
