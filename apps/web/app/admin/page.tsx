import type { Metadata } from "next";
import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { Brand } from "../../components/brand";
import { DoctorReportViewer } from "../../components/doctor-report-viewer";
import type { components } from "../../../../packages/contracts/schema";
import styles from "./page.module.css";

type Overview = components["schemas"]["AdminOverview"];
type Access = Overview["access"];
type Release = components["schemas"]["AdminRelease"];

export const metadata: Metadata = { title: "Admin Center · CloudForge AI" };
const source = "https://github.com/SillyRbbit/cloudforge-ai/blob/2bf9f5c3aeb2031a802b4ce4ea922aed6cdfb5d9/";
const invitations = source + "README.md#invite-a-second-learner-locally";
const revocation = source + "README.md#revoke-the-beta-learners-access";
const registry = source + "docs/CERTIFICATION_REGISTRY.md#review-publish-and-change-the-default";
const statusLabels = { available: "Available for enrollment", inactive: "Inactive release",
  ineligible: "Enrollment unavailable", unknown: "Eligibility unknown" };

function releaseGuide(row: Release) {
  return row.vendor_id === "cncf" && row.certification_id === "cka" ? source + "README.md#publish-a-pack-locally" : registry;
}

function stamp(value: string) {
  return <time dateTime={value}>{new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium", timeStyle: "short", timeZone: "UTC",
  }).format(new Date(value))} UTC</time>;
}

function Attention({ access, releases }: Overview) {
  const items: React.ReactNode[] = [];
  if (access.invitation === "expired" || access.expires_soon) {
    items.push(<>{access.invitation === "expired" ? "Invitation expired" : "Invitation expires within one hour"}
      {access.expires_at && <> · {stamp(access.expires_at)}</>}. <a href={invitations}>Review or reissue the invitation</a>.</>);
  }
  if (!access.beta_enabled && access.invitation === "pending") {
    items.push(<>Beta access is disabled while an invitation is outstanding. <a href={invitations}>Review beta setup or cancel the invitation</a>.</>);
  }
  if (releases === null) {
    items.push(<>The release registry could not be read. <a href={registry}>Check the configured registry</a>, then refresh.</>);
  } else {
    if (releases.length === 0) items.push(<>The registry contains no published releases. <a href={registry}>Review release publication</a>.</>);
    for (const release of releases.filter(row => row.enrollment === "unknown" || row.enrollment === "ineligible")) {
      items.push(<>{release.title} · {release.exam_version} r{release.package_revision}. {release.reason} <a href={releaseGuide(release)}>Inspect the release</a>.</>);
    }
  }
  return <section className={styles.attention} aria-labelledby="attention">
    <h2 id="attention">Needs attention</h2>
    {items.length ? <ul>{items.map((item, index) => <li key={index}>{item}</li>)}</ul> : <p>No access or release issues found.</p>}
  </section>;
}

function AccessPanel({ access }: { access: Access }) {
  const learner = { none: "No beta account", active: "Active", paused: "Paused while beta access is disabled", revoked: "Revoked" };
  const invitation = { none: "No invitation issued", pending: "Pending", canceled: "Canceled", expired: "Expired", redeemed: "Redeemed" };
  return <section className={styles.panel} aria-labelledby="access">
    <h2 id="access">Access</h2>
    <dl className={styles.facts}>
      <dt>Installation owner</dt><dd><strong>{access.owner_name}</strong><br />{access.owner_email}</dd>
      <dt>Beta access</dt><dd>{access.beta_enabled ? "Enabled" : "Disabled"}</dd>
      <dt>Beta learner</dt><dd>{learner[access.learner_status]}{access.learner_status !== "none" && <> · {access.beta_email}</>}</dd>
      <dt>Invitation</dt><dd>{invitation[access.invitation]}{access.beta_email && access.invitation !== "redeemed" && <> · {access.beta_email}</>}
        {access.expires_at && <><br />Expiry · {stamp(access.expires_at)}</>}</dd>
    </dl>
    {access.learner_status === "none" ? <a href={invitations}>Beta setup and invitation instructions</a>
      : <a href={revocation}>{access.learner_status === "revoked" ? "Review access and recovery limits" : "Review how to revoke access"}</a>}
  </section>;
}

function ReleaseList({ rows }: { rows: Release[] }) {
  return <ul className={styles.releases}>{rows.map(row => <li key={JSON.stringify([row.vendor_id, row.certification_id, row.exam_version, row.package_revision])}>
        <div><strong>{row.title}</strong><small>{row.vendor_id} / {row.certification_id} · {row.exam_version} · Revision {row.package_revision}</small></div>
        <span className={`badge ${row.enrollment === "available" ? "teal" : ""}`}>{statusLabels[row.enrollment]}</span>
        <a href={releaseGuide(row)} aria-label={`Operator guide for ${row.title}, ${row.exam_version}, revision ${row.package_revision}`}>Operator guide</a>
      </li>)}</ul>;
}

function Releases({ rows }: { rows: Release[] | null }) {
  const available = rows?.filter(row => row.enrollment === "available") ?? [];
  const problems = rows?.filter(row => row.enrollment === "ineligible" || row.enrollment === "unknown") ?? [];
  const history = rows?.filter(row => row.enrollment === "inactive") ?? [];
  return <section className={styles.panel} aria-labelledby="releases"><h2 id="releases">Certification releases</h2>
    {rows === null ? <p>Registry unavailable. Enrollment availability is unknown.</p> :
      rows.length === 0 ? <p>No published releases.</p> : <>
        <p className="muted">{available.length} of {rows.length} releases available for enrollment.</p>
        {available.length + problems.length > 0 && <ReleaseList rows={[...available, ...problems]} />}
        {history.length > 0 && <details className={styles.history}>
          <summary>Release history ({history.length})</summary>
          <ReleaseList rows={history} />
        </details>}
      </>}
  </section>;
}

export default async function AdminPage() {
  const token = (await cookies()).get("cf_session")?.value;
  if (!token) redirect("/");
  const apiOrigin = process.env.CLOUDFORGE_API_URL ?? "http://127.0.0.1:8000";
  const response = await fetch(apiOrigin + "/v1/admin/overview", {
    headers: { Cookie: "cf_session=" + encodeURIComponent(token) }, cache: "no-store",
    redirect: "error", signal: AbortSignal.timeout(20000),
  }).catch(() => null);
  if (response?.status === 401) redirect("/");
  if (response?.status === 403) notFound();
  const overview: Overview | null = response?.ok ? await response.json() : null;
  return <div className={styles.shell}>
    <a className="skip-link" href="#main-content">Skip to main content</a>
    <header className="cert-topbar"><Brand /><a href="/">Learning dashboard</a></header>
    <main id="main-content" tabIndex={-1} className={styles.main}>
      <h1>Admin Center</h1>
      {overview ? <>
        <p className="muted">Installation overview updated {stamp(overview.checked_at)}</p>
        <Attention {...overview} />
        <div className={styles.grid}><AccessPanel access={overview.access} /><Releases rows={overview.releases} /></div>
        <section className={styles.panel}><h2>Local diagnostics</h2><DoctorReportViewer /></section>
      </> : <section className={styles.panel}><h2>Overview unavailable</h2><p>The service could not verify the installation overview.</p>
        <a href="/admin">Try again</a></section>}
    </main>
  </div>;
}
