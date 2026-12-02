# CloudForge AI

CloudForge AI is a private, local certification training app. Content pack 4 covers the five domains and all 27 objectives in the pinned CNCF curriculum with 24 lessons, 120 practice questions and a separate final assessment. [Course guide and live practical checklist](docs/CKA_COURSE.md)

Open **Objective map → View objective evidence** for Service troubleshooting, NetworkPolicy or persistent storage to compare what you studied with your saved practical findings. [Evidence guide and roadmap](docs/OBJECTIVE_EVIDENCE.md)

Microsoft AI-103 release 3 covers all five domains and 64 skills in the pinned English outline. The ordered local course includes guided scenarios, domain checks, cumulative practice and an integrated capstone. Open the certification catalog to enroll or explicitly upgrade a pilot enrollment. [AI-103 course guide and rollback runbook](docs/AI103_COURSE.md) · [Objective coverage](docs/AI103_COVERAGE.md)

Open **Certification catalog** after sign-in to resume CKA or enroll in another activated course edition. Each enrollment keeps its own study dates, saved answers, server deadline and results. A second browser tab can work in a different course. [Catalog and course switching](docs/COURSE_SWITCHING.md)

The local certification registry supports reviewed releases and exact historical lookup. Run `npm run packages -- list` to inspect the four built-in CKA releases. [Operator guide](docs/CERTIFICATION_REGISTRY.md) · [Multi-certification delivery plan](docs/MULTI_CERTIFICATION.md)

