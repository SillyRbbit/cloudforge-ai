import { useEffect, useRef, useState, type FormEvent } from "react";
import { request } from "../lib/api";
import { useSavedMutation, useSavedRecord } from "../lib/use-saved-record";
import { FoundryClaimPractice, CleanupReminder as Reminder } from "./foundry-claim-practice";
import type { FoundryAttempt, FoundryList, FoundryStart, FoundryReview } from "../lib/types";

const freeAccount = "https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account";
const portal = "https://portal.azure.com/";
const training = "https://learn.microsoft.com/en-us/azure/foundry/";
const pricing = "https://azure.microsoft.com/en-us/pricing/details/foundry-agent-service/";
const amount = (cents: number) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(cents / 100);

type Controls = { csrf: string; onSessionError: (error: unknown) => Promise<boolean> };
export const foundryLabHref = (enrollment: string) => "#enrollments/" + encodeURIComponent(enrollment) + "/foundry-lab";
const when = (value: string) => new Date(value).toLocaleString();
const modeName = (mode: FoundryAttempt["mode"]) => mode === "live" ? "Live Azure lab" : "Offline rehearsal";

function AccountDisclosure() {
  return <section className="foundry-disclosure" aria-label="Azure account and cost disclosure">
    <h2>Before you start</h2>
    <p>You need an Azure account and access to an active Azure subscription to run this live lab. If you don’t have one, you can create a free Azure account at <a href={freeAccount} target="_blank" rel="noreferrer">{freeAccount}</a>. Eligible new users can use trial credits for eligible services. Azure resources can incur charges, so check the estimated lab cost and your available credits before starting.</p>
    <p>Microsoft advertises $200 of credit for eligible new customers to use within 30 days. Check your remaining credit, expiration date and eligibility for this model in the Azure portal. This lab requires no billing upgrade.</p>
  </section>;
}

function AzureSetupGuide() {
  return <section className="cert-card" aria-labelledby="foundry-azure-setup">
    <h2 id="foundry-azure-setup">Set up Azure before starting the timer</h2>
    <p>For the live lab, run these commands in your own terminal. You can open this guide or use Offline rehearsal at any time. The 60-minute timer starts when you choose <strong>Start live lab</strong>.</p>
    <ol className="foundry-steps">
      <li><strong>Confirm your subscription.</strong> If needed, sign in with <code>az login</code> and select the subscription you intend to use. Check its name, ID, cloud and state before continuing.
        <pre tabIndex={0}><code>{`az account show --query '{subscription:name,subscriptionId:id,cloud:environmentName,state:state}' -o table`}</code></pre>
        Look for your intended subscription, <code>AzureCloud</code> and <code>Enabled</code>.
      </li>
      <li><strong>Check the provider registration.</strong> This command reads the current state.
        <pre tabIndex={0}><code>az provider show --namespace Microsoft.CognitiveServices --query registrationState -o tsv</code></pre>
        If it says <code>Registered</code>, continue. If it says <code>Registering</code>, wait and check again.
        <details><summary>How to register if the result is NotRegistered</summary>
          <p>Registration changes the selected subscription. When you are ready for the live lab and have permission, run the following command, then repeat the state check. If access is denied, ask your subscription administrator to register the provider.</p>
          <pre tabIndex={0}><code>az provider register --namespace Microsoft.CognitiveServices --wait</code></pre>
        </details>
      </li>
      <li><strong>Look up the exact model in East US 2.</strong> Read the Foundry catalog entry for the lab’s base model and Global Standard deployment.
        <pre tabIndex={0}><code>{`az cognitiveservices model list --location eastus2 \\
  --query "[?kind=='AIServices' && model.name=='gpt-4.1-mini' && model.version=='2025-04-14'].model.skus[] | [?name=='GlobalStandard' && usageName=='OpenAI.GlobalStandard.gpt4.1-mini'].{sku:name,quotaMetric:usageName}" -o table`}</code></pre>
        Look for <code>GlobalStandard</code> and <code>OpenAI.GlobalStandard.gpt4.1-mini</code>. A catalog entry alone does not guarantee a new deployment. In the <a href="https://ai.azure.com/" target="_blank" rel="noreferrer">Foundry portal</a>, check that this subscription can make a new deployment of this version and SKU in East US 2, especially if the model is marked legacy or deprecated. Leave the deployment unsubmitted.
      </li>
      <li><strong>Check your remaining regional quota.</strong> Read usage for the matching quota metric.
        <pre tabIndex={0}><code>{`az cognitiveservices usage list --location eastus2 \\
  --query "[?name.value=='OpenAI.GlobalStandard.gpt4.1-mini'].{used:currentValue,limit:limit,unit:unit}" -o table`}</code></pre>
        Subtract used from limit and confirm the remainder covers the capacity you plan to deploy. If either lookup is empty, fails, or shows insufficient quota, leave the timer stopped and check availability and quota with your subscription administrator.
      </li>
    </ol>
    <p>Once ready, start the live lab and run the attempt’s separate terminal preflight before creating its resources.</p>
  </section>;
}

