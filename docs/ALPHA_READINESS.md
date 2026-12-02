# Personal alpha readiness · November 30, 2026

| Intended use | Decision | Evidence and remaining dependency |
| --- | --- | --- |
| One owner studying locally | **Ready for the sampled personal training journeys.** | The running library exposed all three reviewed releases. Each enrollment reopened its own timed draft after sign-out, service restart and sign-in. A restored copy reopened the original grades. Keep personal data in a durable local checkout. |
| One learner with an operator present | **Ready for supervised testing.** | One Terraform participant reported resuming saved work without help and identified a missed check to review. A second first-time participant should repeat the revised navigation task. |
| Independently used invitation-only beta | **Hold.** | Setup closes after one owner. Separate tester access, revocation, account recovery, an operator support path and observed first-time usability are open gates. |

## Scope and baseline

The validation plan followed library → lesson → explicit assessment → miss → explanation → separate retry → saved work. The highest risks were confusing an unactivated course with future work, losing a draft or deadline across a course switch, and recovering a database without its matching registry and application. The checks used local Chromium, disposable owners, fresh SQLite databases and private registries. PostgreSQL rehearsals used the existing repository helper and disposable local containers.

Main and origin/main matched at `d78c7991c693aaeb715bb677f234f5873bdfe22b`, after the supplied `8b46ad4` baseline. PR #129 had merged. SillyRbbit owned both open PRs inspected. #127 was the separate draft CKA mock with successful and skipped jobs. #130 was the CI watcher with mixed results including failure. Worktree and branch inspection found existing unrelated edits and no identifiable invitation-access branch or open PR. The milestone used its own worktree. The inspected successful main push belongs to the baseline. [Main CI run](https://github.com/SillyRbbit/cloudforge-ai/actions/runs/46360217001)

## What a learner encountered

- **Setup and discovery.** First visit and the CKA footer both claimed hands-on labs were disconnected. The sign-in page now explains local practice and operator approval for live labs. The dashboard points to the CKA course and the certification catalog. The library used to call Terraform a future course when this registry lacked an active release. Its fallback now says **Inactive here**, links to operator activation instructions and retains the lab-requirements disclosure. An actual active card gets its actions and version from the API. The three genuinely future cards retain **Planned**.
- **Startup and recovery.** The README advertised schema 20. The production launcher initialized schema 29. Following the documented production build also rewrote the tracked Next.js declaration from development to production type paths. The backup refused the resulting dirty runtime tree, and the browser rehearsal stopped at bundle integrity. Next.js now owns and regenerates the ignored declaration. Type checking runs `next typegen` first. A production build left runtime Git status clean and the existing backup guard accepted the committed application.
- **Desktop and mobile.** Chromium at 1440 px and 390 px displayed the library without horizontal scrolling. The library heading received focus on entry. The narrow layout placed search and provider filters before the first course. The browser suite exercises keyboard filtering, reset focus, empty results, unavailable editions, edited answers on switch, stale plan removal from another tab and historical links. Whether an unfamiliar learner finds the right action promptly is a supervised task.

## Evidence from the running application

CKA's native registry supplied pack 4 for v1.37. The AI-103 installer checked both reviews and activated release 3 for the 2026-04-16 edition. The Terraform installer checked the reviewed 004 package and explicitly activated release 1. Both portable activations returned generation 1. The signed-in catalog returned the three exact versions and the backup manifest independently recorded all three bound releases.

The following are instructor-run observations on disposable data. For the knowledge sample, only one reviewed item per form was answered. The other responses were deliberately left blank, which explains the low totals. Each correction used a newly started attempt. The published bank, its original rubrics and existing attempts kept their versions.

