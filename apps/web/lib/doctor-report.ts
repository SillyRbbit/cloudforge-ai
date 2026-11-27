// A display-only projection of untrusted local-doctor JSON, never learner evidence.
export const MAX_REPORT_BYTES = 256 * 1024;
export const MAX_REPORT_CHECKS = 256;
export const MAX_REPORT_TEXT = 2000;
export const doctorStatuses = ["passed", "failed", "advisory", "not_checked"] as const;
export type DoctorStatus = typeof doctorStatuses[number];
export const doctorStatusLabels: Record<DoctorStatus, string> = {
  passed: "Passed", failed: "Failed", advisory: "Advisory", not_checked: "Not checked",
};
export type DoctorCheck = {
  id: string; category: "local" | "optional_lab"; required: boolean; status: DoctorStatus;
  summary: string; guidance: string; details: { label: string; value: string }[];
  omittedDetails: boolean; documentation: { label: string; href: string }[]; omittedLinks: boolean;
};
export type DoctorReport = {
  checkedAt: string; future: boolean; counts: Record<DoctorStatus, number>; exitCode: number; checks: DoctorCheck[];
};

const reviewedDocs = "https://github.com/SillyRbbit/cloudforge-ai/blob/d898b20cd7e58d8ba0035b26ba4ff7b3889d9bad/";
const documentation: Record<string, string> = {
  "docs/LOCAL_DOCTOR.md": "Local doctor instructions",
  "docs/LOCAL_DOCTOR.md#versions-and-dependencies": "Versions and dependencies",
  "README.md#start": "Start CloudForge",
  "README.md#optional-local-postgresql": "Optional local PostgreSQL",
  "docs/BACKUP_RECOVERY.md": "Backup and recovery",
  "docs/ENROLLMENT_MIGRATION.md": "Enrollment migration",
  "docs/CERTIFICATION_REGISTRY.md": "Certification registry",
  "docs/LAB_SETUP.md": "Lab setup guidance",
  "docs/AI103_FOUNDRY_LAB.md": "Foundry lab runbook",
  "labs/cka-local/README.md": "Local Kubernetes exercises",
};

export class DoctorReportError extends Error {
  constructor(message: string, readonly kind: "invalid" | "unsupported" = "invalid") { super(message); }
}
function invalid(message: string): never { throw new DoctorReportError(message); }
function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function text(value: unknown, limit = MAX_REPORT_TEXT, empty = false): value is string {
  return typeof value === "string" && (empty || value.trim().length > 0) && value.length <= limit;
}

export function parseDoctorReport(source: string, now = Date.now()): DoctorReport {
  if (source.length > MAX_REPORT_BYTES || new TextEncoder().encode(source).length > MAX_REPORT_BYTES)
    invalid("The report exceeds 256 KiB. Choose a smaller doctor JSON report.");
  let value: unknown;
  try { value = JSON.parse(source.replace(/^\uFEFF/, "")); }
  catch { invalid("The file is not valid JSON. Save only the output of the silent doctor command."); }
  if (!object(value)) invalid("The report must be a JSON object.");
  if (value.format_version !== 1)
    throw new DoctorReportError("Unsupported report format. This viewer accepts local-doctor format version 1.", "unsupported");
  if (value.scope !== "local_observations_only") invalid("The report must contain local observations only.");
  // Doctor emits UTC ISO timestamps with up to six fractional digits. Reject
  // rolled-over dates rather than letting Date.parse normalize an invalid day.
  const stamp = value.checked_at;
  if (typeof stamp !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(stamp))
    invalid("The report needs a valid UTC observation time in checked_at.");
  const time = Date.parse(stamp);
  if (!Number.isFinite(time) || new Date(time).toISOString().slice(0, 19) !== stamp.slice(0, 19))
    invalid("The report contains an invalid observation date or time.");
  if (!Array.isArray(value.checks) || value.checks.length < 1 || value.checks.length > MAX_REPORT_CHECKS)
    invalid("The report must contain between 1 and 256 checks.");

  const ids = new Set<string>();
  const counts = { passed: 0, failed: 0, advisory: 0, not_checked: 0 };
  const checks: DoctorCheck[] = value.checks.map((check: unknown) => {
    if (!object(check) || !text(check.id, 160) || /[\u0000-\u001f\u007f]/.test(check.id))
      invalid("Each check needs a nonempty ID of at most 160 characters, without control characters.");
    if (ids.has(check.id)) invalid("The report contains duplicate check IDs.");
    ids.add(check.id);
    if (check.category !== "local" && check.category !== "optional_lab") invalid("A check has an unsupported category.");
    if (typeof check.required !== "boolean" || (check.category === "optional_lab" && check.required))
      invalid("A check has an invalid requirement flag. Optional lab checks cannot be required.");
    if (!doctorStatuses.includes(check.status as DoctorStatus)) invalid("A check has an unsupported status.");
    const status = check.status as DoctorStatus;
    if (!text(check.summary) || !text(check.guidance, MAX_REPORT_TEXT, true))
      invalid("Each check needs a summary and guidance of at most 2,000 characters each.");
    if (!object(check.details)) invalid("Each check needs a details object.");
    if (!Array.isArray(check.documentation) || check.documentation.length > 16 ||
        !check.documentation.every(path => text(path, 256))) invalid("A check has an invalid documentation list.");

    // Unknown fields/nested details are not retained. Bound every displayed
    // primitive, even for future checks whose IDs are not known to this app.
    const details: DoctorCheck["details"] = [];
    let omittedDetails = false;
    for (const [label, detail] of Object.entries(check.details)) {
      if (details.length >= 24 || !text(label, 128) ||
          !(detail === null || typeof detail === "boolean" ||
            (typeof detail === "number" && Number.isFinite(detail)) || text(detail, MAX_REPORT_TEXT, true))) {
        omittedDetails = true; continue;
      }
      details.push({ label, value: detail === null ? "Not supplied" : String(detail) });
    }
    const paths = [...new Set(check.documentation as string[])];
    const allowed = paths.filter(path => Object.hasOwn(documentation, path));
    counts[status]++;
    return { id: check.id, category: check.category, required: check.required, status,
      summary: check.summary, guidance: check.guidance, details, omittedDetails,
      documentation: allowed.map(path => ({ label: documentation[path], href: reviewedDocs + path })),
      omittedLinks: allowed.length !== paths.length };
  });
  const expectedExit = counts.failed ? 1 : checks.some(c => c.required && c.status === "not_checked") ? 2 : 0;
  const suppliedCounts = value.counts;
  if (!object(suppliedCounts) || doctorStatuses.some(status => suppliedCounts[status] !== counts[status]))
    invalid("The reported totals do not match the checks. Generate a new report; no partial result was loaded.");
  if (value.exit_code !== expectedExit)
    invalid("The reported exit code does not match the checks. Generate a new report; no partial result was loaded.");
  return { checkedAt: stamp, future: time > now, counts, exitCode: expectedExit, checks };
}