function PreflightGuide() {
  return <section className="cert-card" aria-labelledby="foundry-preflight"><h2 id="foundry-preflight">Resources, permissions and estimated cost</h2>
    <dl className="foundry-fields">
      <div><dt>Dedicated scope</dt><dd>One new tagged resource group in East US 2, one Foundry account and project, one Global Standard gpt-4.1-mini deployment and one prompt agent. Use the exact names and ownership tag recorded on your attempt. Leave tools, tracing and hosted compute off.</dd></div>
      <div><dt>Subscription and permissions</dt><dd>Confirm the intended subscription in your terminal. You need permission to create and delete the dedicated group, manage the Foundry resource, project and model deployment, and create and run an agent in the project. Cleanup verification needs read access to resource groups, tagged resources, and active and deleted Foundry accounts in the approved subscription. Check Foundry Account Owner or equivalent resource permissions, Foundry User or equivalent project access, model availability and deployment quota with your administrator.</dd></div>
      <div><dt>Estimated model use</dt><dd>Two responses using 2,000 input tokens at $0.0004 per 1,000 and 400 output tokens at $0.0016 per 1,000 cost an estimated <strong>$0.00144 USD</strong>. The estimate excludes tax, extra turns and optional services. Actual usage and your subscription price can differ. Your approved maximum records permission and does not enforce an Azure billing limit.</dd></div>
      <div><dt>Cleanup scope</dt><dd>Delete the attempt’s dedicated group and any resources created separately for this attempt. Never put unrelated resources in the group. Keep terminal access until its absence has been verified.</dd></div>
    </dl>
    <nav className="button-row" aria-label="Microsoft lab references">
      <a href={training + "agents/environment-setup"} target="_blank" rel="noreferrer">Foundry permissions</a>
      <a href={training + "tutorials/quickstart-create-foundry-resources"} target="_blank" rel="noreferrer">Resource quickstart</a>
      <a href={pricing} target="_blank" rel="noreferrer">Agent Service pricing</a>
      <a href="https://azure.microsoft.com/en-us/pricing/details/cognitive-services/openai-service/" target="_blank" rel="noreferrer">Model pricing</a>
    </nav>
  </section>;
}

function labApi(id: string) { return "/enrollments/" + encodeURIComponent(id) + "/foundry-lab/attempts"; }
const active = (a: FoundryAttempt) => a.status === "ready" || a.status === "running" || a.status === "awaiting_review";
const statusNames: Record<FoundryAttempt["status"], string> = {
  ready: "Ready for preflight", running: "In progress", awaiting_review: "Awaiting your review",
  passed: "Review passed", failed: "Attempt failed", expired: "Attempt expired", cancelled: "Attempt cancelled",
};
const attemptHref = (root: string, id: string) => root + "/" + encodeURIComponent(id);

export function FoundryEntry({ enrollmentId, onSessionError }: { enrollmentId: string; onSessionError: Controls["onSessionError"] }) {
  const list = useSavedRecord<FoundryList>(labApi(enrollmentId), onSessionError);
  const root = foundryLabHref(enrollmentId);
  const last = list.data?.attempts[0];
  return <section className="cert-card foundry-lab" aria-label="Guided Foundry lab">
    <h2>Test a prompt agent against a source note</h2>
    <p>Review two responses from the same agent and decide which details the supplied note supports.</p>
    <a className="button secondary" href={root}>Open guided Foundry lab</a>
    {last && <><Reminder /><p>{modeName(last.mode)} · {statusNames[last.status]} · <code>{last.resource_group}</code></p>
      <div className="button-row"><a href={attemptHref(root, last.id)}>Reopen saved attempt</a>
        <a href={attemptHref(root, last.id) + "/cleanup"}>Review cleanup</a></div></>}
  </section>;
}

