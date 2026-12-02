import { useEffect, useId, useRef, useState, type ReactNode } from "react";

export function Icon({ name }: { name: "dashboard" | "catalog" | "lesson" | "practice" | "arrow" | "check" | "objectives" | "plan" | "history" | "notes" }) {
  const paths = {
    dashboard: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></>,
    catalog: <path d="m2 9 10-5 10 5-10 5Zm4 2v6c4 3 8 3 12 0v-6m4-2v7" />,
    lesson: <><path d="M12 5C9 3 5 3 2 4v15c3-1 7-1 10 1 3-2 7-2 10-1V4c-3-1-7-1-10 1Z" /><path d="M12 5v15" /></>,
    practice: <><rect x="5" y="4" width="14" height="18" rx="2" /><path d="M9 4V2h6v2M9 10h6M9 14h6M9 18h3" /></>,
    objectives: <><path d="M4 5h16M4 12h16M4 19h16" /><circle cx="8" cy="5" r="2" /><circle cx="16" cy="12" r="2" /><circle cx="10" cy="19" r="2" /></>,
    plan: <><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M7 2v6M17 2v6M3 11h18m-13 5h3m4 0h2" /></>,
    notes: <><rect x="5" y="3" width="14" height="18" rx="2" /><path d="M9 3v18m3-13h4m-4 4h4" /></>,
    history: <><path d="M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v6l4 2" /></>,
    arrow: <path d="M4 12h16m-6-6 6 6-6 6" />,
    check: <path d="m5 12 4 4L19 6" />,
  };
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">{paths[name]}</svg>;
}

export function CourseMenu({ title, shortTitle, children }: {
  title: string; shortTitle: string; children: ReactNode;
}) {
  const [expanded, setExpanded] = useState(false);
  const panelId = useId();
  const toggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const narrow = window.matchMedia("(max-width:650px)");
    const reset = () => setExpanded(false);
    narrow.addEventListener("change", reset);
    return () => narrow.removeEventListener("change", reset);
  }, []);
  return <div className="course-menu" onKeyDown={event => {
    if (expanded && event.key === "Escape") {
      event.preventDefault();
      setExpanded(false);
      toggle.current?.focus();
    }
  }}>
    <button type="button" ref={toggle} className="course-menu-toggle" aria-expanded={expanded}
      aria-controls={panelId} onClick={() => setExpanded(open => !open)}>
      <strong>{shortTitle}</strong><span>Course menu <span className="course-menu-chevron" aria-hidden="true" /></span>
    </button>
    <div id={panelId} className="course-menu-panel">
      <p className="course-nav-name">{title}</p>{children}
    </div>
  </div>;
}

const ckaDestinations = [
  ["course", "CKA course", "lesson"], ["lessons", "Lessons", "lesson"], ["practice", "Practice", "practice"],
  ["history", "History", "history"], ["objectives", "Objective map", "objectives"],
  ["plan", "Study plan", "plan"], ["notes", "My notes", "notes"],
] as const;

export function CkaNavigation({ title, courseAvailable, current, onOpen, busy }: {
  title: string; courseAvailable: boolean; current?: string; busy?: boolean;
  onOpen?: (page: typeof ckaDestinations[number][0]) => void;
}) {
  return <CourseMenu title={title} shortTitle="CKA"><nav aria-label="CKA navigation">
    {ckaDestinations.filter(([page]) => page !== "course" || courseAvailable).map(([page, label, icon]) => {
      const active = current === page;
      const props = { className: active ? "nav-item active" : "nav-item",
        "aria-current": active ? (onOpen ? "page" as const : "location" as const) : undefined };
      const contents = <><Icon name={icon} />{label}</>;
      return onOpen ? <button key={page} {...props} disabled={busy} onClick={() => onOpen(page)}>{contents}</button>
        : <a key={page} {...props} href={"#" + page}>{contents}</a>;
    })}
  </nav></CourseMenu>;
}
