import type { CertificationCard } from "./types";

// Display metadata only. This module cannot publish, activate or enroll a course.
// Names and sources reviewed 2026-11-26; see docs/CERTIFICATION_LIBRARY.md.
export type CourseIcon = "kubernetes" | "ai" | "devops" | "cloud" | "terraform" | "security" | "book";
export type SetupGuide = {
  terraformPractice?: boolean;
  preparation: { label: string; detail: string }[];
  steps: string[];
  evidence: string;
  runbooks: { label: string; href: string }[];
};
export type LabRequirements = { summary: string[]; coursework: string; practical: string; gpu: string; setup?: SetupGuide };
export type LibraryPlaceholder = {
  vendor: string; certification: string; title: string; exam: string; icon: CourseIcon; source: string; activationGuide?: string;
};

export const providers: Record<string, string> = {
  cncf: "CNCF", microsoft: "Microsoft", aws: "Amazon Web Services", hashicorp: "HashiCorp",
};

export const coursePlaceholders: readonly LibraryPlaceholder[] = [
  { vendor: "microsoft", certification: "az-401", title: "Microsoft Certified: Agentic DevOps Engineer Expert (beta)",
    exam: "AZ-401", icon: "devops", source: "https://learn.microsoft.com/en-us/credentials/certifications/agentic-devops-engineer-expert/" },
  { vendor: "aws", certification: "saa-c03", title: "AWS Certified Solutions Architect – Associate",
    exam: "SAA-C03", icon: "cloud", source: "https://docs.aws.amazon.com/aws-certification/latest/solutions-architect-associate-03.html" },
  { vendor: "hashicorp", certification: "terraform-associate", title: "HashiCorp Certified: Terraform Associate (004)",
    exam: "004", icon: "terraform", activationGuide: "https://github.com/SillyRbbit/cloudforge-ai/blob/d78c7991c693aaeb715bb677f234f5873bdfe22b/docs/TERRAFORM_COURSE.md", source: "https://docs.hashicorp.com/certifications/terraform-associate" },
  { vendor: "cncf", certification: "cks", title: "Certified Kubernetes Security Specialist",
    exam: "CKS", icon: "security", source: "https://training.linuxfoundation.org/certification/certified-kubernetes-security-specialist/" },
];

export const unspecifiedLabs: LabRequirements = {
  summary: ["Lab requirements not specified"],
  coursework: "Requirements have not been specified for this course release.",
  practical: "Practical environment requirements have not been specified.",
  gpu: "GPU requirements are not specified.",
};

// Pin the reviewed runbooks rather than silently changing instructions with main.
const reviewedRunbooks = "https://github.com/SillyRbbit/cloudforge-ai/blob/8005482b61ca2e6d68655ec7b3ea96b0d99a6696/";
const runbook = (label: string, path: string) => ({ label, href: reviewedRunbooks + path });

const ckaSetup: SetupGuide = {
  preparation: [
    { label: "I have the clients for my chosen local exercises.",
      detail: "Browser lessons and static checks need no cluster. The optional command-line exercises use kubectl with Kustomize support; chart rendering also uses Helm." },
    { label: "I have separate approval for the disposable cluster and chosen live lab.",
      detail: "The operator keeps the dedicated kubeconfig, approved target identities and local learner database in the terminal profile. Do not enter credentials here." },
    { label: "I have reviewed the live prerequisites with the operator.",
      detail: "Service repair needs Ready Linux nodes, the pinned image, working DNS, NetworkPolicy enforcement and the witness workload. Storage and timed labs additionally require the approved StorageClass and supported local-path backing." },
    { label: "I have reviewed cleanup for the chosen lab.",
      detail: "Confirm ownership before removing resources. Service cleanup retains the run namespace; storage cleanup also checks the recorded reclaim behavior." },
  ],
  steps: [
    "Begin with lessons, knowledge practice and static manifest checks locally. The optional client exercises use the supplied credential-free kubeconfig and render files without creating cluster objects.",
    "For live practice, read the chosen lab's operator prerequisites and obtain approval for its exact disposable target. Use the existing run page only when you choose to start or resume that lab.",
    "Use the commands shown on your own run page in the approved terminal. Preparation can create a namespace; preflight then checks the target and prerequisites. These are separate operator actions, not actions performed by this guide.",
    "Inspect each recorded observation and complete the lab's cleanup checks. A local render or static grade does not demonstrate live traffic, storage persistence or cleanup.",
  ],
  evidence: "The existing terminal verifier records observations on the exact lab run. Open that run's History to inspect its target, stage, outcome and cleanup. A blocked preflight is not a verified environment; a successful preflight is not a completed practical.",
  runbooks: [
    runbook("Local client exercises", "labs/cka-local/README.md"),
    runbook("Service lab prerequisites and preflight", "labs/cka-local/runtime/README.md#configure-the-operator-terminal-once"),
    runbook("Storage lab prerequisites", "labs/cka-local/storage/README.md#operator-prerequisites"),
    runbook("Timed practical setup", "labs/cka-local/practical/README.md"),
  ],
};

