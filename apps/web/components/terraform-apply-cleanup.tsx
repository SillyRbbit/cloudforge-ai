"use client";

import { useId, useRef, useState } from "react";
import capture from "../lib/terraform-apply-cleanup.json";
import layout from "./terraform-module-practice.module.css";
import practice from "./terraform-plan-practice.module.css";

const stages = [
  {
    title: "Update the label",
    commands: capture.commands.update,
    question: "Which label did the saved update plan set?",
    choices: ["blue", "green", "The label became unknown"],
  },
  {
    title: "Review the replacement",
    commands: capture.commands.replacement,
    question: "Was the instance replaced during this step? Which command tells you?",
    choices: [
      "Yes. Saving replace.tfplan carried out its actions.",
      "Yes. The apply of update.tfplan also applied the replacement.",
      "No. The last command, terraform show -json replace.tfplan, inspected the proposal.",
    ],
  },
  {
    title: "Remove the managed instance",
    commands: capture.commands.cleanup,
    question: "Which file was applied for cleanup, and what confirmed that no managed addresses were listed?",
    choices: [
      "cleanup.tfplan. The subsequent state list succeeded with empty output.",
      "cleanup.tfplan. Saving the destroy plan confirmed an empty state list.",
      "replace.tfplan. Its proposed delete action confirmed an empty state list.",
    ],
  },
];

function CleanupPredictions() {
  const id = useId();
  const first = useRef<HTMLInputElement>(null);
  const [revealed, setRevealed] = useState(false);
  return <form className={layout.exercise} onSubmit={event => event.preventDefault()}
    onReset={() => { setRevealed(false); first.current?.focus(); }}>
    <p>A local run started with <code>{capture.address}</code> labeled blue. Read the commands in order and predict what happened.
      These excerpts were captured with Terraform CLI {capture.terraformVersion}. Your choices are temporary and unscored.</p>
    {stages.map((stage, index) => <div className={practice.practice} key={stage.title}>
      <figure className={layout.source}><figcaption>{stage.title}</figcaption><pre><code>{stage.commands.join("\n")}</code></pre></figure>
      <fieldset className={practice.choices}>
        <legend>{stage.question}</legend>
        {stage.choices.map((choice, option) => <label key={choice}>
          <input type="radio" name={id + index} value={choice} ref={index === 0 && option === 0 ? first : undefined} />{choice}
        </label>)}
      </fieldset>
    </div>)}
    <div className={practice.controls}>
      <button type="button" className="button secondary" aria-controls={id} aria-expanded={revealed}
        onClick={() => setRevealed(!revealed)}>{revealed ? "Hide evidence" : "Show evidence"}</button>
      <button type="reset" className="text-button">Reset predictions</button>
    </div>
    <section id={id} className={practice.details} aria-label="Captured run evidence" hidden={!revealed}>
      <h3>The update set the label to green</h3>
      <pre><code>{[capture.commands.update[2], ...capture.updateOutput].join("\n")}</code></pre>
      <h3>The replacement remained a proposal</h3>
      <pre><code>{capture.commands.replacement[1]}{"\n"}"actions": {JSON.stringify(capture.replacementActions)}</code></pre>
      <p>The listed actions would destroy the existing instance and create another. This run inspected the file and moved on to cleanup without applying it.</p>
      <h3>Applying cleanup.tfplan removed the instance</h3>
      <pre><code>{[capture.commands.cleanup[2], capture.cleanupOutput, capture.commands.cleanup[3]].join("\n")}</code></pre>
      <p>The final state listing exited with code {capture.finalStateList.exitCode} and returned empty output
        {" "}(<code>stdout = {JSON.stringify(capture.finalStateList.stdout)}</code>). Terraform listed no managed resource addresses.
        Saved plans, backups and command logs can still exist on disk.</p>
    </section>
  </form>;
}

export function TerraformApplyCleanup() {
  const id = useId();
  const [open, setOpen] = useState(false);
  return <div className={practice.practice}>
    <button className="button secondary" type="button" id={id} aria-expanded={open} aria-controls={id + "-panel"}
      onClick={() => setOpen(!open)}>Which plan actually ran?</button>
    <section id={id + "-panel"} aria-labelledby={id} hidden={!open}>
      {open && <CleanupPredictions />}
    </section>
  </div>;
}