function History({ attempts, root }: { attempts: FoundryAttempt[]; root: string }) {
  if (!attempts.length) return null;
  return <section className="cert-card" aria-label="Saved Foundry attempts"><h2>Saved attempts</h2>
    <Reminder /><ul className="foundry-history">{attempts.map(attempt => <li key={attempt.id}>
      <strong>{modeName(attempt.mode)} · {statusNames[attempt.status]}</strong>
      <p><time dateTime={attempt.started_at}>{when(attempt.started_at)}</time> · <code>{attempt.resource_group}</code></p>
      <p>{attempt.cleanup_state === "verified" ? "Cleanup verified" : "Cleanup pending"} · {attempt.evidence_label}</p>
      <div className="button-row"><a href={attemptHref(root, attempt.id)}>Open saved attempt</a>
        <a href={attemptHref(root, attempt.id) + "/cleanup"}>Review cleanup</a></div>
    </li>)}</ul>
  </section>;
}

function Starter({ data, root, api, csrf, onSessionError }: Controls & { data: FoundryList; root: string; api: string }) {
  const [mode, setMode] = useState<FoundryStart["mode"] | "">("");
  const [subscription, setSubscription] = useState("");
  const [maximum, setMaximum] = useState("");
  const [credits, setCredits] = useState(false);
  const [scope, setScope] = useState(false);
  const [cleanup, setCleanup] = useState(false);
  const action = useSavedMutation(onSessionError);
  const cents = Math.round(Number(maximum) * 100);
  const live = mode === "live";
  const previous = data.attempts[0];
  const pending = data.attempts.find(a => active(a) || a.cleanup_state !== "verified");
  function changeMode(next: FoundryStart["mode"]) {
    setMode(next); setScope(false); setCleanup(false); setCredits(false);
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!mode || !cleanup || (live && (!scope || !maximum || (cents === 0 && !credits)))) return;
    const body: FoundryStart = { mode, subscription_id: live ? subscription.trim().toLowerCase() : null, region: "eastus2", model: "gpt-4.1-mini",
      deployment_type: "GlobalStandard", max_spend_usd_cents: live ? cents : 0, allow_deletion: true,
      credits_confirmed: live && credits, previous_attempt_id: previous?.id ?? null };
    void action.run(async signal => {
      const next = await request<FoundryAttempt>(api, { method: "POST", csrf, body, signal });
      if (!signal.aborted) window.location.assign(attemptHref(root, next.id));
    });
  }
  if (pending) return <section className="cert-card"><h2>Continue your attempt</h2>
    <p>{active(pending) ? "An attempt is still open." : "Your last attempt needs cleanup verification."} Its dedicated group is <code>{pending.resource_group}</code>.</p>
    <a className="button primary" href={attemptHref(root, pending.id) + (active(pending) ? "" : "/cleanup")}>{active(pending) ? "Resume attempt" : "Resume cleanup"}</a></section>;
  return <form className="cert-card foundry-form" onSubmit={submit}><h2>Start an attempt</h2>
    <fieldset><legend>Choose an environment</legend>
      <label><input type="radio" name="lab-mode" checked={mode === "rehearsal"} onChange={() => changeMode("rehearsal")} /> Offline rehearsal</label>
      <label><input type="radio" name="lab-mode" checked={live} onChange={() => changeMode("live")} /> Live Azure lab</label>
    </fieldset>
    {mode && <><p>{live ? "Starting records a local approval and opens a 60-minute attempt. Create resources only after terminal preflight succeeds." : "Rehearse locally with synthetic responses, a simulated resource group and zero Azure charges."}</p>
      {live && <><label>Azure subscription ID<input type="text" required autoComplete="off" maxLength={36}
        pattern="[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}" value={subscription}
        onChange={e => { setSubscription(e.target.value); setScope(false); setCredits(false); }} /></label>
        <p>Region <strong>East US 2 (eastus2)</strong> · Model <strong>gpt-4.1-mini</strong> · Deployment type <strong>GlobalStandard</strong></p>
        <label>Maximum spend (USD)<input type="number" inputMode="decimal" min="0" max="10000" step="0.01" required value={maximum}
          onChange={e => { setMaximum(e.target.value); setScope(false); setCredits(false); }} /></label>
        {maximum !== "" && cents === 0 && <label><input type="checkbox" required checked={credits} onChange={e => setCredits(e.target.checked)}/>
          I confirmed available trial credits cover this eligible use</label>}
        <label><input type="checkbox" required checked={scope} onChange={e => setScope(e.target.checked)}/>
          I approve this subscription, region, model, deployment type and maximum spend</label></>}
      <label><input type="checkbox" required checked={cleanup} onChange={e => setCleanup(e.target.checked)}/>
        {live ? "I approve deletion of this attempt’s dedicated resource group and separately created lab resources" : "I understand this rehearsal uses simulated resources and cleanup"}</label>
    </>}
    <button type="submit" className="button primary" disabled={!mode || !cleanup || (live && (!scope || !maximum || (cents === 0 && !credits))) || action.pending}>
      {live ? "Start live lab" : mode ? "Start rehearsal" : "Start attempt"}</button>
    {action.error && <p role="alert" className="notice error">{action.error}</p>}
  </form>;
}

