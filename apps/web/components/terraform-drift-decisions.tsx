"use client";

import { useId, useRef, useState } from "react";
import practice from "./terraform-plan-practice.module.css";
import styles from "./terraform-drift-decisions.module.css";

const paths = [
  {
    title: "Review a normal plan immediately",
    configured: "blue", saved: "blue",
    proposal: "Restore blue",
    reason: "Planning reads green from the service and compares it with blue in configuration. Reviewing the proposed update leaves the service green and the last saved state blue.",
  },
  {
    title: "Apply a refresh-only plan first",
    configured: "blue", saved: "green",
    proposal: "Restore blue",
    reason: "The refresh-only apply records green in state. The service stays green. The next normal plan still proposes changing it to the configured blue.",
  },
  {
    title: "Edit the configuration to green first",
    configured: "green", saved: "blue",
    proposal: "Leave the label unchanged",
    reason: "The edit preserves the owner’s decision in configuration. The normal plan observes green on the service, which now matches the configured color. The last saved state still says blue because this path has had no apply.",
  },
];

function LabelColors({ configured, saved }: { configured: string; saved: string }) {
  return <dl className={styles.colors}>
    <div><dt>Configuration</dt><dd>{configured}</dd></div>
    <div><dt>Last saved state</dt><dd>{saved}</dd></div>
    <div><dt>Fresh service observation</dt><dd>green</dd></div>
  </dl>;
}

export function TerraformDriftDecisions() {
  const id = useId();
  const firstChoice = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  return <div className={practice.practice}>
    <button type="button" id={id} className="button secondary" aria-expanded={open} aria-controls={id + "-panel"}
      onClick={() => setOpen(!open)}>What will the next plan propose?</button>
    <section id={id + "-panel"} aria-labelledby={id} hidden={!open}>
      {open && <form onSubmit={event => event.preventDefault()} onReset={event => {
        for (const details of event.currentTarget.querySelectorAll("details")) details.open = false;
        firstChoice.current?.focus();
      }}>
        <h2>Fictional drift packet D1</h2>
        <LabelColors configured="blue" saved="blue" />
        <p>The incident owner authorized green and wants to keep it. The label is the only difference. Assume nothing else changes.</p>
        <p>Each path starts from D1. Predict the next normal plan for each, then compare the fictional outcomes. Your predictions are unscored.</p>
        <div className={styles.paths}>
          {paths.map((path, index) => <article key={path.title} className={practice.card} aria-labelledby={id + "-path-" + index}>
            <h3 id={id + "-path-" + index}>{path.title}</h3>
            <fieldset className={practice.choices}>
              <legend>What will the next normal plan propose?</legend>
              {["Restore blue", "Leave the label unchanged"].map((choice, option) => <label key={choice}>
                <input type="radio" name={id + "-prediction-" + index} value={choice}
                  ref={index === 0 && option === 0 ? firstChoice : undefined} />{choice}
              </label>)}
            </fieldset>
            <details className={styles.reasoning}><summary>Show reasoning</summary>
              <p><strong>Fictional outcome · {path.proposal}</strong></p>
              <p>At the start of the normal plan</p>
              <LabelColors configured={path.configured} saved={path.saved} />
              <p>{path.reason}</p>
            </details>
          </article>)}
        </div>
        <div className={practice.controls}><button type="reset" className="text-button">Reset predictions</button></div>
      </form>}
    </section>
  </div>;
}
