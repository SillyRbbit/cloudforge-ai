import { useEffect, useRef, useState, type ReactNode } from "react";
import { request } from "../lib/api";
import type { ExerciseResult, SavedResultExplanation, SelectorAnswer } from "../lib/types";
import { selectorQuestions, PodComparisons, SourceCitation } from "./selector-evidence";
import { SaveTakeaway } from "./notes";

function TeachingAnswer({ answer, title, finding, children, onDraft }: {
  answer: SavedResultExplanation | SelectorAnswer; title: string; finding: string; children?: ReactNode; onDraft: () => void;
}) {
  const selector = "question" in answer;
  const citation = answer.citation;
  return <div className="explanation-answer" data-testid={selector ? "selector-answer" : "result-explanation"}>
    <h3>{answer.status === "explained" ? title : "Insufficient evidence"}</h3>
    <p><strong>Saved finding</strong> · {finding}</p>
    <p data-testid={selector ? "selector-answer-text" : "explanation-text"}>{answer.explanation}</p>
    {children}
    {citation && <SourceCitation citation={citation} testId={selector ? "selector-citation" : "explanation-citation"} />}
    {"action" in answer && <p>{answer.action}</p>}
    <button type="button" className="button secondary" data-testid="reopen-submitted-draft" onClick={onDraft}>Reopen submitted draft</button>
  </div>;
}

export function ResultExplanation({ result, csrf, onDraft, onExplained, onSessionError, onOpenNote }: {
  onOpenNote: (id: string) => void; result: ExerciseResult; csrf: string; onDraft: () => void; onExplained: () => void; onSessionError: (error: unknown) => Promise<boolean>;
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
      {selection?.status === "explained" && selection.suggested_takeaway && <SaveTakeaway
        key={selection.result_id + "/" + selection.question} answer={selection} csrf={csrf}
        onOpenNote={onOpenNote} onSessionError={onSessionError} />}
    </section>}
  </section>;
}
