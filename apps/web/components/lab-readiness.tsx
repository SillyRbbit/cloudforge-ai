"use client";

import { useId, useRef, useState } from "react";
import type { LabRequirements, SetupGuide } from "../lib/certification-library";
import styles from "./lab-readiness.module.css";
import { DoctorReportViewer } from "./doctor-report-viewer";
import { TerraformModulePractice } from "./terraform-module-practice";
import { TerraformSensitiveDisplay } from "./terraform-sensitive-display";
import { TerraformPlanPractice } from "./terraform-plan-practice";

export function LabReadiness({ title, edition, labs, guide }: {
  title: string; edition: string; labs: LabRequirements; guide: SetupGuide;
}) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [reported, setReported] = useState<Set<number>>(() => new Set());

  function close() {
    setOpen(false);
    setReported(new Set());
    trigger.current?.focus();
  }

  return <div className={styles.wrapper}>
    <button type="button" ref={trigger} className={styles.trigger} aria-expanded={open} aria-controls={id}
      aria-label={`View setup guide for ${title}`} onClick={() => open ? close() : setOpen(true)}>
      View setup guide <span aria-hidden="true">{open ? "−" : "+"}</span>
    </button>
    <section id={id} hidden={!open} className={styles.panel} aria-labelledby={id + "-title"}
      onKeyDown={event => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); } }}>
      <header className={styles.header}><div>
        <p className={styles.edition}>{edition}</p>
        <h3 id={id + "-title"}>Setup guide for {title}</h3>
      </div><button type="button" className={styles.close} onClick={close}>Close setup guide</button></header>
      <p className={styles.unchecked}>Environment not checked by this guide</p>
      <p className={styles.intro}>Use this guide to prepare. It does not inspect installed tools, cluster access or cloud permissions, or load saved lab results.</p>

      <dl className={styles.requirements}>
        <dt>What works locally</dt><dd>{labs.coursework}</dd>
        <dt>Practical environment</dt><dd>{labs.practical}</dd>
        <dt>GPU requirements</dt><dd>{labs.gpu}</dd>
      </dl>

      <fieldset className={styles.checklist} aria-describedby={id + "-note"}>
        <legend>My preparation notes</legend>
        <p id={id + "-note"}>Optional, self-reported notes only. Checking a box does not verify readiness or grant permission. Closing this guide, filtering it out or leaving the catalog clears these notes.</p>
        {guide.preparation.map((item, index) => <div className={styles.item} key={item.label}>
          <input id={`${id}-item-${index}`} type="checkbox" checked={reported.has(index)} aria-describedby={`${id}-detail-${index}`}
            onChange={event => {
              const checked = event.target.checked;
              setReported(current => {
                const next = new Set(current);
                if (checked) next.add(index); else next.delete(index);
                return next;
              });
            }} />
          <div><label htmlFor={`${id}-item-${index}`}>{item.label}</label>
            <p id={`${id}-detail-${index}`}>{item.detail}</p></div>
        </div>)}
        <p className={styles.reported} role="status" aria-live="polite" aria-atomic="true">
          {reported.size} of {guide.preparation.length} items reported by you · not verified
        </p>
      </fieldset>

      <h4>Preparation steps</h4>
      <ol className={styles.steps}>{guide.steps.map(step => <li key={step}>{step}</li>)}</ol>
      {open && guide.terraformPractice && <>
        <TerraformPlanPractice />
        <TerraformModulePractice />
        <TerraformSensitiveDisplay />
      </>}
      <h4>Where verified results belong</h4><p>{guide.evidence}</p>
      {open && <DoctorReportViewer />}
      <h4>Runbooks and preflight instructions</h4>
      <p className={styles.linkNote}>Reviewed runbooks open on GitHub in a new tab. Repository access may be required.</p>
      <ul className={styles.links}>{guide.runbooks.map(link => <li key={link.href}>
        <a href={link.href} target="_blank" rel="noopener noreferrer">{link.label}<span className="sr-only"> (opens in a new tab)</span></a>
      </li>)}</ul>
    </section>
  </div>;
}
