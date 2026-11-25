import { useEffect, useRef, useState, type ReactNode } from "react";
import { request } from "../lib/api";
import type { ExerciseResult, SavedResultExplanation, SelectorAnswer } from "../lib/types";
import { safeSourceUrl } from "./learning";

const selectorQuestions = {
  matched: "Which Pods matched?",
  missed: "Why was an intended API Pod missed?",
  worker: "Why was the worker included?",
} as const satisfies Record<SelectorAnswer["question"], string>;

function PodComparisons({ answer }: { answer: SelectorAnswer }) {
  if (!answer.pods.length) return null;
  return <div className="selector-comparisons">
    <p>Submitted Service namespace · <code>{answer.service_namespace}</code></p>
    <ul>{answer.pods.map((pod) => <li key={pod.namespace + "/" + pod.name} data-testid={`selector-pod-${pod.name}`}>
      <div className="selector-pod-heading"><h4>{pod.name}</h4><span className={`badge ${pod.matched ? "teal" : "amber"}`}>
        {pod.matched ? "Matched" : "Did not match"}</span></div>
      <p>{pod.role === "worker" ? "Worker" : "Intended API Pod"} · Namespace <code>{pod.namespace}</code>
        {!pod.namespace_matches && <strong> · Outside the Service namespace</strong>}</p>
      <table><caption className="sr-only">Selector comparison for {pod.name}</caption>
        <thead><tr><th scope="col">Label</th><th scope="col">Selector value</th><th scope="col">Pod value</th></tr></thead>
        <tbody>{pod.labels.map((label) => <tr key={label.key}><th scope="row"><code>{label.key}</code></th>
          <td><code>{label.expected || '""'}</code></td>
          <td>{label.actual === null ? "Key absent" : <code>{label.actual || '""'}</code>}
            <small>{label.matches ? "Matches" : "Mismatch"}</small></td>
        </tr>)}</tbody>
      </table>
    </li>)}</ul>
  </div>;
}

function TeachingAnswer({ answer, title, finding, children, onDraft }: {
  answer: SavedResultExplanation | SelectorAnswer; title: string; finding: string; children?: ReactNode; onDraft: () => void;
}) {
  const selector = "question" in answer;
  const citation = answer.citation;
  const url = citation ? safeSourceUrl(citation.url) : null;
  return <div className="explanation-answer" data-testid={selector ? "selector-answer" : "result-explanation"}>
    <h3>{answer.status === "explained" ? title : "Insufficient evidence"}</h3>
    <p><strong>Saved finding</strong> · {finding}</p>
    <p data-testid={selector ? "selector-answer-text" : "explanation-text"}>{answer.explanation}</p>
    {children}
    {citation && <figure data-testid={selector ? "selector-citation" : "explanation-citation"}>
      <blockquote>{citation.passage}</blockquote>
      <figcaption>{url ? <a href={url} target="_blank" rel="noopener noreferrer">{citation.title}<span className="sr-only"> (opens in a new tab)</span></a> : citation.title}
        {" · Passage revision "}{citation.revision}</figcaption>
    </figure>}
    {citation && <p>Kubernetes contributors · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0<span className="sr-only"> (opens in a new tab)</span></a></p>}
    {"action" in answer && <p>{answer.action}</p>}
    <button type="button" className="button secondary" data-testid="reopen-submitted-draft" onClick={onDraft}>Reopen submitted draft</button>
  </div>;
}

export function ResultExplanation({ result, csrf, onDraft, onExplained, onSessionError }: {
  result: ExerciseResult; csrf: string; onDraft: () => void; onExplained: () => void; onSessionError: (error: unknown) => Promise<boolean>;
}) {
  const missed = result.feedback.filter((item) => !item.passed);
  const selectorMiss = missed.find((item) => item.id === "selector");
  const [requirement, setRequirement] = useState(missed[0]?.id ?? "");
  const [answer, setAnswer] = useState<SavedResultExplanation | SelectorAnswer | null>(null);
  const [pending, setPending] = useState<"requirement" | "selector" | null>(null);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function explain(question?: SelectorAnswer["question"]) {
    if (active.current || !requirement) return;
    const controller = new AbortController();
    active.current = controller;
    setPending(question ? "selector" : "requirement");
    setError("");
    setAnswer(null);
    try {
      const path = question ? `selector-questions/${question}` : `explanation/${encodeURIComponent(requirement)}`;
      const data = await request<SavedResultExplanation | SelectorAnswer>(
        `/exercise-results/${encodeURIComponent(result.id)}/${path}`,
        { method: "POST", csrf, signal: controller.signal },
      );
      if (!controller.signal.aborted) {
        setAnswer(data);
        if (data.status === "explained") onExplained();
      }
    } catch (reason) {
      if (!controller.signal.aborted && !await onSessionError(reason)) {
        setError(reason instanceof Error ? reason.message : "Unable to load this explanation. Try again.");
      }
    } finally {
      if (!controller.signal.aborted) setPending(null);
      active.current = null;
    }
  }

  const explanation = answer && "requirement_id" in answer ? answer : null;
  const selection = answer && "question" in answer ? answer : null;
  return <section className="result-explanation" aria-labelledby="explanation-heading">
    <h2 id="explanation-heading">Understand this check</h2>
    <form onSubmit={(event) => { event.preventDefault(); void explain(); }}>
      <div className="case-diagnosis">
        <label htmlFor="explain-requirement">Requirement to explain</label>
        <select id="explain-requirement" value={requirement} disabled={!!pending} onChange={(event) => {
          setRequirement(event.target.value); setAnswer(null); setError("");
        }}>{missed.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select>
      </div>
      <p id="explanation-help">A sourced answer counts as assistance on a later repair.</p>
      <button className="button secondary" type="submit" disabled={!!pending || !!explanation} aria-describedby="explanation-help">
        {pending === "requirement" ? "Opening explanation…" : "Explain this result"}
      </button>
    </form>
    {error && <p className="notice error" role="alert">{error}</p>}
    <div aria-live="polite" aria-busy={pending === "requirement"}>
      {explanation && <TeachingAnswer answer={explanation} title="Why this requirement failed"
        finding={missed.find((item) => item.id === explanation.requirement_id)?.message ?? ""} onDraft={onDraft} />}
    </div>
    {selectorMiss && <section className="selector-questions" aria-labelledby="selector-questions-heading">
      <h3 id="selector-questions-heading">Ask about my selector</h3>
      <div className="selector-question-list">{(Object.keys(selectorQuestions) as SelectorAnswer["question"][]).map((key) =>
        <button type="button" className="button secondary" key={key} aria-describedby="explanation-help"
          aria-pressed={selection?.question === key} disabled={!!pending}
          onClick={() => void explain(key)}>{selectorQuestions[key]}</button>
      )}</div>
      <div aria-live="polite" aria-busy={pending === "selector"}>
        {pending === "selector" && <p>Comparing the submitted selector with the saved Pod snapshot…</p>}
        {selection && <TeachingAnswer answer={selection} title={selectorQuestions[selection.question]} finding={selectorMiss.message} onDraft={onDraft}>
          {selection.status === "explained" && <PodComparisons answer={selection} />}
        </TeachingAnswer>}
      </div>
    </section>}
  </section>;
}
