"use client";

import { useEffect, useId, useRef, useState } from "react";
import { DoctorReportError, MAX_REPORT_BYTES, doctorStatuses, doctorStatusLabels, parseDoctorReport,
  type DoctorCheck, type DoctorReport } from "../lib/doctor-report";
import styles from "./doctor-report-viewer.module.css";

export function DoctorReportViewer() {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  return <div className={styles.wrapper}>
    <button type="button" ref={trigger} className={styles.trigger} aria-expanded={open} aria-controls={id}
      onClick={() => setOpen(value => !value)}>Review a local doctor report <span aria-hidden="true">{open ? "−" : "+"}</span></button>
    <div id={id} hidden={!open} onKeyDown={event => {
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setOpen(false); trigger.current?.focus(); }
    }}>
      {open && <ReportReader onClose={() => { setOpen(false); trigger.current?.focus(); }} />}
    </div>
  </div>;
}

function ReportReader({ onClose }: { onClose: () => void }) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const generation = useRef(0);
  const [report, setReport] = useState<DoctorReport | null>(null);
  const [error, setError] = useState<DoctorReportError | null>(null);
  const [message, setMessage] = useState("No report selected.");
  useEffect(() => () => { generation.current++; }, []);

  function clear() {
    generation.current++;
    setReport(null); setError(null); setMessage("Report cleared.");
    if (input.current) { input.current.value = ""; input.current.focus(); }
  }
  async function read(file?: File) {
    if (!file) return;
    const current = ++generation.current;
    setReport(null); setError(null); setMessage("Reading the selected file in this browser…");
    try {
      if (file.size > MAX_REPORT_BYTES) throw new DoctorReportError("The report exceeds 256 KiB. Choose a smaller doctor JSON report.");
      const source = await file.text();
      if (generation.current !== current) return;
      const parsed = parseDoctorReport(source);
      setReport(parsed); setMessage(`${parsed.checks.length} imported observations loaded. These are not verified by this browser.`);
    } catch (cause) {
      if (generation.current !== current) return;
      setError(cause instanceof DoctorReportError ? cause : new DoctorReportError("The file could not be read. Choose a readable doctor JSON report."));
      setMessage("No report loaded.");
      if (input.current) input.current.value = "";
    }
  }

  return <section className={styles.panel} aria-labelledby={id + "-title"}>
    <div className={styles.header}><h4 id={id + "-title"}>Imported terminal observations</h4>
      <button type="button" onClick={onClose}>Close report viewer</button></div>
    <p>The browser cannot authenticate this report, identify the machine that produced it, or confirm its observations are still current.
      It is not tied to this course release and does not verify lab readiness or grant execution approval.</p>
    <p>Run this command separately in your project terminal and save its JSON output to a file:</p>
    <pre className={styles.command}><code>npm run --silent doctor -- --json</code></pre>
    <p id={id + "-help"}>Choose that JSON file (up to 256 KiB). It stays in this browser tab and is not uploaded or saved.
      Closing the guide or viewer, changing its release, leaving the catalog, or refreshing clears it.</p>
    <label className={styles.label} htmlFor={id + "-file"}>Doctor JSON file</label>
    <input ref={input} id={id + "-file"} type="file" accept=".json,application/json" aria-invalid={!!error}
      aria-describedby={`${id}-help${error ? ` ${id}-error` : ""}`} onChange={event => {
        const file = event.currentTarget.files?.[0];
        void read(file);
      }} />
    <button type="button" className={styles.clear} onClick={clear}>Clear report</button>
    <p role="status" aria-label="Report import status" aria-live="polite" aria-atomic="true">{message}</p>
    {error && <p id={id + "-error"} className={styles.warning} role="alert">
      <strong>{error.kind === "unsupported" ? "Unsupported format. " : "Invalid file. "}</strong>{error.message}</p>}
    {report && <>
      <p><strong>Reported observation time:</strong> <time dateTime={report.checkedAt}>{report.checkedAt}</time></p>
      {report.future && <p className={styles.warning}>The reported time is in the future relative to this browser’s clock. Freshness cannot be established.</p>}
      <p>This is a snapshot. Rerun doctor for new observations; even a recent report or exit code 0 does not prove the app or a practical environment works.</p>
      <dl className={styles.counts} aria-label="Totals recomputed from imported checks">{doctorStatuses.map(status => <div key={status}>
        <dt>{doctorStatusLabels[status]}</dt><dd>{report.counts[status]}</dd>
      </div>)}</dl>
      <p>Reported exit code: {report.exitCode}. Totals and exit-code consistency were checked against the imported rows, not against your environment.</p>
      {(["local", "optional_lab"] as const).map(category => <section key={category} aria-labelledby={id + "-" + category}>
        <h5 id={id + "-" + category}>{category === "local" ? "Local prerequisites" : "Optional lab-tool observations"}</h5>
        {category === "optional_lab" && <p>Installed tools do not establish cloud access, permissions, GPU requirements or a verified practical environment.</p>}
        {report.checks.filter(check => check.category === category).map(check => <Finding key={check.id} check={check} />)}
        {!report.checks.some(check => check.category === category) && <p>No observations in this category were included.</p>}
      </section>)}
    </>}
  </section>;
}

function Finding({ check }: { check: DoctorCheck }) {
  return <details className={styles.finding}>
    <summary><span className={styles.badge} data-status={check.status}>Reported {doctorStatusLabels[check.status].toLowerCase()}</span>{" "}{check.summary}</summary>
    <p className={styles.identity}><code>{check.id}</code> · {check.required ? "Required local check" : "Optional check"}</p>
    {check.guidance && <p><strong>Report guidance:</strong> {check.guidance}</p>}
    {check.details.length > 0 && <dl className={styles.details}>{check.details.map(detail => <div key={detail.label}>
      <dt>{detail.label}</dt><dd>{detail.value}</dd>
    </div>)}</dl>}
    {check.omittedDetails && <p>Some oversized or structured details are not displayed.</p>}
    {check.documentation.length > 0 && <ul>{check.documentation.map(link => <li key={link.href}>
      <a href={link.href} target="_blank" rel="noopener noreferrer">{link.label}<span className="sr-only"> (opens in a new tab)</span></a>
    </li>)}</ul>}
    {check.omittedLinks && <p>Unrecognized documentation links were omitted.</p>}
  </details>;
}
