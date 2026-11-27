import type { CertificationCard } from "./types";

// Display metadata only. This module cannot publish, activate or enroll a course.
// Names and sources reviewed 2026-11-26; see docs/CERTIFICATION_LIBRARY.md.
export type CourseIcon = "kubernetes" | "ai" | "devops" | "cloud" | "terraform" | "security" | "book";
export type LabRequirements = { summary: string[]; coursework: string; practical: string; gpu: string };
export type PlannedCourse = {
  vendor: string; certification: string; title: string; exam: string; icon: CourseIcon; source: string;
};

export const providers: Record<string, string> = {
  cncf: "CNCF", microsoft: "Microsoft", aws: "Amazon Web Services", hashicorp: "HashiCorp",
};

export const plannedCourses: readonly PlannedCourse[] = [
  { vendor: "microsoft", certification: "az-401", title: "Microsoft Certified: Agentic DevOps Engineer Expert (beta)",
    exam: "AZ-401", icon: "devops", source: "https://learn.microsoft.com/en-us/credentials/certifications/agentic-devops-engineer-expert/" },
  { vendor: "aws", certification: "saa-c03", title: "AWS Certified Solutions Architect – Associate",
    exam: "SAA-C03", icon: "cloud", source: "https://docs.aws.amazon.com/aws-certification/latest/solutions-architect-associate-03.html" },
  { vendor: "hashicorp", certification: "terraform-associate", title: "HashiCorp Certified: Terraform Associate (004)",
    exam: "004", icon: "terraform", source: "https://docs.hashicorp.com/certifications/terraform-associate" },
  { vendor: "cncf", certification: "cks", title: "Certified Kubernetes Security Specialist",
    exam: "CKS", icon: "security", source: "https://training.linuxfoundation.org/certification/certified-kubernetes-security-specialist/" },
];

export const unspecifiedLabs: LabRequirements = {
  summary: ["Lab requirements not specified"],
  coursework: "Requirements have not been specified for this course release.",
  practical: "Practical environment requirements have not been specified.",
  gpu: "GPU requirements are not specified.",
};

export function providerName(vendor: string): string {
  return Object.hasOwn(providers, vendor) ? providers[vendor] : vendor;
}

export function coursePresentation(course: CertificationCard): { exam: string; icon: CourseIcon; labs: LabRequirements } {
  const revision = course.enrolled_revision ?? course.package_revision;
  // Bind environment claims to the editions/releases actually reviewed locally.
  if (course.vendor_id === "cncf" && course.certification_id === "cka" && course.exam_version === "v1.37"
    && [1, 2, 3, 4].includes(revision)) {
    return { exam: "CKA", icon: "kubernetes", labs: {
      summary: ["Local coursework", "Kubernetes practicals"],
      coursework: "Lessons and knowledge practice run locally on your CPU.",
      practical: "Live practicals require a separately approved disposable Kubernetes cluster and the terminal verifier. Static exercises do not require a live cluster.",
      gpu: "No GPU is required for the reviewed coursework or Kubernetes labs.",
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
    } };
  }
  return { exam: course.certification_id.toUpperCase(), icon: "book", labs: unspecifiedLabs };
}

export function remainingPlanned(courses: CertificationCard[]): readonly PlannedCourse[] {
  return plannedCourses.filter(planned => !courses.some(course =>
    course.vendor_id === planned.vendor && course.certification_id === planned.certification));
}

export function matchesSearch(query: string, fields: string[]): boolean {
  const normalize = (value: string) => value.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const text = fields.map(normalize).join(" ");
  return query.trim().split(/\s+/).every(word => text.includes(normalize(word)));
}