| Sample | Independent basis for the judgment | What the application did |
| --- | --- | --- |
| CKA · Choose the right cluster and namespace | The lesson's pinned Kubernetes reference defines the fields grouped by a context. Workload objects belong to a different part of the API. | An intentional category error scored 0/5. The separate corrected response scored 1/5. The displayed explanation identified the context fields. Both grades reopened from History. [Pinned Kubernetes source](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/configuration/organize-cluster-access-kubeconfig.md) |
| AI-103 · Evaluate a grounded answer | Applied the retained Microsoft groundedness criterion to the supplied notice. A condition in that notice does not give a time interval. Checked the other options against the same passage. | The deliberate miss scored 0/4. Revisiting the lesson and correcting the sampled item produced 1/4. Its rationale explained the missing evidence. A preliminary navigation rehearsal also left a submitted 0/4 result, included in the recovery comparison. [Microsoft source and review pin](AI103_PILOT.md#scope-and-sources) |
| Terraform · Describe the system before changing it | The pinned introductory text distinguishes declaring intent, planning a change and applying it. The supplied record contained a declaration and no execution record. | The execution claim scored 0/3. A separate attempt recognizing intent scored 1/3. The released feedback called for separate execution evidence. [Reviewed Terraform 1.12 source capture](../packages/certifications/hashicorp/terraform-associate/004/sources/intro.txt) |

The purposeful sample found no incorrect grading or blocking ambiguity. The full-course tests also compare every assigned Terraform question and representative AI-103 forms against stored grading assets. Those comparisons check delivery and consistency. Independent content review in this milestone covered the samples above.

**Practical work and exports**

- CKA's static NetworkPolicy check gave 4/5 when the ingress rule admitted arbitrary sources on the requested port. Adding the same-namespace client selector gave 5/5. The restored copy preserved both result IDs and their original grades. This checked policy structure against the supplied task. A separate local kubectl v1.34.1 client rendered the checked-in Kustomize fixture. [Pinned NetworkPolicy reference](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/services-networking/network-policies.md)
- AI-103 assessed decisions about supplied evidence. A separate planning domain submission qualified for a criterion finding. A real preview and download produced 818 bytes, and the restored application produced byte-identical JSON. The browser suite also exercises incorrect and repaired criterion checks, hints, numbered delayed checks and exact exports. Foundry fixtures and terminal rehearsals carry their own evidence labels.
- Terraform browser exercises presented fictional commit, plan and partial-apply records. Separately, the repository verifier ran 50 actual local CLI commands with Terraform 1.6.6 across lifecycle, typed-module and sensitive-display fixtures. A zero replica count failed validation during planning. Valid plans applied, and cleanup left all three local states empty. The operator CLI run awarded no learner grade. The course pins Terraform 1.12 for study.
- The CKA schedule exported 25 all-day events, including the accepted follow-up. The Terraform schedule exported the one saved date. The static policy results did not qualify for a timed storage miss/resolution export. Tests of the timed export consume explicitly synthetic operator observations.
- No current-session cluster or Azure target was approved. Fresh live cluster admission, traffic, controller reconciliation, storage readback and live cleanup remain unverified here. Paid Azure deployment, a real model response and Azure cleanup also remain unverified. The course guides retain the operator prerequisites and separate historical observations. [CKA practicals](CKA_COURSE.md) · [Foundry operator guide](AI103_FOUNDRY_LAB.md)

## Persistence and compatibility

The retained run created a plan in each course, scheduled a CKA follow-up, started a CKA coach session, and saved one selected answer in a fresh timed form per enrollment. The learner signed out. With both demo processes stopped, the operator created a bundle, verified it, and restored it under a different directory. The archived app ran on its own two ports. Fresh sign-ins to the original restarted website and the restored website both passed the following comparisons.

| Record | Comparison |
| --- | --- |
| Enrollment and release | Signed-in catalog projection, enrollment IDs, versions and resume links matched the pre-backup snapshot. |
| Submitted knowledge results | Seven exact URLs opened and reloaded with their retained explanations. The complete API forms matched, including questions, selections, score, status, revisions and deadlines. Only the response's current server time was excluded. |
| Active assessments | Each course's **Resume course** opened the original attempt and selected answer. The frozen forms and all three absolute deadlines matched. Reloading retained the selection. The clock continued while processes were stopped. |
| Further study and practice | Three plan projections, the active CKA coach session and both static result projections matched. The AI-103 export was regenerated through its saved selection after a fresh login. |
| Separate PostgreSQL configuration | The repository's browser rehearsal restored a real PostgreSQL dump into a new database and reopened its synthetic AI-103 draft and grade. The opt-in database test also compared every table and an exact attempt link across dump/restore. |

The three-course bundle records runtime commit `e438612d3c47f1b0f0f7fb43bd649efde66c11df` and schema 29. Later changes restored the inactive card's disclosure and updated its tests. The final runtime also ran the SQLite and PostgreSQL archived-browser rehearsals. On this Mac the three-course evidence is under `/private/tmp/cloudforge-personal-alpha/.data/` in `observations.json`, `drafts.json`, `prebackup.json`, `export.json`, `verified-bundle/` and `verified-copy/`. These are private, disposable validation artifacts. The participant workspace uses a separate database.

## Verification record

All 269 production browser tests passed in one final run. See [the milestone check inventory](../IMPLEMENTATION_STATUS.md#personal-alpha-validation-and-beta-readiness) for the executed suites and the opt-in PostgreSQL result. Local build, CLI and test logs are under the validation worktree's private `.data/` directory. The full production Playwright report is under `work/e2e/run-Vuz5rA/diagnostics/playwright-report/`. Other runs in the same worktree include an interrupted baseline and intermediate failing runs. The final report identifies the candidate execution.

## Run the supervised demo

Open [the local participant demo](http://127.0.0.1:13463) on this Mac in a fresh browser profile. The production web server binds to port 13463 and its API binds to port 18463 on loopback. First visit offers owner setup. Give each tester a separate disposable installation or fresh database and private browser profile. Temporary worktrees and demo data may be removed by the OS. For ongoing personal training use the durable checkout and startup instructions in the [README](../README.md#start).

To restart the prepared demo after stopping its existing launcher, run the block below. In a fresh checkout, install dependencies with `./scripts/setup.sh` first. The portable installer commands can be rerun against this participant registry. The paths below select the supervised demo explicitly.

```sh
cd /private/tmp/cloudforge-personal-alpha
umask 077
mkdir -p .data/participant
export CLOUDFORGE_DATABASE_URL="sqlite:///$PWD/.data/participant/learner.sqlite3"
export CLOUDFORGE_PACKAGE_REGISTRY="$PWD/.data/participant/registry.sqlite3"
export CLOUDFORGE_WEB_PORT=13463 CLOUDFORGE_API_PORT=18463
.venv/bin/python scripts/install-ai103-pilot.py --registry "$CLOUDFORGE_PACKAGE_REGISTRY" --revision 3
.venv/bin/python scripts/install-terraform-course.py --registry "$CLOUDFORGE_PACKAGE_REGISTRY" --activate
CLOUDFORGE_API_URL=http://127.0.0.1:18463 npm run build
npm run demo
```

For a repeatable synthetic recovery check, run the following from the candidate root. PostgreSQL mode needs the local Docker socket, CLI and cached repository-supported `postgres:16` image. Each rehearsal creates and removes its own learner records.

```sh
.venv/bin/python -m scripts.rehearse_recovery --browser
PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH" .venv/bin/python -m scripts.rehearse_recovery --postgres --browser
```

To back up and restore the participant workspace, first stop its launcher and any terminal or registry writers. Ctrl+C stops a foreground launcher. Use fresh destinations for each run. The restored files are under the new destination's `application/.data/`. [Detailed restore and restart procedure](BACKUP_RECOVERY.md)

```sh
cd /private/tmp/cloudforge-personal-alpha
umask 077
rehearsal_dir=$(mktemp -d "$PWD/.data/participant-recovery.XXXXXX")
.venv/bin/python scripts/backup_recovery.py create "$rehearsal_dir/bundle" \
  --sqlite .data/participant/learner.sqlite3 --registry .data/participant/registry.sqlite3 --writers-stopped
.venv/bin/python scripts/backup_recovery.py verify "$rehearsal_dir/bundle"
.venv/bin/python scripts/backup_recovery.py restore "$rehearsal_dir/bundle" "$rehearsal_dir/restored"
```

## First CKA session

Open **Certification catalog → Certified Kubernetes Administrator → Course overview**. Choose **Open CKA course** in the overview, then **Start course** in the syllabus for **Prepare nodes for a kubeadm installation**. Read the outcome, inspect the proposed nodes and identify a blocker before looking at the worked example. Mark the lesson studied when finished. **Open practice → Start practice** starts the ten-minute clock. Submit, inspect the feedback and use **Review lesson** for a missed concept. Create a study plan and use the saved result to schedule a follow-up. On another visit, try **Restrict ingress to the API Pods** in the syllabus and compare a static result with the earlier knowledge score.

## Supervised usability test · 15–20 minutes

The operator sets up a disposable owner with the participant and then lets them drive. Start the observation at the signed-in dashboard. Avoid naming controls or interpreting a score until the learner has tried. Record the first prompt you had to give and what happened next. Stop for a credential or live-environment boundary. The table records the reported portion of the first Terraform session. Initial discovery, the learner’s interpretation of a specific missed answer, and a completed review-to-retry sequence remain unobserved.

1. “Choose a course you would like to study. Show me where you would start and tell me what the lesson asks you to do.”
2. “Read the worked example. Start its knowledge check, make one choice you think is wrong, and submit. What did the feedback tell you? Where would you go to work on the miss?”
3. “Try the material again. Find the original result. Which attempt are we looking at now?”
4. “Save something for another day. Start another practice, save one answer and note the deadline. Leave for another course, sign out and come back. Find your answer and tell me how much time you have.” Keep the departure short enough for the ten-minute practice window.
5. “Show me your next activity. Which parts of the progress display record reading, a scored answer or practical work? What else would you need to see before claiming you could perform this task on a real system?”
6. “What would bring you back for a second session? What would you change first?”

| Task | First action and hesitation | Exact help needed | Learner's explanation or quoted words | Independent completion |
| --- | --- | --- | --- | --- |
| Choose and start | | | | |
| Interpret a miss and find practice | | | | |
| Distinguish original and retry | | | | |
| Return to saved work and deadline | Saved an answer, switched courses, signed out and returned. First action on return and any hesitation were unreported. | None | “When I came back, the answer and deadline were still there.” | Yes, self-reported |
| Explain evidence and choose next activity | Screenshots show **Saved practice** and **My Terraform study record**, including the study mark and two separate submitted scores (2/3 and 3/3) for the first lesson. | Unreported | “I can see which lessons I marked as studied and how I did on each attempt. I’d open the 1/6 result, review what I missed, and try that check again.” | Interpretation and next step reported. Opening the result and retrying were unobserved. |

Record elapsed time, viewport and course, any apparently lost work, and the learner’s reason to return or stop. A facilitator rescue counts as assisted completion.

**Reason to return.** “I’d come back if I could pick up where I left off, see which topics I struggled with, and retry a check after reviewing what I missed.”

### Returning learner’s mobile navigation check

In Chrome at 390 px, the facilitator asked the learner to use the mobile course menu to find Terraform practice history and return to the starting result. The learner reported tapping Course menu first, choosing History and reopening the 1/6 result. Asked how they recognized it, they said, “I could tell it was the original because it showed Attempt 1.” They reported no hesitation or help after the task prompt.

From the Terraform result, the facilitator asked the learner to switch to AI-103 and find evidence of their work. The learner reported tapping Switch course first and opening AI-103. They explained, “The course menu showed AI-103, so I knew I was in the right place.” They found Criterion evidence there and reported no hesitation or help.

From AI-103, the facilitator asked the learner to switch to CKA and find where the course shows its exam objective coverage. The learner reported tapping Switch course first, opening CKA and selecting Objective map from the course menu. They recognized the destination because it showed the exam objectives and what the course covers. They reported no hesitation or help.

### Reported Terraform continuation obstacle

On November 30, the participant demo showed a submitted 3/3 result for the first knowledge check. The user reported that **Course overview → Resume activity** returned to that result and they could not tell where to go next. The screenshots show the result and overview. The demo still held both submitted results after the repair. How the learner interpreted the feedback and how much help they received remain unrecorded.

The Terraform result and overview now offer the next study-path activity. Continuing opens its lesson or assessment introduction and saves the course position. The next assessment starts only on **Start practice**. While a check is in progress, **Resume activity** still opens that exact attempt. Desktop and emulated mobile browser checks reproduced the 3/3 path and verified the saved result, deadline and resume behavior. The demo was rebuilt and restarted using its participant database.

After reopening the repaired demo in Chrome, the user confirmed that the course was progressing again. The first action, any help needed, and the learner’s interpretation of the next activity were unreported.

For the next tester, start at a submitted first-check result and say, “Show me where you would go next to keep studying.” Record the first action, whether the next activity opens, and any help needed.

## Remaining gates by learner impact

1. **Independent access and recovery.** A second person cannot independently claim a separate account in the personal installation. A forgotten password requires operator attention. Before inviting independent users, define invitation, revocation, isolation, account recovery and a tested support/backup owner.
2. **Comprehension.** One participant distinguished study marks from scored attempts and chose a low-scoring check to review. Ask a second first-time participant to continue from the fixed result and observe how they interpret a specific miss and begin a retry.
3. **Learning continuity.** No blocked sampled journey, incorrect sampled grade, corrupted record or broken resume/restore remained in the bounded checks. Timed practice still expires on wall-clock time. A forgotten save, an inactive release or a wrong database/registry pair can change what a tester sees. Use the explicit local setup above.
4. **Evidence boundaries.** Self-reported reading, scored knowledge, static checks, supplied snapshots, actual local rendering or CLI execution, guided live observations, timed findings and cleanup have different provenance. Exam readiness and current live access require further evidence. A full mock, shared hosting and additional courses are outside this milestone.
