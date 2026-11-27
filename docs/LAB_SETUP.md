# Lab setup and readiness

Open **Certification catalog → View setup guide** on a reviewed course row. The guide expands in place, leaving the course, enrollment and current activity unchanged. It separates local coursework, practical environments and GPU requirements, then offers preparation notes, steps and links to existing runbooks. **Close setup guide** or Escape closes the panel and returns keyboard focus to its trigger.

## What the guide establishes

For explicit terminal observations of local tools and application prerequisites, run `npm run doctor`. Its [versioned report and limitations](LOCAL_DOCTOR.md) are separate from this browser guide and from live practical verification. It does not update preparation notes or learner evidence.

**Review a local doctor report** lets you select a saved JSON file within an open guide. The file is read only in the browser and discarded when the viewer/guide closes or its course leaves the view. Imported observations are unauthenticated snapshots, not environment verification or course-specific requirements. [Report viewer, validation and clearing](DOCTOR_REPORT_VIEWER.md)

- **Environment not checked by this guide** is always shown. The guide does not inspect installed tools, read credentials, contact a cluster or cloud, or load historical lab observations.
- **My preparation notes** are optional, self-reported checkboxes. Even with every box selected, the count says **reported by you · not verified**. Selecting a box grants no execution permission and establishes no practical result.
- **Where verified results belong** explains the existing verifier's evidence and its limitations. Actual run observations remain on their original run pages. A successful preflight is not a completed practical; rehearsal evidence is simulated; unresolved cleanup stays unresolved.

Notes exist only in the current guide. Closing it, filtering the course out, leaving the catalog, refreshing or changing its selected release clears them. They are not stored in the browser or learner database. No enrollment, lab attempt, assessment, study date, coach session or deadline is created or updated by this view.

## Reviewed scope

| Course edition and enrolled release | Setup guidance |
| --- | --- |
| `cncf/cka/v1.37`, release 4 | Local browser coursework and static checks; optional kubectl/Kustomize and Helm client exercises; separately approved disposable Service, storage and timed practical environments. The existing terminal operator profile, target pins, DNS, policy witness, image availability, storage prerequisites and cleanup remain authoritative. |
| `microsoft/ai-103/2026-04-16`, releases 1–2 | Local pilot preparation. No live Azure setup instructions or Foundry launch action is presented. |
| Same AI-103 edition, release 3 | Local coursework, optional offline Foundry rehearsal, and separately authorized live Azure preparation. Subscription, permissions, model quota/availability, spending scope and cleanup must be reviewed with the operator before provisioning. |
| `hashicorp/terraform-associate/004`, release 1 | Browser lessons and assessments require only the local app. Optional Terraform CLI exercises use a fresh disposable directory per lab. The guide links to the course, exercises and cleanup. |
| Planned courses, unknown editions or unreviewed releases | No setup guide or invented launch action. Existing unspecified lab/GPU requirements remain visible. CKA releases 1–3 retain their previously reviewed short lab descriptions; detailed setup guidance has only been reviewed for release 4. |

Guidance uses `enrolled_revision` when present, otherwise the server's selectable release. Publishing a newer default does not change an older enrollment's instructions. The existing explicit upgrade action determines when the new guide applies.

## Sources and implementation

The existing `apps/web/lib/certification-library.ts` presentation registry now holds the setup metadata alongside its release-scoped lab requirements. The new `lab-readiness.tsx` component reuses those requirements. It does not implement independent course availability, publication or enrollment logic. The shared workspace router, backend and generated contracts are unchanged.

Terraform runbook links pin the merged course commit `d65f6212a2fa24b35a1d2974f19c14b9828a1407`. CKA and AI-103 links pin `8005482b61ca2e6d68655ec7b3ea96b0d99a6696`. Links open in a separate tab. Access to the private repository may be required. Azure pricing, model availability and permission checks must still be reviewed at the sources linked by the runbook before any live execution. The guide makes no fixed-price or quota guarantee.

Reviewed local sources: [CKA course](CKA_COURSE.md), [client exercises](../labs/cka-local/README.md), [Service prerequisites/preflight](../labs/cka-local/runtime/README.md), [storage prerequisites](../labs/cka-local/storage/README.md), [timed practical](../labs/cka-local/practical/README.md), [AI-103 pilot](AI103_PILOT.md), [AI-103 course](AI103_COURSE.md), and [Foundry lab](AI103_FOUNDRY_LAB.md). Terminal boundary review included `scripts/cka-live-lab.py`, `scripts/live_lab_profile.py` and `scripts/foundry-lab.py`; no verifier was executed for this feature.

## Verification

`tests/e2e/lab-readiness.spec.ts` exercises desktop and emulated mobile keyboard controls, disclosure/focus behavior, self-report labels and clearing, pinned runbook paths/headings, both pilot releases and explicit upgrades, planned/unknown/unavailable states, and service restarts. It checks for browser mutations and external requests and compares digests of every learner table before and after browsing, excluding authentication bookkeeping. Unknown and unavailable catalog rows are explicitly synthetic fixtures, never published courses.

The Terraform setup-guide journeys open the real release before and after enrollment on desktop and emulated mobile. Synthetic catalog responses exercise how the card selects guidance when a later revision is offered.

The existing catalog and course-switching journeys cover enrollment, resume, upgrade, dirty drafts and independent tabs. [Actual run results and limitations](../IMPLEMENTATION_STATUS.md).
