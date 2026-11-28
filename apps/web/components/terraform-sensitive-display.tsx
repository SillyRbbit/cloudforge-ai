"use client";

import { useId, useRef, useState } from "react";
import capture from "../lib/terraform-sensitive-display.json";
import practice from "./terraform-plan-practice.module.css";
import layout from "./terraform-module-practice.module.css";

const hcl = `variable "demo_token" {
  type      = string
  default   = "demo-only-cedar"
  sensitive = true
}

resource "terraform_data" "example" {
  input = var.demo_token
}

output "demo_token" {
  value     = terraform_data.example.output
  sensitive = true
}`;

const predictions = [
  { question: "What will terraform output -no-color print for demo_token?",
    choices: ["The fictional value", "A redaction marker", "No line for this output"] },
  { question: "What will terraform output -json include for demo_token?",
    choices: ["The sensitivity flag and the value", "The sensitivity flag and a redaction marker", "Only the type"] },
  { question: "Will local state contain the fictional value after apply?",
    choices: ["Yes, it will contain the value", "No, it will contain only the marker"] },
];

function DisplayExercise() {
  const id = useId();
  const firstChoice = useRef<HTMLInputElement>(null);
  const [revealed, setRevealed] = useState(false);
  return <form className={layout.exercise} onSubmit={event => event.preventDefault()}
    onReset={() => { setRevealed(false); firstChoice.current?.focus(); }}>
    <p>This configuration passes a fictional token to a built-in resource. Predict what you could read after a successful local apply. Your choices are temporary and unscored.</p>
    <figure className={layout.source}><figcaption>sensitive-display/main.tf</figcaption><pre><code>{hcl}</code></pre></figure>
    {predictions.map(({ question, choices }, index) =>
      <div className={practice.practice} key={question}>
        <fieldset className={practice.choices}>
          <legend>{question}</legend>
          {choices.map((choice, option) =>
            <label key={choice}><input type="radio" name={id + index} value={choice}
              ref={index === 0 && option === 0 ? firstChoice : undefined} />{choice}</label>)}
        </fieldset>
      </div>)}
    <div className={practice.controls}>
      <button type="button" className="button secondary" aria-expanded={revealed} aria-controls={id}
        onClick={() => setRevealed(!revealed)}>{revealed ? "Hide observations" : "Show observations"}</button>
      <button type="reset" className="text-button">Reset predictions</button>
    </div>
    <section id={id} hidden={!revealed} aria-label="Supplied CLI observations" className={practice.details}>
      <p>These observations come from a local apply with Terraform CLI {capture.terraformVersion}.</p>
      <h4>Terminal summary</h4>
      <pre><code>{capture.terminal}</code></pre>
      <h4>JSON output excerpt</h4>
      <pre><code>{JSON.stringify(capture.jsonOutput, null, 2)}</code></pre>
      <h4>Local state after apply</h4>
      <p>The fixture check found <code>demo-only-cedar</code> in <code>terraform.tfstate</code> before destroy.
        Marking the output sensitive masks the terminal summary. Anyone who can read the JSON output or the local state can read the value.</p>
      <p>After a separate destroy, <code>terraform state list</code> returned no resource addresses.
        Saved plans, backups and command logs can still retain the value.</p>
    </section>
  </form>;
}

export function TerraformSensitiveDisplay() {
  const id = useId();
  const [open, setOpen] = useState(false);
  return <div className={practice.practice}>
    <button type="button" id={id} className="button secondary" aria-expanded={open} aria-controls={id + "-panel"}
      onClick={() => setOpen(!open)}>Where does the sensitive value go?</button>
    <section id={id + "-panel"} aria-labelledby={id} hidden={!open}>
      {open && <DisplayExercise />}
    </section>
  </div>;
}
