"use client";

import { type ReactNode, useId, useRef, useState } from "react";
import practice from "./terraform-plan-practice.module.css";
import layout from "./terraform-module-practice.module.css";
import comparison from "./terraform-drift-decisions.module.css";

type Decision = {
  title: string;
  excerpts: { label: string; code: string }[];
  context?: string;
  question: string;
  choices: string[];
  observation?: string;
  reason: string;
};

export function TerraformDecisionExercise({ title, children, predictions }: {
  title: string;
  children: ReactNode;
  predictions: Decision[];
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const firstChoice = useRef<HTMLInputElement>(null);
  return <div className={practice.practice}>
    <button id={id} type="button" className="button secondary" aria-expanded={open} aria-controls={id + "-panel"}
      onClick={() => setOpen(!open)}>{title}</button>
    <section id={id + "-panel"} aria-labelledby={id} hidden={!open}>
      {open && <form className={layout.exercise} onSubmit={event => event.preventDefault()} onReset={event => {
        for (const details of event.currentTarget.querySelectorAll("details")) details.open = false;
        firstChoice.current?.focus();
      }}>
        <p>{children}</p>
        <div className={comparison.paths}>
          {predictions.map((item, index) => <article key={item.title} className={practice.card} aria-labelledby={id + "-case-" + index}>
            <h3 id={id + "-case-" + index}>{item.title}</h3>
            {item.excerpts.map(excerpt => <figure key={excerpt.label} className={layout.source}>
              <figcaption>{excerpt.label}</figcaption><pre><code>{excerpt.code}</code></pre>
            </figure>)}
            {item.context && <p>{item.context}</p>}
            <fieldset className={practice.choices}>
              <legend>{item.question}</legend>
              {item.choices.map((choice, option) => <label key={choice}><input type="radio" name={id + "-prediction-" + index}
                value={choice} ref={index === 0 && option === 0 ? firstChoice : undefined} />{choice}</label>)}
            </fieldset>
            <details className={comparison.reasoning}><summary>Show reasoning</summary>
              {item.observation && <pre><code>{item.observation}</code></pre>}
              <p>{item.reason}</p>
            </details>
          </article>)}
        </div>
        <div className={practice.controls}><button type="reset" className="text-button">Reset predictions</button></div>
      </form>}
    </section>
  </div>;
}
