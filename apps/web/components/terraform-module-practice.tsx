"use client";

import { useId, useRef, useState } from "react";
import capture from "../lib/terraform-module-trace.json";
import practice from "./terraform-plan-practice.module.css";
import styles from "./terraform-module-practice.module.css";

const rootHCL = `variable "release" {
  type = object({ name = string, replicas = number })
  default = { name = "cedar", replicas = 2 }
  # Validation requires a whole number from 1 to 3.
}

module "label" {
  source  = "./modules/label"
  name    = var.release.name
  replicas = var.release.replicas
}

output "display_name" { value = module.label.display_name }
output "replicas" { value = module.label.replicas }`;

const childHCL = `locals { display_name = upper(var.name) }

resource "terraform_data" "label" {
  input = {
    name    = local.display_name
    replicas = var.replicas
  }
}

output "display_name" { value = terraform_data.label.output.name }
output "replicas" { value = terraform_data.label.output.replicas }`;

const condition = `condition = (
  var.release.replicas >= 1 &&
  var.release.replicas <= 3 &&
  floor(var.release.replicas) == var.release.replicas
)`;

function ModuleExercise() {
  const detailsId = useId();
  const firstField = useRef<HTMLInputElement>(null);
  const [revealed, setRevealed] = useState(false);
  const { plan, appliedOutputs, rejection } = capture;

  return <form className={styles.exercise} autoComplete="off" onSubmit={event => event.preventDefault()}
    onReset={() => { setRevealed(false); firstField.current?.focus(); }}>
    <p>Follow the values through these HCL excerpts. Make a prediction for each case, then compare it with a supplied CLI run. Your predictions are temporary and unscored.</p>
    <div className={practice.cards}>
      <figure className={styles.source}><figcaption>Root module · main.tf</figcaption><pre><code>{rootHCL}</code></pre></figure>
      <figure className={styles.source}><figcaption>Child module · modules/label/main.tf</figcaption><pre><code>{childHCL}</code></pre></figure>
    </div>
    <fieldset className={styles.case}>
      <legend>Predict with two replicas</legend>
      <p>Use the default release, <code>cedar</code> with <code>replicas = 2</code>. Which address will Terraform create, and what will the root outputs contain after apply?</p>
      <label>Resource address<input ref={firstField} spellCheck={false} /></label>
      <label>Root output · display_name<input spellCheck={false} /></label>
      <label>Root output · replicas<input inputMode="numeric" /></label>
    </fieldset>
    <fieldset className={styles.case}>
      <legend>Predict with zero replicas</legend>
      <p>Keep <code>name = "cedar"</code> and set <code>replicas = 0</code> for one plan.</p>
      <label>Where will Terraform stop, and why?<input /></label>
    </fieldset>
    <div className={practice.controls}>
      <button type="button" className="button secondary" aria-expanded={revealed} aria-controls={detailsId}
        onClick={() => setRevealed(!revealed)}>{revealed ? "Hide module trace" : "Show module trace"}</button>
      <button type="reset" className="text-button">Reset predictions</button>
    </div>
    <section id={detailsId} hidden={!revealed} className={practice.details} aria-label="Module trace">
      <h4>Two replicas · from input to output</h4>
      <ol className={styles.trace}>
        <li><strong>Follow the configuration.</strong> The root passes <code>var.release.name</code> and <code>var.release.replicas</code> to <code>module "label"</code>.
          Inside the child, <code>upper(var.name)</code> turns <code>cedar</code> into <code>CEDAR</code>. The replica value passes through unchanged.</li>
        <li><strong>Read the saved plan.</strong> Terraform proposes one <code>{plan.action}</code> at <code>{plan.address}</code>.
          Its input already contains <code>name = "{plan.input.name}"</code> and <code>replicas = {plan.input.replicas}</code>.
          The resource stores the number in its input. There is one instance because the resource block has no <code>count</code> or <code>for_each</code>.</li>
        <li><strong>Find what is known only after apply.</strong> The plan marks the resource attributes <code>{plan.unknownAttributes.join(", ")}</code> as unknown.
          The child reads from the resource’s <code>output</code>, so the root outputs <code>{plan.unknownRootOutputs.join(", ")}</code> are also unknown in this plan.</li>
        <li><strong>Check the applied outputs.</strong> Applying the saved plan produced <code>display_name = "{appliedOutputs.display_name}"</code> and <code>replicas = {appliedOutputs.replicas}</code> at the root.</li>
      </ol>
      <h4>Zero replicas · rejected plan</h4>
      <p>Zero satisfies the <code>number</code> type. It fails the lower bound in the root variable’s validation rule, so planning stops before a resource can be created.</p>
      <pre><code>{condition}</code></pre>
      <blockquote className={styles.diagnostic}><strong>{rejection.heading}</strong><br />{rejection.message}</blockquote>
      <p>The invalid plan exited with code {rejection.exitCode}. Terraform CLI {capture.terraformVersion} ran both cases in the local modules-and-values fixture.
        After the valid apply, a separate destroy plan was applied and the final state list was empty.</p>
    </section>
  </form>;
}

export function TerraformModulePractice() {
  const id = useId();
  const [open, setOpen] = useState(false);
  return <div className={practice.practice}>
    <button type="button" id={id} className="button secondary" aria-expanded={open} aria-controls={id + "-panel"}
      onClick={() => setOpen(!open)}>Trace a Terraform module</button>
    <section id={id + "-panel"} aria-labelledby={id} hidden={!open}>
      {open && <ModuleExercise />}
    </section>
  </div>;
}