The owner can draft and export the reviewed evidence-reading exercise from a private terminal workspace. [Phase 8 authoring pilot and operator runbook](IMPLEMENTATION_STATUS.md#phase-8-assisted-authoring-pilot)

## Start

Requirements: Node.js 24 or newer, Python 3.12, and npm. The default app does not require Docker, a cloud account, an AI key or an external identity provider.

Run `npm run doctor` for local version, dependency, disk-space, port and database-format observations. It makes no repairs and runs no lab preflights. For machine-readable output use `npm run --silent doctor -- --json`. [Checker scope, statuses and troubleshooting](docs/LOCAL_DOCTOR.md)

From this folder, install dependencies once:

```sh
./scripts/setup.sh
```

CKA is included. To offer all three courses on a fresh local installation, install and activate the reviewed portable releases in the registry the API will use. With the default registry, run:

```sh
mkdir -p -m 700 .data
.venv/bin/python scripts/install-ai103-pilot.py --registry .data/certification-packages.sqlite3 --revision 3
.venv/bin/python scripts/install-terraform-course.py --registry .data/certification-packages.sqlite3 --activate
```

Sign in and open **Certification catalog** to verify CKA release 4, AI-103 release 3 and Terraform Associate 004 release 1. Enrollment and upgrades are explicit learner actions. For the isolated supervised demo, use the [alpha handoff](docs/ALPHA_READINESS.md).

Build and start the private production demo from this checkout. Subsequent starts can use `npm run demo` with the same build. Developers can use `npm run dev` for hot reload.

```sh
CLOUDFORGE_API_URL=http://127.0.0.1:8000 npm run build
npm run demo
```

Open [CloudForge AI](http://127.0.0.1:3000). On the first visit, choose your owner display name, email and password. There is no default account or password, no email is sent, and setup closes after the first owner is created. Later visits use Sign in. Keep your owner password somewhere safe. The beta learner recovery workflow is described below.

The launcher initializes schema version 33 or transactionally upgrades earlier supported versions without deleting existing data, then starts the API on port 8000 and web app on port 3000. Both bind to `127.0.0.1`. Stop both with Ctrl+C. If a port is already occupied, set `CLOUDFORGE_WEB_PORT` / `CLOUDFORGE_API_PORT` before starting. Use the same hostname consistently so your browser uses the same session cookie.

### Invite a second learner locally

From the repository root, select an independent beta database and registry and start the loopback app. Pick free ports if the personal app is running. Use these same settings in the operator terminal.

```sh
export CLOUDFORGE_BETA_INVITES=true
export CLOUDFORGE_DATABASE_URL="sqlite:///$PWD/.data/private-beta/learner.sqlite3"
export CLOUDFORGE_PACKAGE_REGISTRY="$PWD/.data/private-beta/registry.sqlite3"
npm run dev
```

Create the beta installation's owner in the browser. Then issue an invitation from the operator terminal.

```sh
PYTHONPATH=services/api .venv/bin/python -m cloudforge issue-beta-invite
```

Enter the learner’s email at the terminal prompt. Send the code privately to the verified recipient. They choose **Use an invitation** on the sign-in screen, enter that email and the code, choose their own password, and sign in. The code expires after 24 hours. Issuing a fresh code replaces the previous one. To cancel an unclaimed invitation, run `PYTHONPATH=services/api .venv/bin/python -m cloudforge cancel-beta-invite`.

The learner joins with independent CKA records and can enroll in AI-103 and Terraform when those releases are available. Live labs and timed mock reservations are reserved for the operator. Turning off the flag blocks beta sign-in and authenticated requests while it is off. Existing sessions retain their original expiry. Cancel unused codes explicitly before a pause.

### Revoke the beta learner's access

In the operator terminal configured for the beta database, run the following command and enter the invited learner's exact email address. The command works while invitations are disabled.

```sh
PYTHONPATH=services/api .venv/bin/python -m cloudforge revoke-beta-learner
```

Revocation closes all of the learner's sessions, clears outstanding codes, and blocks sign-in after restart. It retains the account, enrollments, drafts, grades, dates, and links. Repeating the command keeps the original revocation timestamp. A browser already showing a page loses access on its next protected request or reload. Reinstatement and independent network access remain future work.

### Recover an active beta learner’s password

Use the same beta-enabled installation settings as for invitations. Verify the learner’s identity through an established channel. Run the following command and enter the learner’s account email when prompted.

```sh
PYTHONPATH=services/api .venv/bin/python -m cloudforge issue-beta-recovery
```

Share the code privately. It expires after 30 minutes and issuing a replacement invalidates the previous code. The learner opens **Use a recovery code** on the sign-in screen, enters their email and code, and sets a new password. Existing learner sessions stay active until a successful reset, which closes them all. The learner signs in with the new password to resume their saved work. Revocation clears any outstanding code and blocks recovery.

A backup reflects passwords, sessions, and pending recovery codes at the time of capture. See [review beta access after restoring a backup](docs/BACKUP_RECOVERY.md#review-beta-access-after-restoring-a-backup) before returning a restored installation to use.

## What works

- Local owner setup, password sign-in and sign-out, Argon2id password hashing, persistent sessions, CSRF/Origin checks and basic login throttling.
- **Open CKA course** brings together the syllabus, saved lesson or quiz, linked practical tasks and final assessment. Start with **Prepare nodes for a kubeadm installation**.
- Self-reported completion and practice progress saved separately for each lesson.
- Five concept-practice questions per lesson, 120 total, with shuffled opaque option IDs, saved answers, refresh/resume, a ten-minute server-owned deadline and explicit submission. You can have one active attempt per lesson.
- Server-only grading keys and final scoring. Wrong/blank answers receive zero; explanations are released after submission or expiry.
- Practice history across all lessons. Reopen a submitted or expired attempt to review its saved answers and explanations. Schedule a ten-minute follow-up for a date you choose in your study plan.
- A dashboard and lesson catalog showing actual completion, attempts and per-lesson best scores.
- A map of all 27 objectives in the pinned CKA curriculum. Each objective shows linked lessons, distinct practice questions, configuration exercises and gaps. Supporting material and personal study activity are shown separately.
- **Open live Kubernetes lab** guides the workload and network repair. The checked-in terminal verifier prepares a fresh namespace for each new run on the approved disposable cluster, resumes unfinished work and saves live observations to the local SQLite demo. [Setup and learner flow](labs/cka-local/runtime/README.md)
- **Predict and check my Kustomize overlay** opens from the cluster-06 objective and its lesson. The server runs the installed kubectl client on the supplied reporting fixture. It saves the prediction, tool versions and render evidence to the owner account. For a client outside PATH, set `CLOUDFORGE_KUBECTL` to its absolute executable path before starting the app.
- A deterministic study plan using your weekly time budget and start date. Adjust dates, skip or restore activities, and explicitly regenerate the schedule when needed. Conflicting edits require a refresh rather than overwriting another saved change.
- SQLite persistence by default, plus a verified PostgreSQL alternative. API contracts generate the frontend's TypeScript response types.

Lesson completion and question scores remain separate from practical evidence. Repeating the same small question bank is useful practice, not fresh evidence that you can pass CKA. Lesson command examples are for study. The overlay exercise runs its own fixed client-side render on the local server.

## Coach my next 15 minutes

The dashboard coach chooses among application configuration (`workloads-02`), NetworkPolicy (`networking-02`) and Service troubleshooting (`troubleshooting-05`). Each objective map entry saves a separate session for its subject. The dashboard and map both return you to your saved activity and offer an explicit switch when another activity takes priority.

A new dashboard session first offers the oldest eligible scheduled review, then looks for an unresolved failed check. If a Service selector includes the worker, for example, the coach cites the score from that check and opens the saved draft. You can inspect the exact result, return to your session, or request one hint for that miss. The case editor and coach share that hint.

After due reviews and failed checks, the coach favors objectives with less independent practice. A first unassisted Service repair, a hinted repair and a repeat pass keep their own labels. Inspecting a snapshot counts as independent investigation. A fresh delayed check gives the coach separate evidence for each of the three objectives. When all other ranking factors tie, the order is configuration, NetworkPolicy, then Service troubleshooting.

A passing quiz can sit alongside an unfinished manifest repair. For example, if your NetworkPolicy permits too many source Pods, the coach opens your saved YAML and offers a hint about the ingress source selector. A requested hint is recorded on your account. The coach distinguishes a first unassisted NetworkPolicy check from a pass after repair and links back to the saved **manifest checked** result. You can switch activities or end the session.

After a successful configuration repair, the coach can offer a separate worker Deployment exercise with a new Secret name, key and environment variable. Use only `cloudforge-demo-only`. The session distinguishes a repair completed with a hint from a first successful check on the unseen variation without a coach hint. A failed first check followed by a successful retry is recorded separately. The 15 minutes are a study budget. You can return to saved work later. All decisions and manifest checks run locally.

After a coached configuration, NetworkPolicy, or Service repair, the coach offers a follow-up in three days. NetworkPolicy and Service offers identify the missed requirement and whether you used a coach hint. Accept the date, choose another, or skip. Accepted reviews appear on the dashboard and study plan. Opening a card returns to that review’s saved work. Dates use the local app server’s calendar.

On the scheduled date, a NetworkPolicy review opens a separate metrics ingress task with different destination and source labels and a different TCP port. A configuration review opens the reporting Deployment task and uses only `cloudforge-demo-only` in saved YAML. A Service review opens a different incident where some requests reach a worker. Inspect its Service, Pod and EndpointSlice snapshots, choose a diagnosis, and repair the YAML. Each review keeps its own draft, first check and repair. After a miss, reopen the draft for one action tied to the failed requirement. A first unassisted delayed pass requires a first-check success on a later day than the original repair, with no prior exposure to the same review task through another invitation. A successful first check on a previously seen task earns practice credit. A Service review records whether you requested a hint after a miss. Inspecting snapshots on your own preserves eligibility for a first unassisted pass.

The dashboard chooses the earliest eligible scheduled date across all three objectives and uses the review ID to break a tie. An objective-map coach considers reviews for its selected objective. The recommendation names the date and original repair evidence.

If you return to unfinished work, you can keep going or switch to the suggested review. To leave a review for another session, defer it for this session. To change when it is due, reschedule it. After a successful check, the coach shows the recorded outcome and recommends the next eligible activity.

## Explain this result

In **Restore endpoints for the inventory Service**, open a saved **manifest checked** result, select a missed requirement, and choose **Explain this result**. The explanation connects the saved finding to a passage from the Kubernetes documentation and suggests one next step. The passages ship with the app and link to the exact upstream lines. When the saved evidence is insufficient, the app says so. Requesting a supported explanation records assistance for the repair.

For a missed selector, choose a question under **Ask about my selector**. You can see which Pods matched, why an intended API Pod was missed, or why the worker was included. The comparison uses the Service YAML and Pod snapshot saved with that check. It shows each relevant Pod’s namespace and compares the submitted selector values with that Pod’s labels. A supported answer counts as assistance.

Choose **Reopen submitted draft** to edit the YAML and diagnosis from that specific check. If you have since saved another draft, you can review the older submission before deciding whether to replace your current work. The original result remains in **Saved checks**.

For the original **Restrict ingress to the API Pods** exercise, open a saved **manifest checked** result with a source or port miss and choose **Show me one connection my policy gets wrong**. The destination and ingress-direction requirements must have passed. The static policy comparison shows one source Pod, destination Pod, protocol and port where the saved YAML differs from the task, or explains why the snapshot cannot demonstrate the miss. Its Kubernetes citation is pinned to the reviewed source. Open the current draft to edit beside the original result. Reopening a saved comparison reads the original evidence.

From a demonstrated comparison, choose **Open current NetworkPolicy draft**, save your edits, and select **Does my draft fix this connection?** The preview shows the expected, original, and draft decisions for that one connection and identifies the saved draft revision tested. After another edit, save and preview again. Choose **Check full manifest** to grade every requirement and record a result.

## My notes

After asking a supported question about a saved inventory Service selector, edit the suggested takeaway and choose **Save to my notes**. The note keeps the Pod comparison and Kubernetes citation from that answer. Open **My notes** to revisit the exact result, change the wording, or delete the note.

When a later inventory Service check has the same selector failure, the coach can offer the most recently saved matching note. You can dismiss the suggestion and continue the current activity. Saving and reading notes leave your grades and assistance history unchanged.

Choose **Practice this note** to try a different Service selector and Pod snapshot based on the original finding. Select all matching Pods, or choose **No Pods match**. You can leave an unfinished prediction and return to the same snapshot. After checking, review the namespaces and labels that explain any missed or extra Pods. The practice result links back to your note and the original manifest result. A correct first prediction on a new fixture, a successful retry and repeat practice have separate outcomes.

**Apply this prediction to my repair** offers one optional next step from a checked prediction. After a miss, reopen the exact Pod comparison. After a correct prediction, open your current Service draft alongside the original selector miss, or revisit the submitted manifest check that demonstrates the selector now works. Saving a draft or getting the prediction right leaves the original manifest grade in place.

## Diagnose the outage

From the dashboard, open **Diagnose the outage** for a 15-minute checkpoint spanning Service troubleshooting and NetworkPolicy. Both cases start with the same reporting-client ticket. Inspect the Service, Pods, EndpointSlice, and NetworkPolicy snapshots, choose a diagnosis and a supporting observation, then edit the resource you think is responsible.

Each check grades the diagnosis, the evidence, and the repair separately. The **manifest checked** grade comes from a local static check against the case. After a miss, the checkpoint recommends one next action. You can request a hint or return later to the saved draft and original result.

From a saved result, choose **Coach my next 15 minutes**. After due reviews, the coach uses the latest checkpoint miss to choose one action. A missed diagnosis opens the EndpointSlice and Pod snapshots together. A missed observation opens its supporting snapshot. Choose **Record inspection** when you have examined a preview. A missed repair opens the current draft beside the feedback from the exact check. You can open the submitted result separately and return to the same coach session.

Starting the checkpoint preserves your current coach activity and scheduled reviews. Completing a case lets you start the next unseen case. Once you have seen both, additional runs count as repeat practice. The 15 minutes are a suggested study budget.

When you repair a checkpoint after a missed check, the result offers a **Diagnose the outage recheck** in three days. Accept the date, choose another, or skip. Scheduled rechecks appear on the dashboard and study plan. The dashboard coach includes them when choosing the oldest due review. Objective-map coaches continue to offer reviews for their own subject.

Opening the delayed exercise assigns a separate, versioned incident. Returning to it reopens the same snapshots and draft. A first unassisted solution requires 3/3 on the first check of a previously unseen variant without a hint. Once both variants have been seen, the next success earns repeat practice credit. The review links to the original miss, original repair and delayed results.

After you complete the recheck, the dashboard coach uses the incident you solved as evidence for its next recommendation. A first unassisted solution can shift your next activity toward a less-practiced objective. The coach distinguishes a hinted repair or repeat pass and links to the saved check. Due reviews and unresolved misses still take priority.

## Configuration exercises

Open **Restrict ingress to the API Pods** from the NetworkPolicy lesson or its objective in the map. Write one NetworkPolicy for the study namespace and save your YAML to your account. Choose **Check manifest** for five requirement-level findings covering resource identity, destination Pods, traffic direction, source Pods and allowed ports.

Open **Configure a Deployment from a ConfigMap** from the application configuration lesson, the Deployments lesson, or objective `workloads-02`. Submit a ConfigMap and a Deployment as two YAML documents separated by `---`, in either order. The checker follows the named container’s environment variable back to the submitted ConfigMap and reports where the namespace, object name, key or reference differs from the task.

Open **Configure a Deployment from a Secret** from the application configuration lesson, the Deployments lesson, or objective `workloads-02`. **Use only the supplied synthetic value `cloudforge-demo-only`. Your drafts and submitted YAML are saved to your account.** Define the exercise value in `stringData` or its standard base64 representation in `data`. The checker follows the target container’s `secretKeyRef` to the submitted Secret. You can submit the Deployment first or second. The objective map lists one directly mapped lesson, five practice questions and two exercises.

Each **manifest checked** result keeps the submitted text, score, feedback and the exercise and grader revisions. Reopen a previous check from the exercise to compare it with your current draft. Each check runs locally against the task’s requirements. No manifest is applied, image fetched, or rollout executed.

## Service troubleshooting case

Open **Restore endpoints for the inventory Service** from **Trace a Kubernetes Service to its Pods** or from `troubleshooting-05` on the objective map. The ticket supplies an empty EndpointSlice, ready API and worker Pods, and the Service manifest. Inspect any snapshots, select a diagnosis and edit the Service selector. The checker compares the selected Pods with the targets in the ticket and checks the Service identity and TCP forwarding.

Each **manifest checked** result records the evidence you inspected and any hints you requested before submission. Inspecting a snapshot is independent work. After a miss, you can request one hint for that check, edit your saved draft and try again. Earlier results reopen with their original snapshot and feedback. All observations and checks run locally.

## Curriculum and content revisions

Pack 4 adds sixteen lessons and eighty questions, revises earlier instruction, and retains earlier releases for saved assessments. Content pack 1 catalogs the six original lessons and 30 questions. Pack 2 adds a NetworkPolicy lesson and five original questions for objective `networking-02`. Pack 3 adds **Supply application configuration using ConfigMaps and Secrets** and five original questions for `workloads-02`. Both worked examples lead to the corresponding graded exercises. Each objective label paraphrases one bullet on page 2 of the [official CNCF CKA v1.37 curriculum](https://github.com/cncf/curriculum/blob/f5ab45e0ed85cb38a23252a71eb05891e513da66/CKA_Curriculum_v1.37.pdf). IDs such as `networking-02` identify that bullet within CloudForge.

The objective map shows whether any lesson or question directly addresses a topic. A linked lesson may teach only part of a broad objective. Foundational material can support another topic without increasing its direct coverage counts. Practice results and self-reported lesson completion remain available separately.

The curriculum revision identifies the CNCF blueprint. The pack revision identifies a CloudForge release of lessons and items against that blueprint. A numbered pack can add content without changing the exam revision. Existing study plans keep their chosen dates and entries. To include the new lessons in a previously generated schedule, use the plan's explicit regeneration control and review the confirmation first.

### Publish a pack locally

Prepare the next numbered pack as a separate JSON file. Reuse an asset ID for the same lesson or question, increment its revision when editing it, and give new assets new IDs. Include the curriculum pin, direct or supporting objective references, sources, and the completed editorial review. A reviewer should check the lesson and each question's options, key and explanation against its sources.

From the repository root, substitute the path to your reviewed candidate below. This command updates the local content registry. Restart the API to serve the newly published revision.

```sh
PYTHONPATH=services/api .venv/bin/python -m cloudforge publish-content /path/to/reviewed-pack.json
npm run content:validate
```

The registry is under `services/api/cloudforge/content_packs/`. Keep the published files and their index together when distributing a release. The grading keys and unreleased explanations belong in the backend package only.

## Study plan behavior

Each regular activity combines a lesson and ten minutes of concept practice. Initial schedules follow the suggested lesson order, use at most one activity per day, and fit the chosen 30–600 minute weekly budget. A week is seven days starting from your chosen plan start date. Time estimates are planning estimates, not measured study time.

A regular activity is complete only after you mark its lesson studied and submit a practice attempt for that lesson. A score of zero still records that you did the activity; an expired attempt alone does not complete it. Completed and skipped activities do not count toward remaining minutes. Manual date edits stay saved even when they create a time-budget or prerequisite warning. Regeneration replaces edited dates and skips only after explicit confirmation; it preserves lessons, answers and scores.

A follow-up review links to the original attempt. You can move, skip, or mark that review complete independently. Each finalized attempt can have one follow-up. A saved review keeps its date when you regenerate the lesson schedule.

### Plan my next 15 minutes

In the dashboard coach, choose **Plan for later** to reserve the suggested activity. Create a study plan first so the coach can use your weekly budget. It checks today and the next six days, starting no earlier than your plan start date. It suggests the first open date with at least 15 minutes left in that plan week. Lessons use their study estimates, quiz reviews take 10 minutes, and delayed coach reviews and planned coach blocks take 15 minutes each. Finished or skipped work frees that capacity.

Pick an available date and accept it, or skip the suggestion. If the week is full, your dates stay as you set them. Open an accepted block from the dashboard or study plan to return to the saved activity and the result behind it. If a newer result changes the coach’s advice, you can keep the booked activity or explicitly switch. A due review keeps its own appointment.

## Data and privacy

The default database is `.data/cloudforge.sqlite3`, ignored by Git. It contains the owner password hash, session records, completions, private attempt snapshots and study plan. Back it up securely before upgrades. The easiest consistent manual copy is made after stopping the app. Do not delete it to restart the server; normal starts preserve it.

The supported version 1 → 2 upgrade adds lesson identity to existing attempts and creates the study-plan table. The version 2 → 3 upgrade adds storage for exercise drafts and checked results. Version 3 → 4 adds owner-scoped coaching sessions. Version 4 → 5 adds delayed exercise reviews. Versions 6 and 7 add Service case progress and outage checkpoint history. Version 8 links outage rechecks to their original and delayed results. Version 9 adds account-saved coach study blocks. Version 10 adds private selector notes and remembers which note suggestions the learner dismissed. Version 11 saves Pod-selection practice, draft predictions and checked results. Version 12 saves NetworkPolicy connection comparisons and their assistance attribution. Version 13 adds course resume positions and immutable final results with saved drafts. Version 14 adds overlay predictions, version 15 adds live lab history, and version 16 adds a private preparation record for each new live run. Version 17 distinguishes Service and storage lab runs and records the identity of storage bound to each run. Version 18 adds separate timed live practical attempts with saved deadlines and requirement-level grades. Version 19 links an exact timed storage miss to its guided storage run when the learner accepts. Version 20 transfers CKA learner records to enrollment scope and binds frozen assessment releases where the saved evidence is complete. [Upgrade and recovery guide](docs/ENROLLMENT_MIGRATION.md). [Optional timed assessment](labs/cka-local/practical/README.md). [Guided storage lab](labs/cka-local/storage/README.md). Old attempts retain their original Service lesson, revision, answers, score and deadline. Migration is repeatable and rejects unknown future schema versions before changing tables. The explicit [backup and recovery tool](docs/BACKUP_RECOVERY.md) preserves the learner database, certification registry and matching committed source in a private bundle, with restoration into a separate destination. Scheduled backups, a general migration framework and cross-database data transfer are future work.

The browser receives an opaque HttpOnly SameSite=Strict cookie. Cookies are not marked Secure for local HTTP; set `CLOUDFORGE_COOKIE_SECURE=true` only when a future HTTPS deployment is configured. This profile is for local use and is not ready for public internet deployment. OIDC, owner password recovery and public registration remain future work. A single invitation-only learner seat is available on an explicitly enabled local beta installation.

The local courses and scoring run without a model provider, analytics service or paid resource. Optional live Kubernetes and Azure Foundry labs use a separately approved target and an operator terminal. The Foundry lab also offers an offline rehearsal. Clicking an official documentation link opens that external website. Next.js telemetry is disabled by the launcher and CI configuration.

## Verify

Validate the published packs and run the backend checks with isolated temporary SQLite files.

```sh
npm run content:validate
npm run test:api
npm run test:content-upgrade
```

Generate contracts, check TypeScript and compile the release build:

```sh
npm run contracts
npm run typecheck
npm run build
```

Install the test browser once if it is not already installed:

```sh
npx playwright install chromium
```

### Isolated browser tests

Run a development-mode selection or build a production frontend and run every browser test. Both commands can run alongside the development server or another test invocation. The full suite includes production-only restart and client-bundle checks.

```sh
npm run test:e2e -- first-slice.spec.ts --grep 'owner creates an account'
npm run test:e2e -- --build
```

The launcher binds two loopback ports and prints their URLs. To request specific ports, set `CLOUDFORGE_TEST_WEB_PORT` and/or `CLOUDFORGE_TEST_API_PORT` to distinct integers from 1025 through 65535. An occupied override fails at bind time. A per-run challenge must pass through the frontend rewrite to the disposable API before Playwright starts. The default startup deadline is 180 seconds, including a fresh build. Set `CLOUDFORGE_TEST_STARTUP_TIMEOUT_MS` to 1–300000 to change it.

Every invocation uses a private SQLite database, writable certification registry, frontend tree and temporary home. The launcher supplies its own child environment. Personal database URLs, registry paths, dotenv files, lab approvals and browser output settings do not carry over. Restart fixtures use the invocation’s frontend and their own disposable accounts and registries.

The launcher prints the path to `work/e2e/run-*/diagnostics`. It contains the server log, bound URLs after readiness, Playwright results and HTML report when produced, and `timings.json`. The timings separate startup (including any build), build time and test execution, excluding teardown. On completion, startup failure, timeout, Ctrl-C or SIGTERM the launcher stops its process groups and removes its runtime data. Diagnostics remain available for inspection. A hard kill or machine shutdown can interrupt cleanup.

On same-repository pull requests, verification and browser shards share the `cloudforge-ci` runner pool with the Mac, the HP Elite Slice, and both Linux VPS runners. GitHub assigns each job to one available matching runner. Fork pull requests use GitHub-hosted Ubuntu 24.04. The final gate for same-repository pull requests uses the dedicated `cloudforge-browser-gate` runner on Hostinger. All jobs on pushes to `main`, including browser smoke, use the `cloudforge-linux` pool.

If a PR needs Linux-only verification and shards, set the repository Actions variable `CLOUDFORGE_LINUX_ONLY_PR` to its decimal PR number before starting fresh full PR CI. The variable selects one same-repository PR at a time. Clear it after that PR finishes with the Linux pool.

The `verify` job checks CI selection rules, content, the API, upgrades, generated contracts and TypeScript. Four `browser shard N/4` jobs each build the production frontend for the disposable API and run one partition of the browser suite with two Playwright workers. All scenarios remain covered, including desktop, emulated mobile and real process restarts. Each shard runs as a separate job with disposable data. The number of online, eligible runners determines how many jobs GitHub can execute at once. A newer commit cancels superseded runs for the same PR; pushes to `main` do not cancel an active run.

The dedicated runner has its own GitHub job slot and shares Hostinger's CPU, RAM, disk and network with the regular Hostinger runner. If Hostinger or the dedicated service is down, the same-repository PR gate waits for the dedicated label. The regular runner on the other VPS can still take verification and shards.

To roll back, restore the browser job's `runs-on: *ci-runner` in a workflow PR and use the usual merge guard. Keep the dedicated service online until jobs that still request `cloudforge-browser-gate` have drained. Then, from `/opt/cloudforge-browser-gate-runner` on Hostinger, run `sudo ./svc.sh stop` and `sudo ./svc.sh uninstall`. Remove the repository registration named `cloudforge-hostinger-browser-gate` in GitHub **Settings → Actions → Runners**. The dedicated account and directory can be retired after the service and registration are gone. The regular Hostinger service uses a different installation directory and service account.

The stable `browser` check reads the current run attempt's jobs and requires every expected shard and its actual test step to have explicitly succeeded on the same checked-out commit. Missing, duplicate, skipped, cancelled and failed shards are rejected. Shards run to completion independently, so one failing shard does not cancel the others.

On a push to `main`, GitHub checks the latest PR run for the exact head of the merged same-repository pull request. Verification, the browser gate and all four shards must have passed in the same attempt. Each successful shard step records the synthetic merge commit checked out for the PR. If that commit's Git tree matches the pushed tree, only one browser smoke job builds the merged app and checks real owner setup, saved progress, sign-out and sign-in. Direct pushes, changed trees and unavailable verification evidence run full verification and all four shards. The post-merge job summary reports the reason.

To see what a PR is waiting for, use an authenticated GitHub CLI with read access to CloudForge. Substitute the PR number, or select a run and attempt for a reproducible report.

```sh
python3 -m scripts.ci_timing --pr 64
```

```sh
python3 -m scripts.ci_timing --run 46046524200 --attempt 1 --json
```

The report uses UTC. **Elapsed** is wall time from workflow creation (attempt 1) or the recorded rerun start to observation or the completed attempt’s last update. Job executions can overlap. **Wait** is inferred from the later of job creation and the last recorded prerequisite completion until dispatch or observation. It includes scheduler delay. GitHub does not identify the cause of each second. The browser gate depends on the selector and the shard matrix or smoke job. Verification is a separate dependency of overall workflow completion.

Missing timings appear as `unknown` (JSON `null`). Partial reruns can omit jobs completed in earlier attempts. Without `--attempt`, a run ID selects the latest attempt. A successful command means the report was retrieved, including for failed runs. Merge authorization still uses the guard below.

To see the other CloudForge jobs that overlapped a PR's wait for a runner, use the contention report.

```sh
python3 -m scripts.ci_contention --pr 94 --compare-pr 86
python3 -m scripts.ci_contention --run 46163136332 --attempt 1 --json
```

`--pr` and `--compare-pr` select the latest CI for each current PR head. Select a historical comparison with `--compare-run ID --compare-attempt N`. A run ID without an attempt selects its latest attempt. The report uses UTC and shows the observation time for active runs.

**Before first job** starts at the workflow's creation or recorded attempt start. **Gaps after first job** count periods with no recorded execution through the last completion or the active observation. **Observed runnable gaps** include the initial gap and count only periods with no job running on the selected attempt and at least one known job past creation and its prerequisites. Those inferred gaps can be shorter than the time before the first job. The gate's dependency phase runs from attempt start until the recorded selector and shard or smoke prerequisites finish. Gate dispatch wait begins when the gate exists and all those prerequisites have finished.

The report reads paginated repository Actions history, including earlier attempts whose recorded times could intersect a gap. It clips competing jobs to the gap and keeps their run and attempt identities. Overlapping job seconds can share the same wall-clock seconds. Uncovered time is unknown. The job records show runner activity, while availability, routing eligibility and queue order may depend on information GitHub does not expose here. Partial reruns can lack prerequisite receipts. A comparison describes two observed workloads and queue conditions.

To see the repository-visible self-hosted runners and active CI runs together:

```sh
python3 -m scripts.runner_queue
python3 -m scripts.runner_queue --json
```

The report uses read-only GitHub CLI access. It joins running jobs to named runners using receipts from each run's observed attempt. The UTC timestamp marks the end of collection. GitHub can assign or finish work between the run, job and runner reads. A busy runner can have work outside the visible CI runs.

For queued jobs, online label matches include busy runners and require every requested label. Runner-group access and dispatch eligibility remain unknown. In JSON, a null runner inventory means availability is unknown. For a queued job, an empty `online_label_matches` array means no observed online self-hosted runner matched; null means the comparison lacked evidence. The browser gate uses the same dependency and inferred wait rules as the timing report. Partial reruns can leave prerequisites unreported. The report supplies neither a queue position nor a predicted start time.

To see merge choices across open PRs targeting `main`, run:

```sh
python3 -m scripts.merge_plan
```

For a hypothetical merge, supply an **open** PR number. Add `--json` to either command for full commit SHAs, run IDs, attempts and effects.

```sh
python3 -m scripts.merge_plan --if-merged 66 --json
```

The planner reads the latest CI run for each PR head. An executing or executed full browser shard step identifies a tested revision. Its two commit parents establish the tested base and PR head. A single shard can establish the base while the rest of CI is pending. Conflicting, missing or inaccessible evidence leaves the base unknown. A queued workflow can already have executed shards.

The default view lists every non-draft choice that passes the existing guard in the snapshot. Each scenario lists other runs whose current-base evidence would become stale and those with an unknown base. An already older base stays older. The report rechecks open PRs and main at the end of collection. Its predictions assume the selected PR lands next.

### Watch one CI result

From the repository root, use authenticated GitHub CLI read access. Set the PR number, full expected PR head, and full expected current main SHA from the release handoff.

```sh
python3 -m scripts.watch_ci --pr "$pr" --head "$head_sha" --base "$base_sha"
```

After the merge, use its exact SHA to watch the push workflow. This continues watching the selected commit if main advances again.

```sh
python3 -m scripts.watch_ci --post-merge "$merge_sha"
```

Use one watcher in the release chat. The command polls inside the terminal every 45 seconds by default and prints one JSON line when it finishes. It includes the observed SHAs and the run ID, URL and attempt when available. A PR watcher checks live main while the run queues and compares the tested parents as soon as a shard records its checkout. It follows the newest run for the exact head. After dispatching a rerun of a failed head, confirm the new attempt is visible before starting the watcher.

| Event | Exit code |
| --- | --- |
| `passed` | 0 |
| `failed` | 1 |
| `head_changed` or `base_changed` | 2 |
| `unavailable` or `timeout` | 3 |
| `interrupted` | 130 |

Use `--poll-seconds` and `--timeout-seconds` to change the interval and two-hour default limit. The watcher retries transient GitHub read errors and reports `unavailable` after three consecutive errors. Its pass is a CI observation. Run the merge guard immediately before any authorized merge.

Before an authorized merge, use the read-only guard with the PR number and its full expected head SHA:

```sh
python3 -m scripts.check_pr_ci <PR> --repo SillyRbbit/cloudforge-ai --head <full-expected-head-SHA>
```

Require exit 0, then use that same SHA with `gh pr merge --match-head-commit`. The guard verifies the latest full workflow and every required job and shard step. It reads the target repository’s live `refs/heads/main` and requires the tested merge’s two parents, in order, to be that commit and the expected PR head. An unreadable ref blocks the merge. If `main` has advanced, the guard prints the tested and current base SHAs. Update the PR branch with the latest `main`, wait for fresh full PR CI, and run the guard against the new full head SHA. Check immediately before merging and repeat if another PR lands in between. A watcher exiting does not prove success. The guard does not merge or change repository settings. GitHub reported branch protection unavailable on this private repository's current plan on November 26, 2026; this procedure cannot prevent a manual bypass.

Reproduce one CI shard or the post-merge smoke check with either command.

```sh
npm run test:e2e -- --build --shard=1/4
npm run test:e2e -- --build --smoke
```

Use shard numbers 1 through 4. File, grep and shard selectors pass through to Playwright. Smoke mode selects the production owner setup and sign-in test and takes no other selectors. The launcher controls report paths and Playwright configuration. To list matching tests without starting services, use `npx playwright test --list`.

For repeated local runs, build a reusable template **once in a dedicated checkout** and keep it stable while copying. Use the template directory as the value of `CLOUDFORGE_TEST_BUILT_WEB_DIR`. The original API marker below identifies a test build. Each launcher copies the build and rebinds its frozen rewrite manifests to its own API. A personal/demo build or incompatible manifest fails validation.

```sh
CLOUDFORGE_API_URL=http://127.0.0.1:8001 npm run build
CLOUDFORGE_TEST_BUILT_WEB_DIR=apps/web npm run test:e2e -- --shard=2/4
```

Run `node --test tests/ci/e2e-isolation.test.mjs` for launcher regressions. With the production template and Chromium installed, `node --test tests/ci/e2e-concurrency.test.mjs` runs two browser invocations, interrupts one and verifies the surviving account, registry and process cleanup.

If a browser step fails or is cancelled, the workflow attempts to retain its Playwright trace, screenshot when available, and server log in separately named shard artifacts for seven days. A hard job timeout can prevent artifact upload. Use **Re-run all jobs** when a fresh complete CI receipt is needed: the gates deliberately do not combine evidence from different attempts.

The optional PostgreSQL backend suite accepts `CLOUDFORGE_TEST_DATABASE_URL` and **resets tables** in that explicitly named disposable database. Its name must begin `cloudforge_test`. Never set that variable to personal application data. `tests/integration/test_postgres.py` uses a separately named `CLOUDFORGE_TEST_POSTGRES_URL` and requires an empty database ending `_test`; it provides an additional concurrency/persistence smoke check.

## Optional local PostgreSQL

SQLite is the simplest default. To use PostgreSQL instead, set your own `CLOUDFORGE_POSTGRES_PASSWORD`, then start the local service:

```sh
docker compose -f infra/postgres.compose.yaml up -d
```

Set `CLOUDFORGE_DATABASE_URL` to a `postgresql+psycopg://` URL for `cloudforge` on `127.0.0.1:54329` and start the app. Use the same password and URL-encode special characters. `.env.example` documents the configuration; it is a reference, not an automatically loaded secrets file. Never commit passwords or database URLs. This selects a different database; it does not migrate existing SQLite progress.

## Repository

```text
apps/web/                 Next.js interface and typed API client
services/api/cloudforge/  FastAPI routes, schemas, persistence and private content
services/api/tests/       Authorization, scoring, persistence and race tests
packages/contracts/      Generated OpenAPI and TypeScript schemas
tests/e2e/               Browser integration tests
tests/integration/       Optional real PostgreSQL check
scripts/                 Setup, launcher, code generation and isolated browser tests
infra/                   Optional local PostgreSQL service
docs/                    API contracts and architecture decisions
```

Backend, frontend and independent browser verification were implemented as parallel workstreams against `docs/API_CONTRACT.md` and the additive `docs/SLICE2_CONTRACT.md`. The coordinator owned dependencies, generated contracts, startup and integration. The full planned platform remains future work: broader reviewed content, an editorial approval interface, OIDC, adaptive planning, grounded AI and separately isolated labs. None is represented by a simulated control in this app.
