import type { SelectorAnswer } from "../lib/types";
import { safeSourceUrl } from "./learning";

export const selectorQuestions = {
  matched: "Which Pods matched?",
  missed: "Why was an intended API Pod missed?",
  worker: "Why was the worker included?",
} as const satisfies Record<SelectorAnswer["question"], string>;

export function PodComparisons({ answer }: { answer: SelectorAnswer }) {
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

export function SourceCitation({ citation, testId }: { citation: NonNullable<SelectorAnswer["citation"]>; testId: string }) {
  const url = safeSourceUrl(citation.url);
  return <><figure data-testid={testId}>
    <blockquote>{citation.passage}</blockquote>
    <figcaption>{url ? <a href={url} target="_blank" rel="noopener noreferrer">{citation.title}<span className="sr-only"> (opens in a new tab)</span></a> : citation.title}
      {" · Passage revision "}{citation.revision}</figcaption>
  </figure>
  <p className="source-credit">Kubernetes contributors · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0<span className="sr-only"> (opens in a new tab)</span></a></p></>;
}
