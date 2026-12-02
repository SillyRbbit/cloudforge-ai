"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import { coursePresentation, matchesSearch, providerName, remainingPlaceholders, unspecifiedLabs,
  type CourseIcon, type LabRequirements } from "../lib/certification-library";
import type { CertificationCatalog, CertificationCard, EnrollmentCreated } from "../lib/types";
import styles from "./certification-library.module.css";
import { LabReadiness } from "./lab-readiness";

function LibraryIcon({ name }: { name: CourseIcon | "library" | "search" }) {
  const paths = {
    library: <><path d="m2 9 10-5 10 5-10 5Z" /><path d="M6 11v6c4 3 8 3 12 0v-6M22 9v7" /></>,
    search: <><circle cx="10.5" cy="10.5" r="6.5" /><path d="m16 16 5 5" /></>,
    kubernetes: <><path d="m12 2 5 3v6l-5 3-5-3V5Zm0 12v8M7 5l5 3 5-3M12 8v6M7 10l-5 3v6l5 3 5-3M2 13l5 3 5-3M7 16v6m10-12 5 3v6l-5 3-5-3m0-6 5 3 5-3m-5 3v6" /></>,
    ai: <><path d="M10 4a3 3 0 0 0-5 2 3 3 0 0 0-2 5 4 4 0 0 0 1 7 3 3 0 0 0 6 2V4Zm0 4H7m3 7H6m8-9h5m-5 6h8m-8 6h5M14 3v18" /><circle cx="20" cy="6" r="1" /><circle cx="20" cy="18" r="1" /></>,
    devops: <><rect x="3" y="3" width="7" height="7" rx="2" /><rect x="14" y="14" width="7" height="7" rx="2" /><path d="M6.5 10v4a4 4 0 0 0 4 4H14M10 6.5h4a4 4 0 0 1 4 4V14" /></>,
    cloud: <path d="M7 19a5 5 0 1 1 0-10 7 7 0 0 1 13-1 5.5 5.5 0 0 1-1 11Z" />,
    terraform: <><path d="m5 5-3 5h20l-3-5ZM3 15h18M4 20h16" /></>,
    security: <><path d="m12 2 8 4v6c0 5-8 10-8 10S4 17 4 12V6Z" /><path d="m8 12 3 3 5-6" /></>,
    book: <><path d="M12 5v16M3 3h4a5 5 0 0 1 5 3 5 5 0 0 1 5-3h4v16h-4a5 5 0 0 0-5 2 5 5 0 0 0-5-2H3Z" /></>,
  };
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>;
}

function Requirements({ labs }: { labs: LabRequirements }) {
  return <details className={styles.requirements}><summary>Lab requirements</summary>
    <dl><dt>Coursework</dt><dd>{labs.coursework}</dd><dt>Practical environment</dt><dd>{labs.practical}</dd>
      <dt>GPU</dt><dd>{labs.gpu}</dd></dl>
  </details>;
}

