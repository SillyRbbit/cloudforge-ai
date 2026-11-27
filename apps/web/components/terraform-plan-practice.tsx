"use client";

import { useId, useRef, useState } from "react";
import capture from "../lib/terraform-lifecycle-plans.json";
import styles from "./terraform-plan-practice.module.css";

function Comparison() {
  const id = useId();
  const firstChoice = useRef<HTMLInputElement>(null);
  const [revealed, setRevealed] = useState(false);
  return <form onSubmit={event => event.preventDefault()} onReset={() => {
    setRevealed(false);
    firstChoice.current?.focus();
  }}>
    <p>Predict what happens to the existing instance in each supplied plan. The values show the current state → proposed state. Your predictions are unscored.</p>
    <div className={styles.cards}>
      {capture.plans.map((plan, index) => {
        const name = index === 0 ? "Plan A" : "Plan B";
        const cardId = id + index;
        const replacement = plan.actions.includes("delete");
        return <article key={plan.source} aria-labelledby={cardId} className={styles.card}>
          <h5 id={cardId}>{name}</h5>
          <dl className={styles.excerpt}>
            <dt><code>input</code></dt>
            <dd><code>"{plan.before.input}" → "{plan.after.input}"</code></dd>
            <dt><code>triggers_replace</code></dt>
            <dd><code>{plan.before.triggers_replace} → {plan.after.triggers_replace}</code></dd>
          </dl>
          <fieldset className={styles.choices}>
            <legend>Your prediction</legend>
            {["Keep the existing instance", "Replace the existing instance"].map((choice, option) =>
              <label key={choice}><input type="radio" name={cardId} value={choice}
                ref={index === 0 && option === 0 ? firstChoice : undefined} />{choice}</label>)}
          </fieldset>
          <div hidden={!revealed} id={cardId + "-details"} className={styles.details}>
            <dl>
              <dt>Resource address</dt><dd><code>{plan.address}</code></dd>
              <dt>Ordered actions</dt><dd><strong>{plan.actions.join(" → ")}</strong></dd>
              <dt>Changed input</dt><dd><code>{replacement ? "var.generation" : "var.label"}</code></dd>
            </dl>
            <p>{replacement
              ? "Generation feeds triggers_replace. Terraform proposes destroying the existing instance first, then creating its successor at the same address. The final count is still one, but the original instance is gone if the plan is applied."
              : "The label feeds input. Terraform proposes updating that value on the existing instance. Its generation and identity stay the same."}</p>
          </div>
        </article>;
      })}
    </div>
    <div className={styles.controls}>
      <button type="button" className="button secondary" aria-expanded={revealed} aria-controls={[id + "0-details", id + "1-details"].join(" ")}
        onClick={() => setRevealed(!revealed)}>{revealed ? "Hide plan details" : "Show plan details"}</button>
      <button type="reset" className="text-button">Reset comparison</button>
    </div>
    {revealed && <p>These excerpts come from the local lifecycle lab on Terraform CLI {capture.terraformVersion}.
      Plan A ({capture.plans[0].source}) was applied during capture. Plan B ({capture.plans[1].source}) was inspected only.
      A separate destroy plan was applied during cleanup, and the final state list was empty.</p>}
  </form>;
}

export function TerraformPlanPractice() {
  const id = useId();
  const [open, setOpen] = useState(false);
  return <div className={styles.practice}>
    <button type="button" id={id} className="button secondary" aria-expanded={open} aria-controls={id + "-panel"}
      onClick={() => setOpen(!open)}>Compare Terraform plans</button>
    <section id={id + "-panel"} aria-labelledby={id} hidden={!open}>
      {open && <Comparison />}
    </section>
  </div>;
}