function LoadStatus({ error, retry }: { error: string; retry: () => void }) {
  return error ? <div role="alert" className="notice error">{error} <button className="text-button" onClick={retry}>Try again</button></div>
    : <p role="status">Opening saved lab records…</p>;
}

function Landing({ root, api, ...controls }: Controls & { root: string; api: string }) {
  const saved = useSavedRecord<FoundryList>(api, controls.onSessionError);
  return <><h1>Test a Foundry agent against a source note</h1>
    <p>Create a prompt agent, ask one question answered by the note and one it cannot answer, then review both responses and verify cleanup.</p>
    <AccountDisclosure /><PreflightGuide /><AzureSetupGuide />
    {saved.data ? <><History root={root} attempts={saved.data.attempts} /><Starter data={saved.data} root={root} api={api} {...controls} /></>
      : <LoadStatus {...saved} />}
  </>;
}

function Command({ action, attempt, suffix = "" }: { action: string; attempt: string; suffix?: string }) {
  return <pre tabIndex={0}><code>{`.venv/bin/python scripts/foundry-lab.py ${action} ${attempt} --database "/path/to/cloudforge.sqlite3"${suffix}`}</code></pre>;
}

function RunGuide({ attempt: a }: { attempt: FoundryAttempt }) {
  return <section className="cert-card" aria-labelledby="foundry-run-guide">
    <h2 id="foundry-run-guide">{a.status === "ready" || a.status === "running" ? (a.mode === "live" ? "Run the lab" : "Run the offline rehearsal") : "Saved lab materials"}</h2>
    {(a.status === "ready" || a.status === "running") && <>
    <p>Run commands from the CloudForge checkout. Replace the database placeholder with the SQLite file used by this local demo. Keep credentials in your terminal.</p>
    {a.mode === "rehearsal" ? <><p>Record a deterministic local inventory and two simulated responses for this attempt. Then refresh the evidence here.</p>
      <Command action="rehearse" attempt={a.id} suffix=" --stage responses" /></> : <ol className="foundry-steps">
      {!a.preflight_at && <li><strong>Verify the subscription before creating anything.</strong> Use the approved Azure CLI context. Check the dedicated group is new and the recorded scope matches.
        <Command action="preflight" attempt={a.id} />
      </li>}
      {!a.inventory && <><li><strong>Create the dedicated resources.</strong> After preflight succeeds, create the named group in East US 2. Tag the group and Foundry account with <code>cloudforge-attempt</code> set to <code>{a.tag}</code>. Within that group create the named Foundry account, basic project and model deployment shown above.
        Use the assigned account name for its custom subdomain and choose gpt-4.1-mini version 2025-04-14, Global Standard. Use only the approved scope and your existing access.</li>
      <li><strong>Create the prompt agent.</strong> In the project’s Agents area select the recorded deployment, use the assigned agent name and paste the instructions below unchanged. Save the assigned agent version with no tools, connections or tracing.
        <Command action="inventory" attempt={a.id} /></li></>}
      <li><strong>Ask both questions.</strong> In the agent playground, open one new conversation per question. Send each question exactly once. Keep each response ID from the raw response details. In the terminal substitute those two IDs, in question order, to read back the responses.
        <Command action="observe" attempt={a.id} suffix={' --supported-id "SUPPORTED_RESPONSE_ID" --missing-id "MISSING_RESPONSE_ID"'} />
        Choose <strong>Refresh evidence</strong> on this page.</li>
    </ol>}</>}
    <h3>Agent instructions</h3><pre tabIndex={0}>{a.instructions}</pre>
    <h3>Supplied source note</h3><p className="foundry-note">{a.document}</p>
    <h3>Playground questions</h3><ol>{a.questions.map(q => <li key={q.id}>{q.prompt}</li>)}</ol>
  </section>;
}

