"use client";

import { useId, useRef, useState } from "react";
import practice from "./terraform-plan-practice.module.css";
import layout from "./terraform-module-practice.module.css";
import comparison from "./terraform-drift-decisions.module.css";

const versions = ["5.20.2", "5.20.3", "5.21.0"];
const predictions = [
  {
    title: "Ordinary initialization",
    excerpts: [{ label: "Supplied lock entry · .terraform.lock.hcl", code: `provider "registry.terraform.io/hashicorp/aws" {
  version = "5.20.2"
}` }],
    question: "Which version does terraform init retain?",
    choices: versions,
    reason: "5.20.2. The supplied lock entry selects this version of hashicorp/aws. It satisfies the requirement, so ordinary initialization keeps it.",
  },
  {
    title: "Initialization with an upgrade",
    excerpts: [{ label: "Provider requirement · required_providers", code: `aws = {
  source  = "hashicorp/aws"
  version = "~> 5.20.0"
}` }],
    context: "Hypothetical available versions: 5.20.2, 5.20.3, and 5.21.0. Assume no other constraints.",
    question: "Which version does terraform init -upgrade select?",
    choices: versions,
    reason: "5.20.3. The provider requirement allows versions from 5.20.0 up to, but excluding, 5.21.0. An upgrade reconsiders the locked version and selects the newest allowed candidate in this list.",
  },
  {
    title: "Provider for the archive bucket",
    excerpts: [
      { label: "Default AWS configuration", code: `provider "aws" {
  region = "us-east-1"
}` },
      { label: "Aliased AWS configuration", code: `provider "aws" {
  alias  = "secondary"
  region = "us-west-2"
}` },
      { label: "Resource selection", code: `resource "aws_s3_bucket" "archive" {
  provider = aws.secondary
  # Other arguments omitted.
}` },
    ],
    question: "Which provider and region does aws_s3_bucket.archive use?",
    choices: ["hashicorp/aws in us-east-1", "hashicorp/aws in us-west-2", "hashicorp/secondary in us-west-2"],
    reason: "hashicorp/aws in us-west-2. Follow provider = aws.secondary in the resource to the AWS block with alias = \"secondary\". That block sets the western region. Both AWS blocks use the same selected hashicorp/aws version: 5.20.2 with ordinary initialization or 5.20.3 in the hypothetical upgrade.",
  },
];

export function TerraformProviderSelection() {
  const id = useId();
  const [open, setOpen] = useState(false);
  const firstChoice = useRef<HTMLInputElement>(null);
  return <div className={practice.practice}>
    <button id={id} type="button" className="button secondary" aria-expanded={open} aria-controls={id + "-panel"}
      onClick={() => setOpen(!open)}>Which provider will Terraform use?</button>
    <section id={id + "-panel"} aria-labelledby={id} hidden={!open}>
      {open && <form className={layout.exercise} onSubmit={event => event.preventDefault()} onReset={event => {
        for (const details of event.currentTarget.querySelectorAll("details")) details.open = false;
        firstChoice.current?.focus();
      }}>
        <p>Unexecuted teaching scenario. Both initialization cases start independently with the supplied lock file and the same
          {" "}<code>~&gt; 5.20.0</code> requirement. Read the excerpts and make three unscored predictions.</p>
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
            <details className={comparison.reasoning}><summary>Show reasoning</summary><p>{item.reason}</p></details>
          </article>)}
        </div>
        <div className={practice.controls}><button type="reset" className="text-button">Reset predictions</button></div>
      </form>}
    </section>
  </div>;
}
