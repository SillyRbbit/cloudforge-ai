import { useEffect, useRef, useState, type FormEvent } from "react";
import { request } from "../lib/api";
import type { ExerciseResult, SavedResultExplanation } from "../lib/types";
import { safeSourceUrl } from "./learning";

export function ResultExplanation({ result, csrf, onDraft, onExplained, onSessionError }: {
  result: ExerciseResult; csrf: string; onDraft: () => void; onExplained: () => void; onSessionError: (error: unknown) => Promise<boolean>;
}) {
  const missed = result.feedback.filter((item) => !item.passed);
  const [requirement, setRequirement] = useState(missed[0]?.id ?? "");
  const [answer, setAnswer] = useState<SavedResultExplanation | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function explain(event: FormEvent) {
    event.preventDefault();
    if (active.current || !requirement) return;
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setError("");
    try {
      const data = await request<SavedResultExplanation>(
        `/exercise-results/${encodeURIComponent(result.id)}/explanation/${encodeURIComponent(requirement)}`,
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
      if (!controller.signal.aborted) setPending(false);
      active.current = null;
    }
  }

  const citation = answer?.citation;
  const url = citation ? safeSourceUrl(citation.url) : null;
  return <section className="result-explanation" aria-labelledby="explanation-heading">
    <h2 id="explanation-heading">Understand this check</h2>
    <form onSubmit={(event) => void explain(event)}>
      <div className="case-diagnosis">
        <label htmlFor="explain-requirement">Requirement to explain</label>
        <select id="explain-requirement" value={requirement} disabled={pending} onChange={(event) => {
          setRequirement(event.target.value); setAnswer(null); setError("");
        }}>{missed.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select>
      </div>
      <p id="explanation-help">A sourced explanation counts as assistance on a later repair.</p>
      <button className="button secondary" type="submit" disabled={pending || !!answer} aria-describedby="explanation-help">
        {pending ? "Opening explanation…" : "Explain this result"}
      </button>
    </form>
    {error && <p className="notice error" role="alert">{error}</p>}
    <div aria-live="polite" aria-busy={pending}>
      {answer && <div className="explanation-answer" data-testid="result-explanation">
        <h3>{answer.status === "explained" ? "Why this requirement failed" : "Insufficient evidence"}</h3>
        <p><strong>Saved finding</strong> · {missed.find((item) => item.id === answer.requirement_id)?.message}</p>
        <p data-testid="explanation-text">{answer.explanation}</p>
        {citation && <figure data-testid="explanation-citation">
          <blockquote>{citation.passage}</blockquote>
          <figcaption>{url ? <a href={url} target="_blank" rel="noopener noreferrer">{citation.title}<span className="sr-only"> (opens in a new tab)</span></a> : citation.title}
            {" · Passage revision "}{citation.revision}</figcaption>
        </figure>}
        {citation && <p>Kubernetes contributors · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0<span className="sr-only"> (opens in a new tab)</span></a></p>}
        <p>{answer.action}</p>
        <button type="button" className="button secondary" data-testid="reopen-submitted-draft" onClick={onDraft}>Reopen submitted draft</button>
      </div>}
    </div>
  </section>;
}