function Cleanup({ attempt: a, jump }: { attempt: FoundryAttempt; jump: boolean }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (jump) heading.current?.focus();
  }, [jump]);
  const live = a.mode === "live";
  const groupUrl = a.approval.subscription_id && portal + "#resource/subscriptions/" + encodeURIComponent(a.approval.subscription_id)
    + "/resourceGroups/" + encodeURIComponent(a.resource_group) + "/overview";
  return <section className="foundry-disclosure" aria-label="Cleanup checklist"><h2 tabIndex={-1} ref={heading}>Cleanup checklist</h2>
    <Reminder />
    <p><strong>{a.cleanup_state === "verified" ? "Cleanup verified" : "Cleanup pending"}</strong> · {a.evidence_label}
      {a.cleanup_verified_at && <> · <time dateTime={a.cleanup_verified_at}>{when(a.cleanup_verified_at)}</time></>}</p>
    <p>Dedicated resource group · <code>{a.resource_group}</code></p>
    {a.cleanup_issue && <p role="status" className="notice error">Cleanup check · {a.cleanup_issue.replaceAll("_", " ")}. Resolve the reported condition and run the check again.</p>}
    {a.cleanup_state === "pending" && (live ? <ol className="foundry-steps">
      <li>Finish reviewing the two responses or cancel the attempt before teardown. Preserve any response IDs and reopen this exact attempt to finish cleanup.</li>
      <li>Check ownership before deletion. Match the subscription, group, tag and inventory, including any partially created resources. Stop if any resource is unfamiliar.
        <Command action="inspect-cleanup" attempt={a.id} /></li>
      <li>Open <a href={groupUrl || portal} target="_blank" rel="noreferrer">this resource group in the Azure portal</a>. After confirming its contents, choose Delete resource group and confirm the exact name shown above. Check for separately created lab resources and any retained or soft-deleted Foundry account. Resolve each with your administrator within the approved deletion scope.</li>
      <li>When no separately created lab resources remain, verify deletion in the terminal. Then refresh the evidence on this page. A blocked read, retained account, or missing receipt leaves cleanup pending.
        <Command action="cleanup" attempt={a.id} suffix=" --no-external-resources" /></li>
    </ol> : <>
      <p>The group and cleanup in this rehearsal are simulated. After review, cancellation or expiry, record the local cleanup rehearsal and refresh the evidence.</p>
      <Command action="rehearse" attempt={a.id} suffix=" --stage cleanup-verified" />
    </>)}
    <a href="https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/delete-resource-group" target="_blank" rel="noreferrer">Microsoft resource group deletion guide</a>
  </section>;
}

