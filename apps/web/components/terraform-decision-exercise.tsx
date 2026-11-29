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

export function TerraformDecisionExercise({ title, children, predictions, sequential = false }: {
  title: string;
  children: ReactNode;
  predictions: Decision[];
  sequential?: boolean;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [visibleCount, setVisibleCount] = useState(1);
  const visibleDecisions = sequential ? predictions.slice(0, visibleCount) : predictions;
  const firstChoice = useRef<HTMLInputElement>(null);
  return <div className={practice.practice}>
    <button id={id} type="button" className="button secondary" aria-expanded={open} aria-controls={id + "-panel"}
      onClick={() => { setVisibleCount(1); setOpen(!open); }}>{title}</button>
    <section id={id + "-panel"} aria-labelledby={id} hidden={!open}>
      {open && <form className={layout.exercise} onSubmit={event => event.preventDefault()} onReset={event => {
        for (const details of event.currentTarget.querySelectorAll("details")) details.open = false;
        setVisibleCount(1);
        firstChoice.current?.focus();
      }}>
        <p>{children}</p>
        <div className={sequential ? comparison.sequence : comparison.paths}>
          {visibleDecisions.map((item, index) => <article key={item.title} className={practice.card} aria-labelledby={id + "-case-" + index}>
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
            <details className={comparison.reasoning} onToggle={event => {
              if (sequential && event.currentTarget.open) setVisibleCount(count => Math.max(count, index + 2));
            }}><summary>Show reasoning</summary>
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
