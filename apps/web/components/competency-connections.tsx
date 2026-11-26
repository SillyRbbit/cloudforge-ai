"use client";

import type { paths } from "../../../packages/contracts/schema";
import { useSavedRecord } from "../lib/use-saved-record";
import { checkpointOutcomes } from "./checkpoint";

type ConnectionList = paths["/v1/enrollments/{enrollment_id}/competency-connections"]["get"]["responses"][200]["content"]["application/json"];

export function CompetencyConnections({ enrollmentId, onSessionError }: {
  enrollmentId: string; onSessionError: (error: unknown) => Promise<boolean>;
}) {
  const enrollment = encodeURIComponent(enrollmentId);
  const saved = useSavedRecord<ConnectionList>("/enrollments/" + enrollment + "/competency-connections", onSessionError);
  if (saved.error) return <p role="alert" className="notice error">{saved.error}{" "}
    <button className="text-button" onClick={saved.retry}>Retry related practice</button></p>;
  if (!saved.data?.connections.length) return null;

  return <section aria-labelledby="related-practice-heading" className="related-practice">
    <h2 id="related-practice-heading">Related practice from another course</h2>
    {saved.data.connections.map(connection => {
      const { evidence, practice } = connection;
      return <article className="cert-card" key={connection.id}>
        <h3>{practice.title}</h3>
        <p>{connection.rationale}</p>
        <p><strong>{connection.source_course_title} · {evidence.title}</strong><br />
          Supporting observation {evidence.observation_passed ? "met" : "missed"} · {evidence.score} / {evidence.total} overall<br />
          {checkpointOutcomes[evidence.outcome]} · {evidence.assistance}
          {evidence.checked_at && <> · <time dateTime={evidence.checked_at}>{new Date(evidence.checked_at).toLocaleDateString()}</time></>}
        </p>
        <details><summary>Mapping and evidence versions</summary>
          <dl className="claim-evidence">
            <div><dt>Source objective</dt><dd>{connection.source_objective_id} · {connection.source_curriculum_revision}</dd></div>
            <div><dt>Saved snapshot check</dt><dd>{evidence.case_id} · Case revision {evidence.case_revision} · Grader revision {evidence.grader_revision}</dd></div>
            <div><dt>Destination objective</dt><dd>{connection.destination_objective_id} · {connection.destination_curriculum_revision} · Package release {connection.destination_package_revision}</dd></div>
            <div><dt>Reviewed relationship</dt><dd>Supporting overlap · Mapping revision {connection.revision}</dd></div>
          </dl>
        </details>
        <p className="small-note">Practice in this course earns its own score.</p>
        <div className="button-row">
          <a className="button secondary" href={practice.href}>Preview related practice</a>
          <a className="text-button" href={"/?fromEnrollment=" + enrollment + evidence.href}>Open original checkpoint result</a>
        </div>
      </article>;
    })}
  </section>;
}