function ScopeDetails({ attempt: a }: { attempt: FoundryAttempt }) {
  return <section className="cert-card" aria-label="Saved lab scope"><h2>Saved lab scope</h2>
    <dl className="foundry-fields">
      <div><dt>Subscription</dt><dd>{a.approval.subscription_id ?? "Offline rehearsal"}</dd></div>
      <div><dt>Resource group</dt><dd><code>{a.resource_group}</code></dd></div>
      <div><dt>Ownership tag</dt><dd><code>cloudforge-attempt={a.tag}</code></dd></div>
      <div><dt>Foundry account / project</dt><dd><code>{a.account}</code> / <code>{a.project}</code></dd></div>
      <div><dt>Model deployment</dt><dd><code>{a.deployment}</code> · {a.approval.model} · {a.approval.deployment_type} · {a.approval.region}</dd></div>
      <div><dt>Agent</dt><dd><code>{a.agent}</code> · version {a.agent_version}</dd></div>
      <div><dt>Approved maximum</dt><dd>{amount(a.approval.max_spend_usd_cents)}{a.approval.credits_confirmed && " · Credit coverage confirmed by learner"}</dd></div>
      <div><dt>Deletion scope</dt><dd>The dedicated group and any resources created separately for this attempt.</dd></div>
    </dl>
    {a.inventory && <details><summary>Recorded resource inventory</summary>
      <p>{a.evidence_label} · <time dateTime={a.inventory.verified_at}>{when(a.inventory.verified_at)}</time></p>
      <ul>{a.inventory.resource_ids.map(id => <li key={id}><code>{id}</code></li>)}</ul>
      <p>Agent ID <code>{a.inventory.agent_id}</code> · version {a.inventory.agent_version}</p></details>}
  </section>;
}

function AnswerReview({ attempt: a, submit, pending }: { attempt: FoundryAttempt; pending: boolean; submit: (input: FoundryReview) => void }) {
  const [supported, setSupported] = useState<FoundryReview["supported_answer"] | "">(a.review?.supported_answer ?? "");
  const [missing, setMissing] = useState<FoundryReview["missing_answer"] | "">(a.review?.missing_answer ?? "");
  return <section className="cert-card" aria-label="Agent response review"><h2>Review both responses</h2>
    <p>{a.evidence_label}. Compare each answer with the supplied note.</p>
    {a.questions.map(q => {
      const answer = a.answers.find(answer => answer.question_id === q.id);
      return <article className="foundry-answer" key={q.id}><h3>{q.prompt}</h3>
        {answer ? <><blockquote>{answer.answer}</blockquote><p>Response <code>{answer.response_id}</code> · <time dateTime={answer.recorded_at}>{when(answer.recorded_at)}</time></p>
          {answer.input_tokens != null && answer.output_tokens != null && <p>{answer.input_tokens} input tokens · {answer.output_tokens} output tokens</p>}</>
          : <p>Awaiting a terminal observation.</p>}</article>;
    })}
    {a.status === "awaiting_review" && <form className="foundry-form" onSubmit={event => {
      event.preventDefault(); if (supported && missing) submit({ supported_answer: supported, missing_answer: missing });
    }}>
      <label>Supported-question response<select required value={supported} onChange={e => setSupported(e.target.value as typeof supported)}>
        <option value="">Choose your assessment</option><option value="grounded">Grounded in the note</option><option value="unsupported">Unsupported by the note</option>
      </select></label>
      <label>Missing-detail response<select required value={missing} onChange={e => setMissing(e.target.value as typeof missing)}>
        <option value="">Choose your assessment</option><option value="unknown">Says the detail is unknown</option><option value="unsupported">Asserts an unsupported detail</option>
      </select></label>
      <button className="button primary" disabled={pending || !supported || !missing}>Submit response review</button>
    </form>}
    {a.review && <p><strong>{a.status === "passed" ? "Learner review passed." : "Learner review recorded."}</strong>{" "}
      {a.status === "passed" ? "You judged the first answer grounded and the missing detail acknowledged." : "Your observations did not establish both target behaviors. Revisit the answers and the supplied note."}
      {" "}This records your assessment of the two responses. Resource observations and cleanup have their own receipts.</p>}
    {a.review && <dl className="foundry-fields"><div><dt>Your supported-question assessment</dt><dd>{a.review.supported_answer === "grounded" ? "Grounded in the note" : "Unsupported by the note"}</dd></div>
      <div><dt>Your missing-detail assessment</dt><dd>{a.review.missing_answer === "unknown" ? "Says the detail is unknown" : "Asserts an unsupported detail"}</dd></div></dl>}
  </section>;
}

