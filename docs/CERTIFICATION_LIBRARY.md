# Certification library

Open **Certification catalog** below **Dashboard** in the signed-in navigation to see the **CloudForge Certification Library**. Search by title, exam code or provider. Search ignores case, accents and punctuation, so `AI103` also matches `AI-103`. Every search word must match. Provider buttons combine with the search; **All providers** removes the provider filter. **Clear search** retains the provider and returns focus to the search field. **Reset search and filters** clears both.

The result count includes the course editions and fallback cards currently displayed. Search, filters and expanded requirements are local presentation state. They issue no mutations and do not enroll, start work, update progress or change an assessment deadline. Returning to the catalog starts with all courses visible.

## Course states and authority

- **Available**: the authenticated catalog API returns an activated edition without an enrollment or availability restriction. **Enroll** uses the existing server-checked release and activation generation.
- **Enrolled**: the API returns this account's enrollment. **Resume course** and **Course overview** keep their original enrollment URLs. Coverage and requirements describe the enrolled release. A newer default appears as the existing explicit **Use release** action; filtering does not upgrade anything.
- **Unavailable**: an activated, unenrolled edition has a server-provided restriction. Its explanation remains visible and enrollment is disabled. An enrolled edition retains its **Enrolled** label and existing resume link while also showing any restriction; upgrading remains disabled.
- **Inactive here** describes Terraform when its course is absent from this registry’s catalog. Only an operator can activate the reviewed release.
- **Planned**: a future CloudForge course, without a published release, enrollment action or delivery date. Official credential links describe the vendor's credential, not a CloudForge course release or credential award.

`GET /v1/certifications`, its authentication, enrollment/upgrade commands and generated contracts are unchanged. No learner database migration is introduced.

The small presentation registry is `apps/web/lib/certification-library.ts`. It supplies provider labels, reviewed lab descriptions and four fallback entries. Active titles, versions, coverage, availability and enrollment always come from the API. Planned metadata is never submitted to enrollment. When an API course has a fallback card's exact vendor/certification identity, that placeholder is omitted, regardless of exam edition. Those intended identities are `microsoft/az-401`, `aws/saa-c03`, `hashicorp/terraform-associate` and `cncf/cks`; reconcile the identity when authoring a future course under a different ID.

Unknown providers retain their server ID. Unknown courses, exam editions and unreviewed releases explicitly show unspecified lab/GPU requirements. No GPU requirement is inferred from an AI-related name.

**View setup guide** expands preparation guidance for CKA release 4, the three reviewed AI-103 releases, and Terraform Associate 004 release 1. Optional checklist entries are self-reported, temporary notes, never verification or execution approval. The guide links to reviewed runbooks and explains where actual tool observations belong. [Setup guidance, release scope and verification boundaries](LAB_SETUP.md)

## Reviewed lab descriptions

The descriptions below concern the current CloudForge materials, not every possible vendor exam preparation activity.

| Scoped releases | Coursework | Practical environment |
| --- | --- | --- |
| `cncf/cka/v1.37`, releases 1–4 | Local lessons and knowledge practice use CPU compute. | Static exercises are separate from live practicals, which require the approved disposable Kubernetes cluster and terminal verifier. No GPU is required. See [CKA guide](CKA_COURSE.md) and [bounded verifier](../labs/cka-local/runtime/README.md). |
| `microsoft/ai-103/2026-04-16`, releases 1–2 | Local supplied scenarios and scored knowledge practice; no Azure subscription needed. | These pilot releases have no specified live Azure requirements. See [pilot guide](AI103_PILOT.md). |
| Same AI-103 edition, release 3 | Local course, assessments and capstone use fixtures; no Azure subscription needed for coursework. | The optional live Foundry lab requires an Azure subscription, permissions/quota and separate scoped approval covering spending and cleanup. An offline rehearsal is available. No separately rented GPU is required. See [course guide](AI103_COURSE.md) and [Foundry lab](AI103_FOUNDRY_LAB.md). |

| `hashicorp/terraform-associate/004`, release 1 | Lessons, supplied examples and scored forms run in the local app. | Optional CLI fixtures run in disposable directories using the built-in provider. [Course and setup guide](TERRAFORM_COURSE.md) |

## Credential metadata for fallback cards

Official sources were checked on **November 26, 2026**. Three future courses display **Planned**. Terraform has a reviewed release. When the API omits that course, its card displays **Inactive here** and links to the operator activation guide. Once activated, the API supplies its release and enrollment state.

| Credential | Exam | Official source |
| --- | --- | --- |
| Microsoft Certified: Agentic DevOps Engineer Expert (beta) | AZ-401 | [Microsoft credential](https://learn.microsoft.com/en-us/credentials/certifications/agentic-devops-engineer-expert/) |
| AWS Certified Solutions Architect – Associate | SAA-C03 | [AWS exam guide](https://docs.aws.amazon.com/aws-certification/latest/solutions-architect-associate-03.html) |
| HashiCorp Certified: Terraform Associate (004) | 004 | [HashiCorp credential](https://docs.hashicorp.com/certifications/terraform-associate) |
| Certified Kubernetes Security Specialist | CKS | [Linux Foundation credential](https://training.linuxfoundation.org/certification/certified-kubernetes-security-specialist/) |

The screenshot's “Azure DevOps Engineer Expert / AZ-401 pathway” mixes credential generations. The planned row uses the verified AZ-401 successor's title and beta designation. The [earlier DevOps Engineer Expert credential](https://learn.microsoft.com/en-us/credentials/certifications/devops-engineer/) lists AZ-400 and a retirement date of February 1, 2027. Recheck official names and availability before publishing any course release.

## Verification

`tests/e2e/certification-library.spec.ts` uses isolated owner databases and registries. It exercises desktop and emulated mobile search/filter combinations, keyboard controls, planned restrictions, live enrollment and release upgrades, saved answers/deadlines, and process restarts. One explicitly synthetic API response checks unavailable/unknown courses and replacement of a planned placeholder; it does not publish those fixtures.

The existing course-switching and supported-claims journeys cover dirty drafts, two-tab isolation, original result links and explicit release changes. [Actual run results and limitations](../IMPLEMENTATION_STATUS.md).
