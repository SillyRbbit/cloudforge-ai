"use client";

import { useEffect, type MouseEvent, type ReactNode } from "react";

type AnswerFilter = "all" | "missed" | "unanswered";
type ReviewPlace = {
  result: string; lesson: string; question: string; number: number; filter?: AnswerFilter;
};

function placeAt(page: "result" | "lesson"): ReviewPlace | undefined {
  if (typeof window === "undefined") return;
  const place: ReviewPlace | undefined = window.history.state?.cloudforgeQuestion;
  if (place?.[page] === window.location.href && typeof place.result === "string" &&
      place.result.startsWith(location.origin + location.pathname + location.search + "#")) return place;
}

export function savedAnswerFilter(): AnswerFilter {
  return placeAt("result")?.filter ?? "all";
}

// Keep ordinary lesson/result URLs. Each history entry carries only its own reading position,
// so Back, Forward and reload can restore it without touching a learner record.
function follow(event: MouseEvent<HTMLAnchorElement>, place: ReviewPlace) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
  const from = window.location.href;
  const to = event.currentTarget.href;
  if (new URL(to).origin !== location.origin || new URL(to).pathname !== location.pathname) return;
  event.preventDefault();
  history.replaceState({ ...history.state, cloudforgeQuestion: place }, "", from);
  history.pushState({ cloudforgeQuestion: place }, "", to);
  window.dispatchEvent(new HashChangeEvent("hashchange", {oldURL: from, newURL: to}));
}

export function ReviewLessonLink({ href, question, number, filter, children, className }: {
  href: string; question: string; number: number; filter?: AnswerFilter; children: ReactNode; className?: string;
}) {
  return <a className={className} href={href} onClick={event => follow(event, {
    result: location.href, lesson: event.currentTarget.href, question, number, filter,
  })}>{children}</a>;
}

export function ReturnToQuestion({ afterReading = false }: { afterReading?: boolean }) {
  const place = placeAt("lesson");
  if (!place) return null;
  return <p><a className="text-button" href={place.result} onClick={event => follow(event, place)}>
    {afterReading ? "Finish review and return to question " + place.number : "Return to question " + place.number + " in saved result"}
  </a></p>;
}

export function useRestoreQuestion(attemptId: string) {
  useEffect(() => {
    const place = placeAt("result");
    if (!place) return;
    const target = document.getElementById("review-question-" + place.question);
    target?.focus({preventScroll: true});
    target?.scrollIntoView({block: "start"});
  }, [attemptId]);
}