const aiPilotSetup: SetupGuide = {
  preparation: [
    { label: "I can open CloudForge locally and sign in.",
      detail: "The pilot's supplied scenarios and knowledge practice run in the local app." },
    { label: "I understand what the pilot measures.",
      detail: "Answers concern supplied scenarios. They do not verify an Azure deployment or a practical environment." },
  ],
  steps: [
    "Use the course overview to choose a lesson or resume saved practice when ready. Reading this guide starts no activity.",
    "No Azure subscription or separately rented GPU is needed for these local exercises. Live Azure lab requirements are not specified for this pilot release.",
    "A newer release's optional Foundry lab is described only after an explicit release upgrade. Your enrolled release and its existing results remain unchanged until you choose that action.",
  ],
  evidence: "Saved knowledge scores belong to their original local scenarios. They do not establish cloud access or live lab readiness. This pilot guide has no environment verification result.",
  runbooks: [runbook("AI-103 pilot guide", "docs/AI103_PILOT.md")],
};

const aiFoundrySetup: SetupGuide = {
  preparation: [
    { label: "I understand which activities are local or simulated.",
      detail: "Coursework uses local fixtures. The optional offline Foundry rehearsal records simulated responses and simulated cleanup, not Azure observations." },
    { label: "I have confirmed the live subscription, permissions and quota with my operator.",
      detail: "Live practice requires an active Azure subscription, rights for the dedicated resources and verifier reads, and the lab's supported regional model deployment. Check current availability before provisioning." },
    { label: "I have separate approval for the live scope, spending and cleanup.",
      detail: "Agree on the subscription, region, resource group, model and maximum out-of-pocket spend. Check any eligible credits. CloudForge cannot cap the Azure invoice." },
    { label: "I have reviewed the attempt-specific preflight and cleanup instructions.",
      detail: "Keep Azure sign-in in the terminal or portal. Use the assigned names and tags from your own attempt, investigate collisions, and plan to verify cleanup even after failure or expiry." },
  ],
  steps: [
    "Start with local coursework. If you choose the optional Foundry lab, its Offline rehearsal offers a local simulation without an Azure subscription.",
    "For the live option, review the runbook's current availability and pricing sources with your operator, then separately authorize the exact scope. A preparation checkbox here does not authorize a live run.",
    "Only after explicit acceptance of the live lab, use its preflight command in the authenticated terminal before creating resources. It checks the selected subscription and assigned resource names; a failed read or collision must be resolved first.",
    "Follow the existing lab to inspect provider responses. Review cleanup and verify removal of the owned resources separately; expiry, a successful answer or a simulated cleanup does not establish Azure cleanup.",
  ],
  evidence: "The existing Foundry verifier reads provider records and saves observations for the specific live attempt. Inspect that attempt's response and cleanup receipts. Offline rehearsal receipts remain simulation evidence; a pending or failed cleanup remains unresolved.",
  runbooks: [
    runbook("Local AI-103 course guide", "docs/AI103_COURSE.md"),
    runbook("Offline rehearsal", "docs/AI103_FOUNDRY_LAB.md#rehearse-locally"),
    runbook("Azure prerequisites and cost review", "docs/AI103_FOUNDRY_LAB.md#live-prerequisites-and-price"),
    runbook("Live preflight instructions", "docs/AI103_FOUNDRY_LAB.md#create-and-inspect-the-live-agent"),
    runbook("Verify Azure cleanup", "docs/AI103_FOUNDRY_LAB.md#verify-cleanup-and-reopen-the-result"),
  ],
};

const terraformRunbooks = "https://github.com/SillyRbbit/cloudforge-ai/blob/d65f6212a2fa24b35a1d2974f19c14b9828a1407/";
const terraformLabs = terraformRunbooks + "labs/terraform-local/README.md";