export function CourseCatalog({ csrf, onSessionError }: { csrf: string; onSessionError: (error: unknown) => Promise<boolean> }) {
  const list = useSavedRecord<CertificationCatalog>("/certifications", onSessionError);
  const mutation = useSavedMutation(onSessionError);
  const [query, setQuery] = useState("");
  const [provider, setProvider] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const search = useRef<HTMLInputElement>(null);
  useEffect(() => { heading.current?.focus({ preventScroll: true }); }, []);

  function useRelease(course: CertificationCard) {
    void mutation.run(async signal => {
      const { vendor_id, certification_id, exam_version, package_revision, generation } = course;
      const revision = { package_revision, generation };
      const path = course.enrollment_id ? "/enrollments/" + encodeURIComponent(course.enrollment_id) + "/upgrade" : "/enrollments";
      const body = course.enrollment_id ? revision : { vendor_id, certification_id, exam_version, ...revision };
      const record = await request<EnrollmentCreated>(path, { method: "POST", csrf, signal, body });
      if (!signal.aborted) window.location.hash = "#enrollments/" + encodeURIComponent(record.enrollment_id);
    });
  }

  const courses = list.data?.courses ?? [];
  const placeholders = remainingPlaceholders(courses);
  const vendors = [...new Set([...courses.map(c => c.vendor_id), ...placeholders.map(c => c.vendor)])]
    .sort((a, b) => providerName(a).localeCompare(providerName(b)));
  const visible = courses.filter(c => (!provider || provider === c.vendor_id) && matchesSearch(query,
    [c.title, coursePresentation(c).exam, c.certification_id, c.vendor_id, providerName(c.vendor_id)]));
  const visiblePlaceholders = placeholders.filter(c => (!provider || provider === c.vendor) && matchesSearch(query,
    [c.title, c.exam, c.certification, c.vendor, providerName(c.vendor), c.certification === "az-401" ? "Azure DevOps" : ""]));
  const count = visible.length + visiblePlaceholders.length;

  return <section className={styles.library} aria-labelledby="certification-library-title">
    <header className={styles.heading}><LibraryIcon name="library" />
      <h1 id="certification-library-title" tabIndex={-1} ref={heading}>CloudForge Certification Library</h1>
    </header>
    {!list.data ? list.error
      ? <div className="notice error" role="alert"><p>{list.error}</p><button className="text-button" onClick={list.retry}>Try again</button></div>
      : <p role="status">Opening your course records…</p>
      : <>
        <div className={styles.search}><LibraryIcon name="search" />
          <input ref={search} type="search" aria-label="Search certifications" placeholder="Search certifications…"
            value={query} onChange={event => setQuery(event.target.value)} />
          {query && <button type="button" className={styles.clear} onClick={() => { setQuery(""); search.current?.focus(); }}>Clear search</button>}
        </div>
        <fieldset className={styles.filters}><legend>Provider</legend><div>
          <button type="button" aria-pressed={!provider} onClick={() => setProvider("")}>All providers</button>
          {vendors.map(vendor => <button type="button" key={vendor} aria-pressed={provider === vendor}
            onClick={() => setProvider(vendor)}>{providerName(vendor)}</button>)}
        </div></fieldset>
        <div className={styles.resultLine}><p role="status" aria-live="polite" aria-atomic="true">
          {count} of {courses.length + placeholders.length} {courses.length + placeholders.length === 1 ? "certification" : "certifications"}
        </p><p>Planned courses have no release date.</p></div>
        {mutation.error && <div className="notice error" role="alert"><p>{mutation.error}</p>
          <button className="text-button" onClick={list.retry}>Refresh catalog</button></div>}
        <div className={styles.rows}>
          {visible.map(course => {
            const { exam, icon, labs } = coursePresentation(course);
            const status = course.enrollment_id ? "Enrolled" : course.unavailable_reason ? "Unavailable" : "Available";
            const root = "#enrollments/" + encodeURIComponent(course.enrollment_id ?? "");
            return <article className={styles.row} key={JSON.stringify([course.vendor_id, course.certification_id, course.exam_version])} aria-label={course.title}>
              <div className={styles.icon}><LibraryIcon name={icon} /></div>
              <div className={styles.content}><h2>{course.title}</h2>
                <p className={styles.provider}>{providerName(course.vendor_id)} · {exam} · {course.exam_version}</p>
                <p className={styles.coverage}>Release {course.enrolled_revision ?? course.package_revision} · {course.covered_objective_count} of {course.objective_count} objectives covered · {course.lesson_count} lessons · {course.question_count} questions</p>
                <ul className={styles.tags} aria-label="Learning environments">{labs.summary.map(label => <li key={label}>{label}</li>)}</ul>
                <Requirements labs={labs} />
                {labs.setup && <LabReadiness key={course.enrolled_revision ?? course.package_revision}
                  title={course.title} edition={`${exam} · ${course.exam_version} · Release ${course.enrolled_revision ?? course.package_revision}`}
                  labs={labs} guide={labs.setup} />}
                {course.unavailable_reason && <p className={styles.warning}>{course.unavailable_reason}</p>}
                {!course.is_cka && course.enrollment_id && course.enrolled_revision !== null && course.package_revision > course.enrolled_revision &&
                  <div className={styles.update}><p>Release {course.package_revision} is available. Your saved practice and result links carry over.</p>
                    <button className="button secondary" disabled={mutation.pending || !!course.unavailable_reason}
                      onClick={() => useRelease(course)}>Use release {course.package_revision}</button></div>}
              </div>
              <div className={styles.actions}><span className={`${styles.status} ${status === "Enrolled" ? styles.enrolled : status === "Available" ? styles.available : styles.unavailable}`}>{status}</span>
                {course.enrollment_id ? <><a className="button primary" href={root + "/resume"}>Resume course</a>
                  <a className={styles.overview} href={root}>Course overview</a></>
                  : <button className="button primary" disabled={mutation.pending || !!course.unavailable_reason} onClick={() => useRelease(course)}>Enroll</button>}
              </div>
            </article>;
          })}
          {visiblePlaceholders.map(course => <article className={`${styles.row} ${styles.planned}`} key={course.vendor + "/" + course.certification} aria-label={course.title}>
            <div className={styles.icon}><LibraryIcon name={course.icon} /></div>
            <div className={styles.content}><h2>{course.title}</h2>
              <p className={styles.provider}>{providerName(course.vendor)} · {course.exam}</p>
              <p className={styles.coverage}>{course.activationGuide ? "Ask your operator to activate the reviewed course in this installation." : "Future CloudForge course · Enrollment is not open"}</p>
              <Requirements labs={unspecifiedLabs} />
              {course.activationGuide && <a className={styles.source} href={course.activationGuide}>Course and activation guide</a>}
              <a className={styles.source} href={course.source}>Official credential details</a>
            </div><div className={styles.actions}><span className={styles.status}>{course.activationGuide ? "Inactive here" : "Planned"}</span></div>
          </article>)}
        </div>
        {!count && <div className={styles.empty}><h2>No certifications match your search</h2>
          <p>Try another course name, exam code or provider.</p>
          <button className="button secondary" onClick={() => { setQuery(""); setProvider(""); search.current?.focus(); }}>Reset search and filters</button>
        </div>}
      </>}
  </section>;
}