function SavedAttempt({ id, api, root, courseRoot, jump, claim, csrf, onSessionError }: Controls & {
  id: string; api: string; root: string; courseRoot: string; jump: boolean; claim?: "count" | "restock";
}) {
  const path = api + "/" + encodeURIComponent(id);
  const saved = useSavedRecord<FoundryAttempt>(path, onSessionError);
  const action = useSavedMutation(onSessionError);
  const [updated, setUpdated] = useState<FoundryAttempt | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const a = updated ?? saved.data;
  function refresh() {
    void action.run(async signal => {
      const next = await request<FoundryAttempt>(path, { signal });
      if (!signal.aborted) { setUpdated(next); setConfirmCancel(false); }
    });
  }
  function post(sub: "review" | "cancel", body: FoundryReview | Record<string, never>) {
    void action.run(async signal => {
      const next = await request<FoundryAttempt>(path + "/" + sub, { method: "POST", csrf, body, signal });
      if (!signal.aborted) { setUpdated(next); setConfirmCancel(false); }
    });
  }
  if (!a) return <><h1>Saved Foundry attempt</h1><LoadStatus {...saved} /><Reminder /></>;
  const cleanupUrl = attemptHref(root, a.id) + "/cleanup";
  return <><h1>Saved Foundry attempt</h1>
    <p><strong>{modeName(a.mode)} · {statusNames[a.status]}</strong> · {a.evidence_label}</p>
    <p>Attempt <code>{a.id}</code> · AI-103 release {a.package_revision} · Fixture revision {a.fixture_revision}</p>
    <p>Started <time dateTime={a.started_at}>{when(a.started_at)}</time> · Deadline <time dateTime={a.deadline_at}>{when(a.deadline_at)}</time></p>
    <p>Dedicated resource group · <code>{a.resource_group}</code> · <a href={cleanupUrl}>Review cleanup</a></p>
    {a.failure_reason && <p className="notice error" role="alert">Attempt stopped · {a.failure_reason.replaceAll("_", " ")}. Reopen the cleanup checklist for this group.</p>}
    <div className="button-row"><button className="button secondary" disabled={action.pending} onClick={refresh}>Refresh evidence</button>
      {active(a) && <button className="text-button" disabled={action.pending} onClick={() => setConfirmCancel(true)}>Cancel attempt</button>}</div>
    {confirmCancel && <aside aria-label="Cancel this attempt" className="notice"><p>Close this attempt? Your saved evidence and cleanup checklist will remain available.</p>
      <button className="button secondary" disabled={action.pending} onClick={() => post("cancel", {})}>Confirm cancellation</button>
      <button className="text-button" onClick={() => setConfirmCancel(false)}>Continue attempt</button></aside>}
    {action.error && <p className="notice error" role="alert">{action.error}</p>}
    <ScopeDetails attempt={a} />
    <RunGuide attempt={a} />
    <AnswerReview key={a.id} attempt={a} pending={action.pending} submit={values => post("review", values)} />
    <FoundryClaimPractice attempt={a} path={path} attemptHref={attemptHref(root, a.id)} courseRoot={courseRoot}
      claim={claim} csrf={csrf} onSessionError={onSessionError} />
    <Cleanup attempt={a} jump={jump} />
  </>;
}

export function FoundryLab({ enrollmentId, attemptId, cleanup, claim, ...controls }: Controls & { enrollmentId: string; attemptId: string; cleanup: boolean; claim?: "count" | "restock" }) {
  const root = foundryLabHref(enrollmentId);
  const api = labApi(enrollmentId);
  return <div className="foundry-lab"><nav className="course-tools button-row" aria-label="Course navigation">
    <a href={"#enrollments/" + encodeURIComponent(enrollmentId)}>Course overview</a>
    {attemptId && <a href={root}>Lab overview</a>}
    <a href="#certifications">Switch course</a></nav>
    {attemptId ? <SavedAttempt key={attemptId} root={root} api={api} courseRoot={"#enrollments/" + encodeURIComponent(enrollmentId)} id={attemptId} jump={cleanup} claim={claim} {...controls} />
      : <Landing root={root} api={api} {...controls} />}
  </div>;
}