const terraformSetup: SetupGuide = {
  terraformPractice: true,
  preparation: [
    { label: "I have a fresh disposable directory for my chosen lab.",
      detail: "Follow the lab guide to copy one exercise and configure the CLI to use only built-in resources." },
    { label: "I have found the cleanup steps for that directory.",
      detail: "Review the destroy plan and check that the state list is empty before removing the exercise files." },
  ],
  steps: [
    "In the lifecycle lab, change the label and apply the in-place update. Then change the generation and inspect the proposed replacement without applying it.",
    "In the module lab, pass a typed object to a local module. Try a replica count of zero to see validation reject the input, then inspect the outputs for valid input.",
    "In the sensitive-display lab, compare ordinary terminal output with JSON output and local state. The terminal hides the fictional token while JSON and state retain its value. Use the supplied fictional token.",
  ],
  evidence: "CloudForge scores assessment answers. CLI observations and cleanup stay in your disposable directory. An imported doctor report shows what the checker observed at the time recorded in the file.",
  runbooks: [
    { label: "Terraform Associate course guide", href: terraformRunbooks + "docs/TERRAFORM_COURSE.md" },
    { label: "Run the local CLI exercises", href: terraformLabs },
    { label: "Clean up each exercise", href: terraformLabs + "#cleanup-for-every-fixture" },
  ],
};

export function providerName(vendor: string): string {
  return Object.hasOwn(providers, vendor) ? providers[vendor] : vendor;
}

export function isTerraformPracticeRelease(course: CertificationCard, revision: number | null) {
  return isTerraformPracticePackage([course.vendor_id, course.certification_id, course.exam_version].join("/"), revision);
}

export function isTerraformPracticePackage(packId: string | null | undefined, revision: number | null | undefined) {
  return packId === "hashicorp/terraform-associate/004" && revision === 1;
}

export function coursePresentation(course: CertificationCard): { exam: string; icon: CourseIcon; labs: LabRequirements } {
  const revision = course.enrolled_revision ?? course.package_revision;
  // Bind environment claims to the editions/releases actually reviewed locally.
  if (course.vendor_id === "cncf" && course.certification_id === "cka" && course.exam_version === "v1.37"
    && [1, 2, 3, 4].includes(revision)) {
    return { exam: "CKA", icon: "kubernetes", labs: {
      summary: ["Local coursework", "Kubernetes practicals"],
      coursework: "Lessons and knowledge practice run locally on your CPU.",
      practical: "Static exercises do not require a live cluster. Optional live practicals require a separately approved disposable Kubernetes cluster and the terminal verifier.",
      gpu: "No GPU is required for the reviewed coursework or Kubernetes labs.",
      setup: revision === 4 ? ckaSetup : undefined,
    } };
  }
  if (course.vendor_id === "microsoft" && course.certification_id === "ai-103" && course.exam_version === "2026-04-16"
    && [1, 2, 3].includes(revision)) {
    return { exam: "AI-103", icon: "ai", labs: {
      summary: revision === 3 ? ["Local coursework", "Optional Azure lab"] : ["Local coursework"],
      coursework: "Lessons and scored knowledge practice use local fixtures. An Azure subscription is not required for this coursework.",
      practical: revision === 3
        ? "The optional live Foundry lab requires an Azure subscription, suitable permissions and quota, and separate approval for its scope, spending and cleanup. An offline rehearsal is also available."
        : "This pilot release contains local practice. Live Azure lab requirements are not specified for this release.",
      gpu: "No rented GPU is required for this reviewed release. Azure model services manage their own compute.",
      setup: revision === 3 ? aiFoundrySetup : aiPilotSetup,
    } };
  }
  if (isTerraformPracticeRelease(course, revision)) {
    return { exam: "Terraform Associate", icon: "terraform", labs: {
      summary: ["Local coursework", "Optional CLI labs"],
      coursework: "You only need the local CloudForge app for lessons and scored assessments. You can start without installing Terraform or creating a cloud account.",
      practical: "Optional terminal labs use Terraform CLI in a fresh disposable directory for each exercise. The exam baseline is Terraform 1.12. These exercises were tested with CLI versions 1.6.6 and 1.12.2.",
      gpu: "No GPU is required for coursework or the local CLI labs.",
      setup: terraformSetup,
    } };
  }
  return { exam: course.certification_id.toUpperCase(), icon: "book", labs: unspecifiedLabs };
}

export function remainingPlaceholders(courses: CertificationCard[]): readonly LibraryPlaceholder[] {
  return coursePlaceholders.filter(planned => !courses.some(course =>
    course.vendor_id === planned.vendor && course.certification_id === planned.certification));
}

export function matchesSearch(query: string, fields: string[]): boolean {
  const normalize = (value: string) => value.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const text = fields.map(normalize).join(" ");
  return query.trim().split(/\s+/).every(word => text.includes(normalize(word)));
}
