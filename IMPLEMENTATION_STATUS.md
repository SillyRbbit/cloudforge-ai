# Repeatable live Service repair lab

**Two consecutive runs passed on the approved disposable K3s cluster.** Open the [private live lab on this Mac](http://127.0.0.1:3014/#live-lab). Select **Start another live lab** and copy the displayed `prepare` command into a fresh terminal in the SSD checkout. Select **Refresh observations**, then follow the preflight and lab steps. For unfinished work, select **Resume live lab**. Sign-in details for this verification account are in its private local file `work/real-lab/verification/login.json`.

Local application and verifier candidate `c889ed1c857713bdd2e7f29c3dbc4bfc68ca255d` on `feature/repeatable-live-lab`, based on merged PR #25 at `8fa74e997ddb5609a4ca1487342e0f268a37cb6c`. One existing node, context `k3d-cloudforge-cka`, API `https://127.0.0.1:16443`, cluster UID `3262c42b-d408-4a44-8eb6-6f59832b4dfd`, fixture revision 1. All setup, exercise and cleanup commands for the new runs went through the checked-in terminal verifier. The only additional write in the ownership test was the independently created and removed QA ConfigMap described below.

| New run | Namespace UID | Observed endpoint sequence | Saved cleanup |
| --- | --- | --- | --- |
| [First run](http://127.0.0.1:3014/#live-lab/c7e22dd0-82c9-4b8c-86c9-aee626398cb5) | `bb91aebe-d927-4e5b-aec6-1b376e168fdc` | 2 → 0 → 2. Both original `report-api-6ff78f95c4` Pods returned. | [0 remaining lab objects](http://127.0.0.1:3014/#live-lab/c7e22dd0-82c9-4b8c-86c9-aee626398cb5/7cc3a24f-e374-415d-b3c0-7951d7699199) |
| [Second run](http://127.0.0.1:3014/#live-lab/5d216fda-aa7d-4ad9-9c83-2786fe267993) | `ce995ccd-de21-4fc3-9851-578274e8c533` | 2 → 0 → 2. Both original `report-api-66947db94d` Pods returned. | [0 remaining lab objects](http://127.0.0.1:3014/#live-lab/5d216fda-aa7d-4ad9-9c83-2786fe267993/20c4f00a-a93c-4270-8f4f-6e0779a8e266) |

- **Traffic and repair.** In both namespaces the client received `summary` while the worker resolved the same Service and was denied. With selector `app=report-old` the two API Pods stayed ready, both endpoints disappeared and the client failed. Following the learner’s saved diagnosis, repair restored both original Pod targets on TCP 8080, successful client access and worker denial.
- **Preparation and refusal.** The server creates one active run per owner and assigns a namespace from that saved run’s UUID. A terminal-only reservation is persisted before namespace creation, then bound to the observed UID. Repeating preparation before preflight on each run retained the original UID. Repeating it after deployment on the first run returned the saved baseline step. A deliberately unfamiliar ConfigMap in that run made preparation stop and identify `configmaps/cf-repeat-qa-unfamiliar`; its UID, the active stage and every saved record remained intact. The test operator then removed only its own probe with UID and resource-version preconditions. The learner continued the same run.
- **Cleanup and witness.** Each cleanup removed six owned fixture objects and their controller-created workloads and endpoints. Both run namespaces are retained. An independent inventory found only the default ServiceAccount, root CA ConfigMap and Kubernetes Events. All preexisting namespace UIDs and the witness’s six original objects, Pods, ReplicaSet and EndpointSlice matched before and after. The witness client still received `summary` and its worker remained denied. Starting the next run needs no manual namespace rotation.
- **Private terminal configuration.** The checked-in `scripts/cka-live-lab.py` uses an owner-readable local profile or explicit operator environment. The profile references the dedicated kubeconfig and local account database. The app exposes preparation readiness and namespace identity. The private creation token and cluster credentials stay outside learner projections. A pending legacy run continues with its original namespace and approval; schema 16 adds managed preparation only for new runs. [Operator setup and recovery](labs/cka-local/runtime/README.md)
- **Resume and exact evidence after restart.** During the first run, desktop and emulated mobile resumed the saved run; after an API and web restart the mobile view reopened its baseline step. The second run was started from mobile. After both passed, desktop Chromium (1440 × 900) and Pixel 7 Chromium touch emulation (390 × 844) signed in, opened each run from History, and inspected every event. After restarting both FastAPI and Next.js again, each viewport reopened all 25 exact event URLs and compared the saved payloads and displayed fields: 9 from the original run and 8 from each new run. The three histories remained separate, the landing page offered **Start another live lab**, and no extra run was created. The restarted services remain available on loopback; anonymous history access returned 401.
- **Upgrade and regression.** A schema 15 → 16 rehearsal preserved every row across all 27 preexisting data tables. The personal demo on port 3000 retained its separate database and owner setup. All 532 API tests passed on each of SQLite and disposable PostgreSQL 17. All 28 terminal tests, content validation, the content upgrade check, seven CI-selection tests, contract generation, TypeScript and production builds passed. The full production browser suite passed 100/100 in 3.9 minutes; four focused lab journeys also passed on the verification frontend build. The existing Starlette test-client deprecation warning remains.

---

# First real-cluster CKA Service repair verification

**Passed on 2026-11-25.** The owner’s [saved live run](http://127.0.0.1:3014/#live-lab/6ca721da-6f98-4727-bfe8-06b9a23cfe55) contains the measured deployment, traffic, failure, repair, recovery and cleanup. Application and verifier revision `40e6032939c0381f85b02fa627908c2c857d775a` is on local branch `verification/real-cka-service-lab`. GitHub main and the starting SSD checkout matched PR #24 at `372377083cfa129cf863275972a459ddcf1195bc`; its post-merge verification passed before this run. The six runtime objects still use fixture revision 1.

| Check | Observation on the dedicated cluster |
| --- | --- |
| Identity and setup | One ARM64 K3s v1.34.13+k3s1 node on this Mac’s Docker Desktop, context `k3d-cloudforge-cka`, verified HTTPS endpoint `https://127.0.0.1:16443`, kube-system UID `3262c42b-d408-4a44-8eb6-6f59832b4dfd`. Used checksum-verified k3d v5.9.0. Its bootstrap stopped before installing the entrypoint; the matching release scripts started the same node. The separate kubeconfig and verification DB are private files on the SSD; node storage is managed by the existing Docker Desktop installation. The default kubeconfig still lists zero contexts. |
| Prerequisites | One schedulable Ready Linux node reported the preloaded `busybox:1.36.1`. CoreDNS resolved the witness Service to its ClusterIP from client and worker. With K3s ingress policy enforcement active, only the client obtained `summary`. The verified empty run namespace was `cloudforge-cka-demo`, UID `5fea8956-cc13-407d-89d3-d21e3f089246`. |
| Deploy and baseline | All six objects were created. Two ready EndpointSlice targets, `report-api-7446987bfc-kfxn6` and `report-api-7446987bfc-r65l2`, matched the Deployment’s ready Pods by UID on TCP 8080. The client read `summary`; the worker resolved the same Service and its transport request was denied. |
| Fault and diagnosis | With selector `app=report-old`, both API Pods stayed ready, the Service lost both ready endpoints and the client request failed. The owner submitted the selector-mismatch diagnosis through the learner interface. [Fault observation](http://127.0.0.1:3014/#live-lab/6ca721da-6f98-4727-bfe8-06b9a23cfe55/6a1e9d9d-0f35-4e34-87b9-dda22c5cd94c) |
| Repair and recovery | Restoring `app=report-api` on the same Service restored both original ready Pod targets, the client’s `summary` response and worker denial. [Recovery observation](http://127.0.0.1:3014/#live-lab/6ca721da-6f98-4727-bfe8-06b9a23cfe55/4fefc053-9a6b-498c-9c8f-7d6b8371194c) |
| Cleanup | The terminal verifier removed its six UID-bound objects, waited for dependent resources, measured zero remaining lab objects and retained the original namespace. The six witness object UIDs matched before and after cleanup. The cluster and unrelated Docker containers remained available. [Cleanup observation](http://127.0.0.1:3014/#live-lab/6ca721da-6f98-4727-bfe8-06b9a23cfe55/794ff6c8-348e-4a3c-9507-8ea51308aa3f) |
| Persistence | Signed in through the private demo before and after restarting its FastAPI and Next.js processes. Desktop Chromium (1440 × 900) and Pixel 7 Chromium touch emulation (390 × 844) reopened the exact run and all nine event links with identical saved fields and a passed result. The history retains one blocked preflight, seven verified operator stages and one learner diagnosis. Anonymous lab access returned 401. The personal course on port 3000 retained its original database and unused owner setup. |

**Verifier repair and test scope.** On this cluster BusyBox could resolve the short Service name yet exit 1 because other DNS search candidates returned NXDOMAIN. The verifier now derives the absolute Service name from each Pod’s namespace search suffix and checks the exact DNS answer name and address. A resolver address alone cannot satisfy this check. All 14 terminal tests passed, including malformed and differing DNS answers. The real workflow above exercised the changed probe repeatedly. The web/API, schema, contract and fixture inputs match the merged release; its 100 production browser scenarios, database coverage and build results remain applicable. This closeout verifies this guided workload/network lab. Other operational objectives in the course retain their individual verification requirements.

**PR #25 repeat setup (historical).** The checked-in workflow above supersedes this one-time preparation. After the saved cleanup passed, the operator separately inspected every listable namespaced resource. Only Kubernetes defaults and Events for the captured lab object UIDs remained. The operator retired that run’s namespace with UID and resource-version conditions, then created a fresh empty namespace of the same name, UID `119a2bd9-a502-4f92-bac5-1d235271e901`. It is unbound and reserved for the learner’s next run. The cluster identity, witness objects, DNS, image availability and policy enforcement were rechecked afterward.

The original helper bound a single approved namespace on this Mac. New runs now use the checked-in `prepare` command described above.

The private handoff in `work/real-lab/verification/OPEN.md` includes the exact evidence links and service restart command. Kubernetes credentials, sign-in details, the owner database and the retired machine-specific helper are kept outside version control.

---

# Guided live Kubernetes Service repair lab — PR #24 baseline

**Private demo ready. Real-cluster verification pending.** Open the [CKA course](http://127.0.0.1:3000/#course), sign in, choose **Open live Kubernetes lab**, then **Start live lab**. The [direct lab entry](http://127.0.0.1:3000/#live-lab) shows the current run and its next terminal command. Start the production services with `npm run demo` from the SSD checkout. The [operator instructions](labs/cka-local/runtime/README.md) describe the target approval, prerequisites, expected measurements and cleanup.

Verified application revision `f67ca3c445cc4795baf789016a0a751ea17b44cc` on local branch `feature/guided-live-service-lab`. GitHub main and the starting SSD checkout matched the merged Kustomize PR #23 at `a3f12981b19bbb5570d59ff6613e09161e2016b4`. Its post-merge run 45692992763 passed before lab work started. The existing runtime inputs remain pinned to SHA-256 `dbd751ecfbbf1be7fb5be02eb0b335520ed8a267e667ae2d1229e365bd28ea3d` (kustomization) and `0b53190068d5bed47767b7320c3c92ccd6c2fa5b30ba1b2bf6763767c815fe64` (resources).

| Milestone check | Verified outcome |
| --- | --- |
| Guided exercise and history | The owner can start or resume a run, inspect each stage, submit a diagnosis, retry and reopen an exact observation. Operator measurements, blocked checks, learner choices, local renders and static grades have distinct labels. Only verified recovery followed by verified cleanup after the complete sequence can award a live pass. |
| Target and access | The terminal verifier checks explicit per-run approval, the exact context and verified HTTPS endpoint, cluster and namespace identity, namespace inventory, node image availability, working DNS and observed ingress enforcement in an existing witness. Only the terminal uses operator credentials. Web/API services run on loopback. The private demo returned HTTP 200 on the frontend and health check and HTTP 401 to an anonymous lab history request. |
| Bounded writes and cleanup | The runner renders six pinned objects, binds successful creates to their UIDs, changes one named Service selector, and submits UID- and resource-version-bound deletes. Cleanup retains the namespace, verifies descendant removal and preserves unrelated objects. An interrupted create can be recovered via a previously recorded private creation token. |
| Local verifier | All 12 terminal tests passed, including a real local render with kubectl 1.34.1 / Kustomize 5.7.1 and inspection of the actual kubectl delete request against a loopback test receiver. A simulated control plane exercised the full sequence, selector break and repair, transient rollout status, empty EndpointSlices, failed probes, target replacement, interrupted creation and cleanup alongside an unrelated object. These tests establish verifier behavior only. |
| Desktop and emulated mobile | All 100 production browser scenarios passed in 3.2 minutes. The four guided-lab scenarios also passed against the private-demo frontend build using disposable accounts. Desktop Chromium (1440 × 900) and Pixel 7 Chromium touch emulation (390 × 844) reopened the exact blocked preflight after both Next.js and FastAPI restarted. A distinct synthetic QA transcript in a disposable database verified an incorrect diagnosis, a retry, recovery, cleanup, and exact historical observation links across restart. Additional UI checks covered keyboard access and a 320-pixel viewport. |
| Saved progress and upgrade | Two coach-preservation browser journeys kept the existing Service grade, edited draft, due review and unfinished coach work accessible. A disposable database populated with the actual PR #23 release upgraded from schema 14 to 15 twice. All original rows across 25 data tables matched, including a quiz, due plan entry, scoped coach session, unfinished final, Kustomize grade and newer saved prediction. They reopened alongside a genuine blocked preflight after restart. The private local upgrade followed a backup and passed the row comparison and foreign-key check. |
| Integration | All 528 API tests passed on SQLite and again on disposable PostgreSQL 17, including 31 lab tests. Content validation, content upgrade, generated API contracts, TypeScript, production builds, and seven CI-selection checks passed. The preexisting Starlette test-client deprecation warning remains. The terminal verifier uses the owner's local SQLite database. |

**Live execution pending.** This Mac listed zero kubeconfig contexts. No cluster was provisioned, contacted for a lab write or credited with a pass. To finish, supply the approved disposable context and exact HTTPS endpoint, a fresh empty `cloudforge-cka-demo` namespace reserved for the run, Ready Linux nodes with `busybox:1.36.1` preloaded, and a separate existing DNS/ingress-policy witness as documented in the runbook. The outstanding measurements are the initial two ready API endpoints, successful client and denied worker, zero ready endpoints and failed client after the selector fault, restored endpoints and traffic isolation after repair, and removal of only the lab resources. Reopening that actual cluster transcript after both services restart is also pending.

# Predict and check my Kustomize overlay

Available locally on the SSD branch `feature/kustomize-overlay-prediction`, based on merged course PR #22 at `649538ac21aec654f1ce21efcd6a35ba447fbd31`. Open **Predict and check my Kustomize overlay** from the **Install and customize packaged components** lesson or the cluster-06 objective. The map shows one local render exercise separately from its existing lesson, questions and configuration checks.

## What the learner checks

Predict the replica count, whether the `api` container’s `REPORT_MODE` uses the literal generator name or a generated name with a suffix, and the exact ConfigMap key. The three supplied fixture files can be inspected before checking. A passing summary prediction unlocks a second assignment. Changing the generator from `MODE=summary` to `MODE=detail` asks the learner to predict independently whether the generated name and the consuming reference each change.

The server verifies the SHA-256 of the three reviewed inputs, creates a temporary directory, records the installed client versions and runs a fixed `kubectl kustomize reporting` command. The follow-up renders both inputs with the same client. No command text or file paths come from the learner. The renderer uses an empty client configuration and cleans its temporary files. This measures the actual client output. Cluster admission, rollout and runtime environment are outside this exercise.

| Observed field using kubectl 1.34.1 and Kustomize 5.7.1 | Summary | Detail |
| --- | --- | --- |
| Deployment and namespace | reporting/report-api | reporting/report-api |
| Replicas | 2 | 2 |
| Generated ConfigMap and referenced name | `report-settings-4682g6t799` | `report-settings-g9tc8dmk89` |
| Referenced key and actual value | `MODE` → `summary` | `MODE` → `detail` |

The graded result includes the actual reference under `REPORT_MODE.valueFrom.configMapKeyRef.name`, the exact prediction, full rendered YAML, fixture revision 1, both tool versions and the **local render verified** label. The suffix shown above is an observation from this client. The grader compares predictions with the actual render each time.

## Feedback, persistence and verification

- A miss shows one observation. If several predictions disagree, the first finding is replicas, then generated name, then key. For the detail follow-up it is the ConfigMap name, then the consuming reference. A targeted hint is recorded only on request and reopens on that result. A first unassisted pass, correct retry, hinted retry and repeat practice have distinct outcomes. Asking for help on the summary leaves the first detail prediction eligible for independent credit.
- The owner can save a partial prediction, resume either assignment and reopen a historical check by its exact URL. Repeated submissions of one saved revision return the same result. A concurrent edit while rendering requires the learner to reopen the newer prediction. A missing client, failed command, timeout or unusable render leaves the prediction saved without creating a grade.
- Four production browser journeys passed on desktop Chromium (1440 × 900) and Pixel 7 Chromium touch emulation (390 × 844). The learner predicted one replica, reopened that draft after both Next.js and FastAPI restarted, saw the observed two replicas, requested the hint, and made a successful hinted retry. The detail follow-up recorded a first unassisted pass. A second restart reopened the exact historic miss, saved hint and follow-up evidence. Both profiles also tested a missing executable, saw the explanation and recovered the saved prediction after restart with zero recorded checks.
- Two independent browser journeys verified keyboard input, stale saves across two tabs, explicit reload, a first unassisted summary pass, a partially saved follow-up reopened from the map, and the rendered YAML layout at 320 pixels. Two coach scenarios preserved the original Service grade, exact scheduled review, dashboard due-review selection and unfinished scoped coach session after a render pass.
- A disposable learner created with the actual merged release retained the same quiz result, due study-plan entry, active networking coach and unfinished course final after schema 13 upgraded to 14. The new render result reopened with its full evidence after restarting the API with the client unavailable. A rehearsal and an integrity-checked private backup preceded the personal SSD demo upgrade. Every original row matched across all 23 preexisting owner-data tables and the foreign-key check passed.
- All 96 production browser scenarios passed in 4.2 minutes with zero skips or retries. The four feature journeys also passed against the private demo frontend build with isolated accounts. All 497 API tests passed on SQLite and all 497 passed on disposable PostgreSQL 17, including 12 overlay tests. The preexisting Starlette test-client deprecation warning remains. Content validation, upgrade checks, generated API contracts, TypeScript, both production builds and all seven CI-selection tests passed.
- The local production frontend responded successfully on loopback, the API health check passed, and an anonymous overlay request returned HTTP 401. Validation of the fixture and content also passed with the kubectl executable deliberately unavailable.

# Private CKA course milestone

Verified application and course revision `2f2cb19e5501ad6ebb420baccab9a3d7c31b3d9f` on the local SSD branch `milestone/private-cka-course`. The final bank is revision 1, SHA-256 `e1c88acb730b74a1c8a252e48e964c896b0b2a45c9e4e4f254208326727c46c0`. The subsequent closeout commit changes this verification record only.

The private demo runs at [Open the CKA course](http://127.0.0.1:3000/#course). Sign in, choose **Start course** and open **Prepare nodes for a kubeadm installation**. Later visits offer **Resume course**. To start the reviewed production build again, run `npm run demo` from the SSD checkout.

| Milestone checklist | Outcome |
| --- | --- |
| Baseline and scope | Local and GitHub main matched PR #21 at `1c566c5f4c9ebcc636d2923d3663729a0789fc06`. The starting pack had 8 lessons, 40 questions and direct instruction and scored practice for 11/27 objectives. |
| Curriculum and assessment review | Complete. Pack 4 contains 24 lessons and 120 original practice questions. Every objective has directly mapped instruction and scored practice, a worked example, an observable outcome, an expected practical result and cleanup. Two separate final forms add 20 held-out questions. |
| Practical work | Local client commands, static manifest checks, snapshot investigations and the multi-domain capstone are verified. Live Kubernetes operations await a designated cluster. The course guide lists the exact observations and resources for all 27 objectives. |
| Owner learner flow | Complete. Private course entry, resume, result history, objective-specific review, retry and completion are available. Due reviews, saved drafts and the existing three-objective coach retain their own records. |
| Release checks | Complete. All 92 production browser scenarios passed in 2.8 minutes with zero retries or skips. Both API suites, the schema upgrade, contracts, production build and client exercises passed. |

## What the course covers

| Pinned CNCF domain | Direct objectives before | Direct objectives now |
| --- | ---: | ---: |
| Cluster Architecture, Installation & Configuration | 1/8 | 8/8 |
| Workloads & Scheduling | 3/5 | 5/5 |
| Services & Networking | 2/6 | 6/6 |
| Storage | 3/3 | 3/3 |
| Troubleshooting | 2/5 | 5/5 |

Sixteen gaps were filled, starting with seven in cluster setup and administration. Three lessons teach more than one objective directly. The existing context lesson also supplies supporting instruction. The Objective map lists direct lesson and question links for each skill. The pin is CKA v1.37 at CNCF commit `f5ab45e0ed85cb38a23252a71eb05891e513da66`. The curriculum PDF matched Git blob `7732bda869493f67ae13705b6e8a0b79831e3541` and SHA-256 `634b793704485c2ac424a90902e0f8b28f7348a49814393434f808e3e78ec18c`. [Official curriculum revision](https://github.com/cncf/curriculum/blob/f5ab45e0ed85cb38a23252a71eb05891e513da66/CKA_Curriculum_v1.37.pdf)

Content and assessment review used 58 distinct pinned primary documents from Kubernetes, Gateway API and Helm. All 66 source links resolve to the reviewed revisions and their cited line ranges exist. Editorial review revised seven proposed final items to distinguish their decisions from lesson practice. Pack 4 SHA-256 is `7c14f483f01602c92a15b9d19b5da37730f4fb8a4c07b762f2f0d1fcbf2652d0`. Pack revisions 1–3 remain available to reopen older attempts. [Kubernetes sources](https://github.com/kubernetes/website/tree/8817d358864b70a9710c5ad34f78df6a239be33d) · [Gateway API sources](https://github.com/kubernetes-sigs/gateway-api/tree/b11e6b5b0d6c57f9eb53caa4ff50e4b6f490fe5f) · [Helm sources](https://github.com/helm/helm-www/tree/a823a4a1deefd4b6f2249ab1c9ad2185eb009343)

## Assessment and practical evidence

- Each final form contains two unseen knowledge questions per domain. Passing requires at least 8/10 plus all 12 static requirements on the same attempt, spanning a Secret-backed Deployment, its labeled Pod template and an ingress NetworkPolicy. The result separates knowledge from **manifest checked**, explains misses, and links to the relevant lesson. Each attempt retains its assigned form, choices, drafts and result. A learner receives the other unseen form on retry. Once both are seen the next form is repeat practice.
- Course completion requires all 24 lessons marked studied and a passing final. The completion view separately reports self-reported reading, passed quizzes, assisted repairs, unassisted practical results and the final. The learner’s personal account retains its own progress.
- Lesson practicals comprise 20 snapshot worksheets, two offline client exercises and two manifest exercise sections. Eight existing graded exercise definitions, the outage cases, rechecks, saved NetworkPolicy comparison and draft preview remain available. The capstone checks submitted documents locally. Snapshots describe a frozen observation.
- Executed on this Mac with kubectl 1.34.1, Kustomize 5.7.1 and Helm 4.3.2. The credential-free context exercise selected reporting and explicitly switched to inventory. The Kustomize base rendered one replica and the overlay two. Changing the configuration changed both the generated name and the consuming reference. The local Helm chart passed lint, rendered `study/reporting-settings`, and changed its value from `summary` to `detail`. Temporary exercise files were cleaned up. [Commands, expected results and cleanup](labs/cka-local/README.md)
- Kubernetes runtime execution is pending. The client listed zero contexts and no approved disposable cluster was available. The optional live lab renders six namespaced resources. To observe two ready endpoints, an allowed client, an excluded worker and recovery from a selector fault, it needs a disposable cluster, enforcing CNI, working DNS and preloaded BusyBox 1.36.1. Node, HA, storage, ingress, Gateway and metrics checks have additional requirements listed per objective. [Runnable lab](labs/cka-local/runtime/README.md) · [Full operational checklist](docs/CKA_COURSE.md)

## Verification and upgrade evidence

The complete production browser suite passed all 92 scenarios in 2.8 minutes. During verification, two older test assertions expected a floating documentation URL and a pack 3 question revision. They now assert the pinned primary source and the published item revision. The final run included those tests and the original coaching, scheduling, assessment and saved-history flows.

- Production Chromium desktop at 1440 × 900 and Pixel 7 mobile Chromium touch emulation at 390 × 844 used separate disposable accounts. Both used real owner setup and sign-in, opened and resumed the first lesson, earned 5/5 on its quiz, missed a NetworkPolicy requirement at 4/5, inspected the comparison, previewed the draft, and submitted a 5/5 assisted repair. Both failed a capstone with an overly broad source despite 10/10 on knowledge. They retried on the other form, earned 10/10 and passed all 12 checks. For the completion-screen check, one lesson was marked studied in the UI and the remaining 23 through the normal authenticated completion API. After restarting both services, the original and passing final results reopened and the course showed completion.
- Both course journeys also passed against the actual private demo’s production frontend build using isolated account APIs. Cross-account access, stale saves, keyboard use, narrow layout, and cleanly expiring a learner session were tested. Browser static assets contained none of the 20 holdout prompts or 140 lesson/final explanations. The public attempt projections were tested before and after submission.
- All 485 API tests passed with SQLite and all 485 passed with disposable local PostgreSQL 17. The preexisting Starlette test-client deprecation warning remains. Content and holdout validation, the pack-upgrade suite, OpenAPI/TypeScript generation, typechecking, production builds and seven CI-selection tests passed.
- Disposable upgrades reopened earlier practice attempts, review dates, the existing exercise drafts and results, checkpoint evidence and held coach work. A second rehearsal started from the actual PR #21 code and schema 12. After upgrade and two new API processes its 4/5 result, frozen connection, newer saved draft revision 2 and held networking session were intact. All original rows matched across 21 tables. A private SQLite backup was integrity-checked, its disposable copy was migrated twice, and the live local demo was upgraded to schema 13. All preexisting rows in the owner database matched the backup and the foreign-key check passed.
- The demo Next.js and FastAPI processes listen on `127.0.0.1:3000` and `127.0.0.1:8000`. The homepage and API health responded successfully. Anonymous requests to the course returned HTTP 401.

## Previous release — Does my draft fix this connection?

Implemented locally for the original networking-02 exercise. Open a saved connection comparison, select **Open current NetworkPolicy draft**, and choose **Does my draft fix this connection?** A preview reads the current saved YAML and displays the expected decision, the original submitted decision and the draft decision, with one sentence explaining the outcome. The learner can then select **Check full manifest** to grade every requirement and save a new **manifest checked** result.

### What the preview evaluates

The server reads the exact source and destination Pods, their labels and namespaces, protocol, port, and snapshot identity and revision frozen in the original comparison. It applies the supported NetworkPolicy parser and ingress-rule matcher to the saved draft. A wider destination selector can still select this particular Pod. A different namespace, a selector that misses the Pod, an egress-only policy or malformed YAML gets a specific explanation and no allow/deny verdict. An original comparison with insufficient evidence has no connection to preview.

The preview names the draft revision tested. Editing the YAML immediately marks the displayed preview **Out of date**. The learner saves the edit and requests a new preview. A stale server revision is rejected. Returning to a tab with a preview checks for newer saved edits and offers the existing compare-and-reload controls. Opening the draft after a restart loads the current saved YAML and historical evidence. Requesting the optional preview again evaluates that saved revision.

### Verified learner outcomes

All three examples used the same saved worker connection, from `study/batch-worker` to `study/api-primary` on TCP 8080. The task expected **Deny** and the original submission returned **Allow**.

| Saved draft | Draft decision | Full manifest result |
| --- | --- | --- |
| Restricts ingress to the intended clients on TCP 8080 | Deny, as intended | 5/5 |
| Continues to admit the worker | Allow, contrary to the task | 4/5, source requirement failed |
| Selects a source role absent from the snapshot, excluding the worker and the intended client | Deny, as intended for the worker | 4/5, source requirement failed |

All 90 production browser scenarios passed in 2.8 minutes on the first attempt. The two focused preview journeys also passed in 6.5 seconds.

On desktop Chromium (1440 × 900) and mobile Chromium touch emulation (390 × 844), malformed YAML showed **Invalid manifest** and a changed destination selector showed **Destination not selected**. Previewing added no check to the learner’s history. Both layouts preserved the scheduled review and unfinished coach activity. A second tab saved a newer draft, the first tab marked its previous preview stale and retained its editor text until the learner chose the newer version. The two-tab test delivered the focus event explicitly in headless Chromium.

After restarting Next.js and FastAPI, both layouts reopened the exact comparison and current draft. An explicit preview returned the same connection, decisions, explanation and tested revision. Only submitting the full check produced the new result. Desktop and mobile screenshots are in `work/coach-draft-connection-preview-{desktop,mobile}.png`.

A separate account created with merged release `365645e` retained its original 4/5 check, saved comparison, draft revision 2 and held networking coach session across two fresh API processes. All 21 data tables matched before and after the preview reads. The personal SSD app restarted on schema 12 with all 21 data tables preserved.

The full SQLite API suite passed all 456 tests. The 73 focused PostgreSQL 17 tests also passed, including the 17 new preview cases. Tests covered account isolation, stale revision requests, ingress and egress direction, wider destination selectors, and exact saved endpoints even when the original fixture file was unavailable. Both API suites reported the existing Starlette test-client deprecation warning. A comparison against the merged grader retained all five grading decisions in each of 6,400 two-rule policy cases across the original and delayed exercises. Content validation, content-upgrade checks, contract generation, TypeScript and the production build passed.

## Previous release — Show me one connection my policy gets wrong

Implemented locally for the original **Restrict ingress to the API Pods** exercise in networking-02. A learner can request a **static policy comparison** from a saved **manifest checked** result when the destination and ingress-direction checks passed and the source or port check failed.

### How the comparison works

The server reads the YAML frozen with the result and shares the original grader’s selector and ingress-rule parsing. It checks seven connections in the fixed order of reviewed snapshot `study-api-ingress`, revision 1, and returns the first disagreement. Each candidate targets `study/api-primary`. Only clients in `study` with `role=client` on TCP 8080 should be allowed. The comparison shows both endpoints and their labels, namespace labels, protocol, port, both decisions and a one-sentence explanation. The official Kubernetes passage describes the requirement that the source and port match the same ingress rule. [Pinned Kubernetes passage, lines 115–116](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/services-networking/network-policies.md#L115-L116)

An explicit request saves the answer once. A demonstrated connection counts as help for the currently unresolved original NetworkPolicy repair. An insufficient answer records no help. Opening the result or its current-draft link reads the saved comparison and citation. The editor loads the latest account draft alongside the original submitted YAML and feedback. Only a submitted manifest check records a new grade. All comparisons run locally with the supplied snapshot.

### Verified learner outcomes

| Submitted policy | Result shown on desktop and mobile |
| --- | --- |
| Admitted a worker to the API | `study/batch-worker` on TCP 8080 · expected deny, submitted allow |
| Excluded an intended client | `study/report-client` on TCP 8080 · expected allow, submitted deny |
| Opened an extra port | `study/report-client` on TCP 9090 · expected deny, submitted allow |
| Used an equivalent selector expression and the default TCP protocol | Original check earned 5/5 and offered no comparison |
| Allowed an extra role absent from the snapshot | Original check retained 4/5. The comparison explained that none of the seven connections demonstrated the miss |

All 88 production browser scenarios passed in 2.6 minutes. On both layouts, requesting a comparison preserved the dashboard and scoped coach sessions, scheduled review date and study plan.

Both desktop Chromium (1440 × 900) and mobile Chromium touch emulation (390 × 844) restarted Next.js and FastAPI twice. The first restart reopened the exact historical connection, explanation and citation. The second reopened a newer saved draft alongside the original 4/5 result and submitted YAML. Neither reopen requested help again. Captures are in `work/coach-static-policy-{comparison,draft}-{desktop,mobile}.png`.

A disposable account created with merged revision `4430046` migrated from schema 11 to 12. All 20 pre-existing learning tables matched across the upgrade. The earlier result, newer draft, held dashboard activity and saved comparison survived the restart. Reopening the comparison produced no writes. The personal SSD app also restarted on schema 12. Its 20 pre-existing data tables matched a verified pre-upgrade backup, and unauthenticated access to the new route required sign-in.

All 439 SQLite API tests and 59 focused PostgreSQL 17 tests passed. The checks covered simultaneous requests, account isolation, historical assistance attribution, namespace selectors, port ranges, protocols, and keeping peer and port comparisons within a single ingress rule. The grader produced identical results to the previous release on 1,296 two-rule policies. Both API suites reported the existing Starlette test-client deprecation warning. Content and upgrade validation, generated contracts, TypeScript, and the production build passed.

## Previous release — Shorter post-merge verification

The PR workflow runs all 86 browser scenarios and the full verification job. A read-only check on pushes to `main` compares the merged Git tree with the synthetic merge commit recorded by a successful full PR browser step. A verified match selects the production startup and sign-in test. Missing evidence, skipped jobs or a changed tree select full verification.

Seven local decision tests passed, including changed trees, unrelated pushes, failed or incomplete runs, skipped checks, mismatched PRs and unavailable GitHub metadata. A read-only replay against PR #18 selected full verification because that older workflow had no recorded full-test commit in its browser step. The tagged production smoke test passed locally in 1.6 seconds of Playwright time. Full discovery retained all 86 scenarios. For comparison, the pre-change hosted runs for PR #18 took 8m 41s on the PR and 9m 41s on the merge.

## Previous release — Apply this prediction to my repair

Implemented locally on November 25, 2026. Each checked Pod prediction from an original inventory Service note offers one optional next action with a one-sentence reason. The handoff reads the learner's saved prediction and manifest results. The existing local Service grader still owns the manifest grade.

### How the handoff chooses

| Saved evidence | Action |
| --- | --- |
| The prediction missed or added a Pod | Open the exact checked prediction and focus one Pod in its frozen comparison. Prefer an extra Pod in a different namespace, then choose the lowest Pod ID in lexical order. For same-namespace Pods, explain the first differing or absent selector key in lexical order, or the first matching key for an omitted Pod that satisfied the whole selector. |
| The prediction was correct and the latest submitted inventory check still fails the selector requirement | Show the current saved YAML and diagnosis in the regular Service editor, with the original miss, feedback and submitted YAML alongside. The reason cites the latest checked score and selector finding. A correct edit saved only as a draft still takes this path. |
| The prediction was correct and the latest submitted inventory check passes the selector requirement | Link to the **first selector pass after the most recent miss**. Later confirmations keep that link. A newer miss reopens the draft path. A selector pass on a 3/4 check establishes the selector fix while the full result still shows its other missed requirement. |

The result retains its first-prediction, retry or repeat label. Opening the recommendation uses an account-scoped read. The prediction page rechecks the recommendation when it regains focus and when the learner follows the action. If the target changed between display and click, the learner sees the new recommendation before navigating.

### Verification

- All 86 production browser scenarios passed in 2.8 minutes. Both layouts preserved the oldest due review, its scheduled date and the unfinished coach session after opening a prediction handoff.
- The two-tab handoff test passed twice on each layout. When one tab submitted the repair while the other was opening a recommendation, the older prediction stayed open and showed the updated action. A second click opened the exact resolving check.
- On desktop Chromium (1440 × 900) and mobile Chromium touch emulation (390 × 844), the prediction selected an extra Pod in `sandbox` for a Service in `analytics`. Among three discrepancies, the handoff focused that exact Pod and recovered keyboard focus after restarting Next.js and FastAPI.
- Both layouts earned a correct retry and reopened a newer saved Service draft, including its YAML comment, beside the exact original miss. Merely opening the editor preserved the draft, grade and assistance. Submitting the manifest earned a checked repair. After a later confirming check and another restart, the old prediction still linked to the check that established the repair. The focused journeys each passed twice.
- A disposable account carried existing note-practice history from merged commit `addb54f` into two new API processes. The handoff recovered its saved prediction, newer draft, original miss and resolving check. All 21 database tables were identical before and after the read-only handoff requests. The local SSD app restarted on schema 11 and required sign-in for the handoff.
- All 424 SQLite API tests and 52 focused PostgreSQL 17 tests passed, including account isolation, tied Pod choices, missing labels, partial selector resolution, a relapse, a malformed manifest and preservation of due reviews, coach sessions, grades and assistance. Both suites reported the existing Starlette test-client deprecation warning. Content validation, content-upgrade checks, generated contracts, TypeScript and the production build passed.
- Desktop and mobile captures are under `work/service-case-handoff-comparison-{desktop,mobile}.png` and `work/service-case-handoff-draft-{desktop,mobile}.png`.

## Previous release — Practice this note

Implemented locally on November 25, 2026. From **My notes**, a learner can predict which Pods a new Service selects. The note's original inventory Service finding determines the exercise, even after the learner edits the takeaway. The check runs on the local API.

### Reviewed prediction snapshots

| Original selector finding | Revision 1 snapshot | Independently checked selection |
| --- | --- | --- |
| Zero Pods matched | Ledger read Service in `finance` | No Pods. The in-namespace candidates have a missing or differing label. The fully matching preview Pod is in another namespace. |
| Only some intended API Pods matched | Chart read Service in `analytics` | Only `charts-east` has both selector labels in the Service namespace. |
| An unintended worker matched | Forecast read Service in `weather` | Both forecast API Pods and `index-builder` share the selected labels. The staging lookalike is excluded. |

The three fixtures use new Pod names and label keys. Content validation checks the reviewed file digest, distinct identities, valid snapshots and the actual selector outcome for each finding. Starting an exercise freezes its fixture ID, revision, namespace, labels and Pods on the learner's account. The initial response contains the information a learner needs to predict. The server releases feedback after a check.

### Decisions and saved evidence

- **Drafts and checks.** Each note opens one assignment. Each selection saves with a revision check. An unanswered draft and an explicit **No Pods match** are distinct. A conflicting edit from another tab can be reloaded. Retrying the same check reopens its original result even if a newer prediction has since been submitted.
- **Feedback.** The local grader compares the entire selected set with the Pods that match every selector label in the Service namespace. Each missed or extra Pod gets its own explanation with the namespace, required labels, and differing or absent values.
- **Outcomes.** A correct first check earns **Correct first prediction** when the account has had no other assignment of that fixture. A success after a miss on that assignment earns **Correct on retry**. Another success after a pass, or a successful first check on a previously opened fixture, earns **Correct on repeat practice**. Deleting and recreating a note retains prior fixture exposure. Each checked prediction keeps its own result ID.
- **Account history.** A result reopens its saved prediction and snapshot, its source note and its original Service result. Editing a note preserves its source finding. Practice writes use separate tables from manifest grades, assistance, coaching sessions and scheduled reviews.

### Verification

- At desktop Chromium 1440 × 900 and mobile Chromium touch emulation 390 × 844, all six focused journeys passed. Both layouts exercised all three findings, including an explicit empty match set, a wrong prediction followed by a correct retry, and a repeat after a fresh pass. The partial-match feedback identified a missed Pod, a wrong-label Pod and a Pod in the wrong namespace.
- The browser journeys restarted FastAPI and Next.js with an unfinished prediction and again with submitted results. They recovered the exact assignment, checked choices, historical result, source note and original manifest grade. Both layouts also denied a second signed-in test account access through a copied result link.
- A disposable schema-10 database retained a note from the previous release, its original 3/4 result, assistance history and newer Service draft through the schema-11 upgrade. In another process, the same account reopened its saved prediction and result. On the SSD app, both services restarted on loopback. All rows in the 18 prior account tables matched the verified pre-upgrade backup, and both new tables started empty.
- All 417 SQLite API tests and 105 focused PostgreSQL 17 tests passed. Coverage includes authenticated ownership, stale saves, concurrent checks, fixture integrity, note deletion and cross-note freshness. Both runs reported the existing Starlette test-client deprecation warning. Content validation, the content-upgrade suite, generated contracts, TypeScript and the production web build passed.
- All 84 production browser scenarios passed. On both layouts a practice miss preserved the earlier of two overdue reviews, its date, the active dashboard session and the scoped repair. Both layouts also replayed an old submission from a second tab after a correct retry and reopened the exact earlier miss with two total results.
- Browser captures in the local workspace include `work/service-case-practice-prediction-{desktop,mobile}.png` and `work/service-case-practice-feedback-{desktop,mobile}.png`.

## Previous release — Save to my notes

Implemented and verified locally on November 25, 2026. A supported **Ask about my selector** answer in the original inventory Service case now proposes an editable takeaway. The learner chooses **Save to my notes** to keep it. **My notes** opens the learner’s private list, the saved Pod comparison, its pinned Kubernetes passage and the exact original result.

### Saving and recall

- The proposal uses the submitted selector and a concrete Pod from the frozen snapshot. It can describe a matched label, a missing or differing value, or a namespace mismatch. An insufficient-evidence answer has no proposal. Accepting a takeaway saves the learner’s wording and the complete answer with its citation. Editing changes only the wording.
- A note is unique to the owner, result and question. Retrying acceptance returns the existing note, including subsequent edits. Each edit carries a revision so an older tab cannot silently overwrite a newer edit. Reading the note uses its saved evidence and does not request another assisted answer. Note operations do not update scores, exercise drafts, assistance or independent-practice credit.
- A later original inventory Service check can offer a note about the same selector finding: zero Pods matched, only some intended API Pods matched, or the worker was included. The note must come from an earlier submitted draft and must already have been saved when the later check occurred. The server orders candidates by save time, then by ascending note ID for ties. Editing the text does not make an older note the newest.
- The saved result and its coach repair can show the reason and one matching note. Dismissal applies to that result on that account. Deleting a note removes it from recall; another eligible note can then be suggested on an undismissed result.

### Verification

- On desktop Chromium (1440 × 900) and mobile Chromium touch emulation (390 × 844), learners edited a proposal, explicitly accepted it, retried the save, edited the saved note, and reopened its exact note link after restarting both Next.js and FastAPI. Both devices recovered the edited text, original Pod comparison, pinned citation and unchanged 3/4 result. Reading the note did not send an assisted-question request.
- Both devices signed a second test owner into the same disposable database. That account saw an empty list and received a 404 for the first owner’s copied note link. API tests also rejected foreign edits, deletions and suggestion requests. Multi-owner verification uses test fixtures; the local app retains its existing owner setup flow.
- When two notes matched, both devices saw the most recently saved one. Dismissing it left the saved result open. Deleting it made the earlier note eligible on a later miss. In the dashboard coach’s active repair editor, dismissal preserved the URL, coach session and unsaved YAML. The two new browser journeys each passed twice in a targeted production-build run, and all 78 scenarios passed in the full browser suite.
- A disposable account on merged release 19edcb3 retained its original Service result, assistance and newer working draft through the schema 9 → 10 upgrade. It saved a note from the old result and reopened the exact note, evidence and citation in a fresh process. On the personal SSD app, all rows in the 16 pre-existing account tables matched a verified local backup after restart. Both new tables started empty, and the notes endpoint required sign-in.
- All 408 SQLite API tests and 80 focused PostgreSQL 17 tests passed. These included concurrent acceptance, stale edits, insufficient evidence, same-type recall, isolation, and reopening a saved note when the source library is unavailable. Both database runs reported the existing Starlette test-client deprecation warning. Content validation, the content-upgrade suite, TypeScript and the production build passed. The shared API contracts were regenerated.
- Browser captures are under `work/service-case-private-note-{desktop,mobile}.png` and `work/service-case-matching-note-{desktop,mobile}.png`.

## Previous release — Ask about my selector

In the original **Restore endpoints for the inventory Service** case, a missed selector unlocks three questions on the saved result. **Which Pods matched?** compares every Pod in the snapshot. **Why was an intended API Pod missed?** shows the omitted API Pods, or confirms that both matched. **Why was the worker included?** shows the worker and whether the submitted Service actually selected it.

### How the comparison works

- The local server reads the submitted YAML and the Ready Pods snapshot stored with the account’s result. The revision-1 ticket identifies the intended inventory API Pods and the worker. The comparison reads the Pod namespaces and label values from the snapshot.
- A Pod matches when its namespace equals the submitted Service namespace and every selector key has the requested value. Each Pod row shows its namespace, the expected and observed values, and whether they match. A missing key is distinct from a label with an empty value. Answers cite the [pinned Kubernetes label-selector passage](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/overview/working-with-objects/labels.md#L110-L113).
- Unreadable YAML, a missing namespace, an invalid selector, an incomplete Pod snapshot, a finding that conflicts with the evidence, or an unavailable source produces an insufficient-evidence answer. Only a supported answer records assistance. Questions and existing explanations share one assistance record per miss. The score, submitted diagnosis and checked YAML remain available in the original result.
- **Reopen submitted draft** loads the YAML and diagnosis for that result. A newer working draft remains saved until the learner explicitly chooses to replace it. All comparisons run locally against the saved snapshots.

### Verification

- On desktop Chromium (1440 × 900) and mobile Chromium touch emulation (390 × 844), the learner inspected a zero-match selector, a selector that missed api-green, and a selector that also included worker-blue. Both devices distinguished absent keys from differing values and showed the pinned citation. After restarting Next.js and FastAPI, both reopened the same older result and reproduced the same answer. Its submitted draft and diagnosis still differed from the newer working draft, which remained intact. An explicitly requested answer counted on a later repair. Malformed YAML produced insufficient evidence without additional assistance.
- A disposable account created on the previous merged release (79aac00) had a 3/4 selector miss and a newer working draft with a different selector and diagnosis. The updated API opened the previous result and explained the saved blue/green track mismatch. The entire original result and current draft compared equal before and after asking.
- All 397 SQLite API tests and all 76 production-build Chromium scenarios passed. All 66 tests covering selector questions, source-backed explanations and the original Service case also passed on disposable PostgreSQL 17. The 23 new API tests cover matching, ownership, source validation, unavailable evidence and assistance across repair cycles. Both database runs reported the existing Starlette test-client deprecation warning.
- Content validation, content-upgrade checks, TypeScript and the production build passed. The public API contracts were regenerated. The SSD app restarted on loopback with schema 9; its home page responded and the selector endpoint required sign-in. The desktop and mobile worker-answer captures are in `work/service-case-selector-worker-desktop.png` and `work/service-case-selector-worker-mobile.png`.

## Previous release — Explain this result

Implemented and verified on the SSD on November 25, 2026. The original **Restore endpoints for the inventory Service** case now offers **Explain this result** on saved checks with a missed requirement. The learner chooses the requirement, reads the recorded finding alongside a cited explanation, and can reopen the submitted YAML and diagnosis.

### Evidence and assistance

- The local API checks account ownership and CSRF, then reads the frozen finding from the submitted result. Seven recognized findings cover diagnosis, Service identity or configuration, TCP forwarding, and invalid, empty-match, partial-match or overly broad selectors. The explanation is chosen by exercise, grader and fixture revision plus finding. A grouped finding only supports a grouped conclusion.
- Four reviewed excerpts ship in the app. Each carries a stable passage ID, revision and line link into the [Kubernetes documentation at commit 8817d35](https://github.com/kubernetes/website/tree/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts). The excerpts were compared with those lines, with Markdown formatting and line breaks normalized. Offline content validation checks the approved revision and digest. A malformed submission, unknown finding or revision, or unavailable or altered library produces an insufficient-evidence response.
- Selecting a requirement leaves assistance history untouched. Explicitly requesting a supported explanation records help once per result. Requesting help on an older miss during a newer repair counts toward that repair. Past scores and their saved assistance records remain intact. An insufficient-evidence response adds no help.
- The draft link identifies the exact saved submission. When its YAML or diagnosis differs from the working draft, the learner must explicitly replace the newer draft before checking the older version. Concurrent draft edits still use the existing revision check.
- Scope is the original inventory Service case, revision 1. This is a local, rule-based teaching feature. Free-form questions, a model provider and learner-authored source collections remain future work.

### Verification

- All 374 SQLite API tests passed. The 43 explanation and original Service-case tests also passed on a disposable PostgreSQL 17 instance. API coverage includes isolation between accounts, duplicate requests, historical help across repair cycles, malformed YAML, source tampering and reopening original evidence across a restart and content change.
- All 74 production-build Chromium scenarios passed. The two explanation journeys were rerun on the final build at desktop and mobile sizes. Each reopened a historical 2/4 check after saving newer work, explained the selector that included the worker, verified the pinned citation, restarted both services and reopened the exact submitted YAML and diagnosis. Both explicitly replaced the working draft, earned a hinted repair and reopened the original miss. Both also submitted malformed YAML, received insufficient evidence, and reopened the exact invalid draft with no additional hint recorded.
- Content validation, the content-upgrade suite, TypeScript checking and the production build passed. The OpenAPI and TypeScript contracts were regenerated. The existing database schema remains at version 9. The SSD development app restarted on loopback and the new endpoint returned HTTP 401 when called without sign-in.

## Previous release — Plan my next 15 minutes

Implemented and verified locally on November 25, 2026. **Plan for later** books a 15-minute dashboard-coach recommendation for application configuration (`workloads-02`), NetworkPolicy (`networking-02`), or Service troubleshooting (`troubleshooting-05`). The dashboard and study plan both open the saved block, its activity, and the exact results explaining the choice.

### Scheduling and reopening

- **Find a date.** The server considers today through today + 6 days, starting no earlier than the saved plan’s start date. It picks the first date with no unfinished scheduled work and at least 15 minutes left in its budget week. Weeks are seven-day periods anchored to the plan start. The calculation includes the entire week, including work outside the preview window. Lesson activities count at their saved plan estimate, practice-result reviews at 10 minutes, and outstanding coach reviews and blocks at 15 minutes each. Completed or skipped work frees capacity. These durations are planning estimates.
- **Book by choice.** The preview explains the activity and available minutes for the selected date. The learner can accept that date, pick another eligible date, or skip. A missing budget opens study-plan setup. A full week offers no booking. Acceptance rechecks availability under the account lock. A repeated acceptance of the same session decision returns the original block. Regenerating a lesson plan reserves the existing block dates.
- **Keep the activity.** The block saves the selected target, objective, decision reason and evidence IDs. A diagnostic keeps its existing in-progress attempt or binds its first launched attempt so a later quiz cannot replace it. A saved repair reopens its account draft. Marking a block finished updates the remaining minutes while retaining its saved activity and results.
- **Respond to new evidence.** A newer miss offers one alternative with its own reason, result and draft. The learner can explicitly change the activity on the booked date. A due review takes priority and opens its own scheduled appointment. Opening a block or reviewing an alternative preserves the unfinished dashboard session and scoped objective-map sessions.

### Verification

- **Desktop and mobile.** All 72 optimized Chromium scenarios passed. The four planning scenarios ran at 1440 × 900 and 390 × 844 touch emulation. A fresh 3/3 delayed outage solution led to configuration practice. Both devices skipped a suggestion, chose a later eligible date, retried acceptance, and reopened the sole block from the dashboard and plan. The full-week journey verified that opening the preview created no booking and preserved all plan entries. A plan created in a second tab was recognized when the preview reopened.
- **Two-process restart.** On each device, the test restarted both Next.js and FastAPI before reopening the booked activity, its saved quiz answer, and the exact 3/3 evidence. A newer 4/5 NetworkPolicy miss appeared as an alternative. After an explicit switch, a second restart reopened the edited policy draft on the same block date. A due review remained first, with its date preserved. Accepting and finishing the block increased and decreased the displayed total by 15 minutes. The fixtures used disposable accounts and moved only their test clock. Screenshots are under `work/coach-planned-block-{switch,full-week}-{desktop,mobile}.png`.
- **Existing accounts.** A disposable schema-8 account created by merged release `511496f` retained edited plan dates, a scheduled outage review, two unfinished coach sessions, a NetworkPolicy draft, and prior results after the version-9 upgrade. Its accepted block and evidence reopened on the next restart. The personal SSD app was backed up and restarted on loopback. All 15 existing account tables matched their pre-upgrade contents, the new booking table was empty, and the blocks API required sign-in.
- **API and build.** All 356 API tests passed on SQLite and PostgreSQL 17. The nine booking cases cover concurrent acceptance, account isolation, stale decisions, whole-week capacity, reopening a pinned quiz, due priority, and schema migration. The database runs emitted the existing Starlette test-client deprecation warning. TypeScript, generated API contracts, the production build, content validation and the content-upgrade suite passed.

### GitHub verification workflow

The PR #12 baseline took 13m 09s on GitHub, including 10m 05s for 72 browser tests on one worker. The revised workflow runs API and browser verification independently on pull requests and on pushes to `main`. Both browser workers use a production build compiled for the disposable backend. The 18 shared-account cases remain serial, and each of the 54 isolated cases retains a private API and SQLite database. The two scenarios tagged `@restart-web` also own the web process they restart.

Local discovery retained all 72 cases. The test launcher rejected a production build compiled for the personal API before starting any services. An intentional failure with a disposable page produced a Playwright trace, screenshot, and error context in the configured results directory. GitHub collects browser-step failure artifacts for seven days. See the pull request’s Actions run for hosted timing.

## Previous release — Coaching after a delayed outage recheck

The dashboard coach uses completed **Diagnose the outage** rechecks when choosing the learner’s next 15-minute activity. A first unassisted Service repair counts toward `troubleshooting-05`. A first unassisted NetworkPolicy repair counts toward `networking-02`. The coach reads the fault from the delayed case assigned to the learner because it can differ from the original incident.

### Decision rules

- An eligible due review comes first. The dashboard then addresses unresolved checkpoint or manifest misses before using passing results to choose practice.
- A 3/3 first check on a fresh variant without a hint counts as independent practice. Together with ordinary exercise results, this can shift the next activity toward an objective with less independent evidence. A hinted repair, an unhinted repair after a miss, and a repeat practice pass retain their own outcomes. When a later result and an earlier independent pass both explain the recommendation, the learner can open each exact saved result.
- An active dashboard session keeps its activity and explanation. The learner can switch when new evidence changes the recommendation, even when the suggested activity stays the same. Cross-objective recheck evidence applies to dashboard decisions. Objective-map coaching remains scoped to its subject.

New checks record the server time. For an older recheck without a timestamp, the coach uses the later of the scheduled day and the day the learner opened it. Exact submission time is unavailable for those records. Equal timestamps use outcome, assignment sequence and stable result ID. With mixed review history, a newer standalone checkpoint pass can become the main explanation while retaining its supporting delayed results.

### Verification

Verified locally on November 25, 2026.

- **Decision change.** With configuration already practiced, the dashboard initially chose NetworkPolicy. After a 3/3 independent delayed policy repair on a review offered for a Service incident, the next choice changed to Service troubleshooting. Tests also covered an ordinary NetworkPolicy review completed before or after the outage recheck, a newer standalone solution, and a newer unresolved manifest miss.
- **Desktop and mobile.** All 12 affected optimized Chromium scenarios passed at 1440 × 900 and 390 × 844 with touch emulation. Tests opened the exact 3/3 hinted, repeat and first unassisted results. After restarting the test API and reloading the browser, the saved decision and its links reopened. A later 4/5 NetworkPolicy miss offered an explicit switch to the saved manifest. Other checks covered due priority, objective-map scope and handoff for both incident types.
- **Previous release.** A disposable learner on merged release `c28015f` completed a delayed recheck and held an unfinished dashboard session. The updated app reopened the same activity and explanation. Switching showed the earlier release’s exact delayed result for the assigned fault. The original miss, repair, delayed grade, draft and schedule matched the previous release’s records.
- **Regression checks.** All 347 API tests passed on SQLite and all 347 passed on PostgreSQL 17. Both runs emitted the existing Starlette test-client deprecation warning. TypeScript, the production build and the content-upgrade suite passed. This slice uses the existing public API contract and database schema version 8. The SSD app restarted on loopback, served the home page and API health check, and required sign-in for the dashboard coach.

## Previous release — Three-day Diagnose the outage recheck

Verified locally on November 25, 2026. Repairing a missed original **Diagnose the outage** checkpoint now offers a different incident in three days. The offer cites the original missed finding, score and hint use. The learner can accept the suggested date, choose another, reschedule or skip. The original miss, original repair and delayed checks each retain their own saved results.

### Scheduling and scoring

- **One invitation per repair.** The original passing result identifies the invitation. Concurrent or repeated acceptance produces one scheduled review. The review appears on the dashboard and study plan. Its detail page can be read before the date. Opening the exercise when due pins the case, content revision and grading requirements to the account. Reopening or rescheduling retains the same assignment and draft.
- **One neutral ticket.** Both variants say “A reporting client cannot reach an API through its Service.” The dashboard and review title omit the cause. The server chooses the least-exposed delayed variant. Equal exposure uses a stable hash of learner ID and case ID, then case ID. Opening a variant counts as exposure even if the learner leaves before submitting.
- **Evidence and attribution.** The server awards one point each for diagnosis, a correct observation backed by an explicitly inspected snapshot, and the responsible YAML repair. The static result is labeled **manifest checked**. A first unassisted solution requires 3/3 on the first submission of an unseen variant without a requested hint. After a miss, the saved result identifies the next action. A later pass retains its hinted or unhinted repair outcome. Reusing an exposed variant earns repeat practice credit, with its hints and submissions still available. Delayed repairs do not create another invitation.
- **Coaching.** Dashboard sessions compare eligible ordinary and outage reviews by scheduled date and stable review ID. An unfinished activity stays selected unless the learner switches. Deferral affects that session. Cross-objective rechecks appear in dashboard coaching. Objective-map sessions continue to use their own subject’s reviews.

### Independently reviewed content

Both fixtures are revision 1 and use revision 2 of the checkpoint grader, which supplies the existing Service and NetworkPolicy checkers with the assigned case’s labels and ports. Original assignments retain grader revision 1.

| Case | Snapshot finding | Equivalent valid repair |
|---|---|---|
| `outage-03` | The retired Service selector matches no Pods. Its EndpointSlice is empty. The policy already admits the reporting client. | Select both ready API Pods with `component=ledger-api` or `plane=request` and preserve TCP forwarding from 8090 to 9090. |
| `outage-04` | The Service and EndpointSlice target both ready API Pods. The only ingress peer selects `client=exports`, excluding the reporter. | Admit same-namespace `client=reports` to the API group on TCP 9090 with an equivalent label selector. |

An independent review checked neutral wording, readiness, target references, Pod addresses, forwarding and peer scope. Its membership check agreed with the integrated grader on 240 Service selectors, including three valid selectors, and on ten NetworkPolicies, including three equivalent valid policies. The published SHA-256 digests are `7da2d28ecbe1aa89207ce0513c9549b22edd910863c5753bc6c75b7e4020916d` and `2db935f0300bfcb860958adb7887de2bc7db65487c8f5a081417e605d2122b62` in case order.

### Verification

- **Browser.** All 66 optimized Chromium scenarios passed. All ten checkpoint journeys also passed together on the development app. Both new journeys passed again on the final optimized build after adjusting mobile navigation spacing. Desktop used 1440 × 900 and mobile used 390 × 844 touch emulation. Each learner encountered both causes and earned a first unassisted 3/3, a 2/3 followed by a 3/3 hinted repair, and a 3/3 repeat. Tests covered duplicate acceptance, changing dates, skipping, mixed due ordering, scoped coaching, explicit switching, and reopening the original and delayed records. Screenshots are under `work/coach-outage-recheck-{first_unassisted,hinted_repair}-{desktop,mobile}.png`.
- **Full restart and prior release.** A disposable account created by merged release `78c6165` carried an unfinished dashboard lesson and a hinted 2/3 original miss into the upgrade. Two original repairs generated distinct invitations. On the scheduled day, the dashboard preserved the held lesson and offered the oldest review. The first delayed variant passed independently. The other was paused after a miss, hint and edited YAML. After restarting both the optimized web process and API, desktop and mobile reopened the exact review, draft, hint and results. Mobile submitted the resumed draft for a 3/3 hinted repair. A further restart reopened both final grades and the earlier miss on both screen sizes. Original results and scheduled dates matched. The test advanced only the disposable learner’s server clock.
- **API and packaging.** All 344 API tests passed on both SQLite and PostgreSQL 17. They cover concurrent scheduling and opening, previously exposed unfinished variants, same-date ties, direct access after rescheduling, pinned content after a revision change, and the schema 7 → 8 upgrade. Both database runs emitted the existing Starlette test-client deprecation warning. TypeScript, generated contracts, production build, content validation and the content-upgrade suite passed. The installable API wheel contains the recheck registry and both fixtures.
- **Personal SSD app.** After a private backup, the app restarted on loopback with schema 8 and an empty `outage_reviews` table. All prior learning and account records and signed-in sessions matched the backup. The session-table differences were confined to anonymous sessions. The home page and API health check succeeded, and a signed-out recheck request returned 401. Offers apply to repairs completed after the feature is installed. Earlier results remain accessible.

## Previous release — Checkpoint-to-coach handoff

Verified locally on November 25, 2026. A learner can open **Coach my next 15 minutes** from a saved **Diagnose the outage** result. The coach explains one action in a sentence with the checkpoint score. Its evidence link opens the exact submitted result. Returning from the result or the draft reopens the same coach session.

### Decision rules

1. A new session first offers its oldest eligible due review, with review ID breaking date ties. The dashboard considers both outage incidents. The Service map considers the selector incident for `troubleshooting-05`. The NetworkPolicy map considers the ingress incident for `networking-02`. The configuration map continues to use its own evidence.
2. Next, the coach reads the latest saved check in that scope, ordered by assignment sequence and checked draft revision. A newer miss wins over an earlier pass. For a miss, it uses the findings and feedback frozen at submission in the order below.

   | First missed finding | Learner action |
   |---|---|
   | Diagnosis | Compare the ready EndpointSlice targets with the intended API Pods. Both snapshots open together. |
   | Supporting observation | Inspect the supporting snapshot from the assigned case. The selector incident opens its EndpointSlice. The ingress incident opens its NetworkPolicy. |
   | Manifest repair | Reopen the account’s latest saved YAML for that run alongside the repair feedback from the exact submitted check. |

3. A preview records neither an inspection nor a hint. The learner can explicitly record the inspection to use it in the next check. A requested hint remains linked to the missed result that prompted it. Grades retain the **manifest checked** label.
4. After a pass, the existing objective rules select the next activity. An unresolved standalone manifest repair takes precedence over positive checkpoint evidence. Otherwise, the coach cites the exact first unassisted solution, repair with or without a hint, or repeat practice pass behind the recommendation.
5. An unfinished session keeps its selected activity and evidence until the learner accepts a switch. Checking the exact run already selected by a coach completes that coached step and advances it to the new finding or next activity. Replaying an old check returns the original result. Existing cases, lessons, snapshots, graders and schema version 7 are reused.

### Verification

- **Desktop and mobile.** All eight affected development-browser journeys passed together on Chromium at 1440 × 900 desktop and 390 × 844 mobile touch emulation. A Service check with correct diagnosis and observation but an incorrect selector reopened its 2/3 result and the learner’s later YAML edit. A 0/3 policy check opened EndpointSlice and Pods. Correcting the diagnosis opened the policy snapshot on the next handoff. Explicit inspection and a requested hint led to a 3/3 hinted repair. Tests also checked first unassisted and repeat result links, due-first ordering, session-only deferral and explicit switching in a scoped session.
- **Full restart and upgrade.** Merged release `bd7dde2` created a disposable account with an unfinished dashboard lesson, a first unassisted Service solution, and a 2/3 policy check followed by an edited draft. The upgraded dashboard preserved the lesson until the learner switched. After stopping and starting both the optimized web process and API, fresh browser contexts on both screen sizes reopened the same session, reason, preopened policy snapshot, saved YAML and result. The earlier Service result and policy workspace matched the original account records.
- **Content revision.** The repeatable upgrade test published a second case revision in a disposable registry. After restarting the API, the original assignment, draft, hint, frozen result, held dashboard activity, selected scoped handoff, review dates and study plan all matched.
- **Regression suite.** All 64 optimized Chromium scenarios passed. The eight checkpoint scenarios also passed together on the final optimized checkout. All 338 API tests passed on SQLite and PostgreSQL 17, including six handoff regressions covering historical retries and explicit evidence switches. Both database runs emitted the existing Starlette test-client deprecation warning. Generated contracts reproduced exactly, and TypeScript, the production build and content validation passed. Screenshots from the handoff journeys are in `work/coach-handoff-{service,policy}-{desktop,mobile}.png`. Browser QA used Playwright. A separate Codex in-app browser connection exited before opening the page.
- **Personal SSD app.** The updated app served its home page and API health check on loopback. The coach required sign-in, and all 15 SQLite table fingerprints matched before and after its restart. Browser grading used disposable accounts and local snapshots.

## Previous release — Diagnose the outage

Verified locally on November 24, 2026. **Diagnose the outage** is an optional dashboard checkpoint for `troubleshooting-05` and `networking-02`. The 15 minutes are a study budget. Both assignments open with the same ticket, “A reporting client cannot reach an API through its Service.” Learners inspect labeled Service, Pods, EndpointSlice and NetworkPolicy snapshots, choose a diagnosis and a supporting observation, and edit one resource.

### Case review and decision rules

| Published case | Distinguishing observation | Accepted repair |
|---|---|---|
| `outage-01` revision 1 | The ready endpoint targets the worker. The ingress policy already admits the reporting client. | A Service selector that matches both intended API Pods and excludes other workloads in the snapshot, while preserving identity and forwarding. |
| `outage-02` revision 1 | Both ready endpoints target API Pods. The sole ingress peer permits collectors on TCP 8080, excluding the reporting client. | An ingress policy that selects the API group, admits only same-namespace reporters on TCP 8080, and preserves policy identity and intended isolation. |

- **Publication.** An independent reviewer checked the Pod identities and readiness, Service-to-EndpointSlice membership, port mapping, policy scope, and exactly one fault per case. Independent grading checks covered 240 Service selectors and 11 NetworkPolicy submissions, including four equivalent policy repairs. Both cases use grader revision 1. The SHA-256 digests are `621d37b98cdf4b1fc5145492f20e59d4f1efe8fe51fc06c881452c6cc0d53fec` and `fb19ff90bd2eeb1c9daa1fe8654863fb049978b7f0cf468dfbd51fa096a0145a` in case order. The installable backend package contains the registry and both fixtures.
- **Assignment.** Starting or resuming reopens the latest run. After completion the learner can explicitly request the next one. The server chooses the least-exposed case for that account, using stable case ID to break ties. It pins the content and grader revision at assignment. The checkpoint runs independently of due-review ordering and scoped coach sessions.
- **Grading.** Each saved check awards one point for the diagnosis, one for a correct observation supported by an inspected snapshot, and one for a semantically valid repair. The server checks the supplied manifests locally and labels the result **manifest checked**. After a miss it recommends one action addressing the first missed dimension in that order. A requested hint belongs to the specific missed result. A first unassisted solution, unhinted repair, hinted repair and repeat pass have distinct outcomes. Each submission retains the evidence, selections, YAML and hints at the time of the check.

### Verification

- **Desktop and mobile.** All 60 browser scenarios passed on the development and optimized builds. Four checkpoint journeys exercised both cases on 1440 × 900 desktop Chromium and 390 × 844 mobile touch emulation. Correct diagnosis and evidence with a faulty Service repair scored 2/3. A valid policy repair with an incorrect diagnosis and observation scored 1/3. After resuming the exact edited draft and saved choices, both reached 3/3, with the policy pass attributed to a requested hint. Fresh passes, repeat credit, exact missed and successful bookmarks, and continued dashboard access to the due review and unfinished lesson were verified. Four optimized screenshots are retained under `work/coach-outage-{independent,hinted}-{desktop,mobile}.png`.
- **Full restart and previous release.** An account created by merged release `a0d9dd7` had an unfinished dashboard lesson, a due NetworkPolicy review, two scoped sessions, a scheduled configuration review, a completed Service review, practice history and earlier results. Twelve saved API views matched before and after checkpoint work. The upgraded account solved its first case independently, then paused the other with a missed result, a hint, and edited YAML. After both the optimized web process and API restarted, desktop and mobile reopened the exact assignment, saved choices, edited manifest, hint, and frozen results. Submitting the resumed draft on mobile earned a 3/3 hinted repair. A second full restart reopened that repair, the original miss and the independent pass on both sizes.
- **Content update.** The repeatable upgrade test published a second revision of an assigned case in a disposable registry and restarted the API. The active assignment still returned its original revision, snapshots, draft, hint and result. The prior coach session, reviews and study plan matched.
- **Backend and local app.** All 332 API tests passed on SQLite and PostgreSQL 17, including 29 checkpoint regressions. Coverage includes account ownership, concurrent assignment, stale drafts, retries, inspection-only rechecks, malformed YAML, equivalent repairs, frozen results, and version-6 migration. Both database runs emitted the existing Starlette test-client deprecation warning. Contract generation, TypeScript, optimized build, wheel build and content validation passed. After a private SQLite backup, the personal SSD app advanced to schema 7. The 12 preexisting data tables matched their pre-upgrade fingerprints and both new checkpoint tables were empty. The home page and API health check succeeded, and the checkpoint required sign-in.

## Previous release — Three-day Service review

Verified locally on November 24, 2026. After a coached repair of the inventory Service for `troubleshooting-05`, the coach offers a different routing incident in three days. The offer cites the failed requirement and recorded hint use. The learner can accept, pick another date, or skip. Repeated acceptance saves one account-owned review keyed to the original repair. Offers begin with qualifying repairs made after the worker-routing task is installed.

### Case and decision rules

- **Ticket.** The `ledger-gateway` Service in `billing` has three ready endpoints. Some requests reach `ledger-consumer`. The learner inspects the Service, Pod and EndpointSlice snapshots, diagnoses the broad selector and edits the YAML. The local server checks the diagnosis, Service identity and configuration, TCP forwarding from 8081 to 9090, and the selected Pods. The result is labeled **manifest checked**.
- **Independent content review.** Both intended HTTP Pods must match and the worker must be excluded. The reviewed fixture’s three ready endpoint targets, addresses and namespace agree with its Pods. Independent checks covered 48 selectors, including two equivalent exact repairs, six partial selections, seven worker-inclusive selections, 32 that matched no Pods, and one invalid empty selector. Exercise and grader revision 1 are published under `cka-service-worker-routing-followup`, SHA-256 `d1b776ee6d80b9b5e813f163e0af50fcf372c1bed0f9811a7375ed6729d7d526`. [Kubernetes Services](https://kubernetes.io/docs/concepts/services-networking/service/) · [EndpointSlices](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/)
- **Freshness and help.** The original and delayed tasks keep separate drafts, diagnoses, inspections, hints and immutable results. A fresh delayed pass requires the first submission to succeed, first opening on or after the scheduled date and later than the original repair day, and no earlier opening of this task through another invitation. Independent inspection of the current snapshots is allowed. Same-day and previously exposed first-check successes earn practice credit. A missed check recommends one edit. Requesting the additional targeted hint records help on that result. A subsequent pass is labeled as a hinted or unhinted repair.
- **Coach and schedule.** All three objectives participate in dashboard due-review ordering by scheduled date and then stable review ID. Map sessions stay on their objective. A learner can explicitly switch or defer a due review for that session. After completion the coach can cite the exact delayed result. A repeat preserves the earlier independent result, and a newer unresolved miss takes priority.

### Verification

- **Desktop and mobile.** All 56 browser scenarios passed on the development app and the optimized build. The four worker-routing journeys used 1440 × 900 desktop Chromium and 390 × 844 mobile touch emulation. Both sizes verified a hinted original followed by a fresh 4/4 delayed pass, and a delayed 3/4 miss followed by a 4/4 hinted repair. They covered duplicate acceptance, equal-date ordering across all three objectives, the scoped coach, saved review dates, reopening exact results in the same tab and a fresh tab, native Back, and canceling navigation with unsaved YAML. Four optimized-run screenshots are retained under `work/coach-service-review-{first_unassisted,hinted_repair}-{desktop,mobile}.png`.
- **Upgrade and full restart.** A synthetic account created by merged release `68c26c6` retained its study plan, practice history, scheduled configuration review, completed NetworkPolicy review, earlier results and pending hinted Service repair. On the upgraded app it earned a 4/4 first unassisted delayed pass, then saved a second review with a 3/4 miss, a requested hint and an edited draft. After restarting both the optimized web app and API, desktop and mobile reopened the scoped review with the exact YAML, diagnosis, and hint. Submitting the saved draft on mobile produced a 4/4 hinted repair. A second full restart reopened the fresh pass, original repair, delayed miss, and delayed repair by their exact IDs on both viewports. These tests advanced the disposable account’s clock to its scheduled dates.
- **Database, content and build.** All 303 API tests passed on SQLite and PostgreSQL 17. The 20 focused NetworkPolicy and Service review tests also passed on both databases after the final compatibility adjustment. Both suites emit the existing Starlette test-client deprecation warning. Content validation covered three immutable packs and eight active tasks. Generated contracts, TypeScript, the optimized build, and the repeatable content-upgrade check passed.
- **Personal SSD checkout.** The personal app restarted on its normal loopback address. Its home page and health check succeeded, the review endpoint required sign-in, and all 13 SQLite table fingerprints matched across restart. Browser grading used disposable accounts and local snapshots.

## Previous release — Three-objective coach

Verified locally on November 24, 2026. **Coach my next 15 minutes** on the dashboard chooses among application configuration (`workloads-02`), NetworkPolicy (`networking-02`) and Service troubleshooting (`troubleshooting-05`). The Service objective-map entry opens a separate account-saved session for the existing inventory Service case. Its lesson, practice questions, fixture and local grader are reused. The result retains the **manifest checked** label.

### How the coach chooses

1. A new dashboard session opens the oldest eligible due configuration or NetworkPolicy review. The stable review ID breaks equal-date ties. The objective-map coach stays on its selected subject. Service troubleshooting uses the original case.
2. An unresolved failure on the newest check for an exercise takes precedence over new practice, including when the learner previously passed that exercise. Among objectives with a miss, the stable order is configuration, NetworkPolicy, then Service troubleshooting. Within an objective, the latest outstanding miss comes first, with exercise ID breaking equal-time ties.
3. Otherwise the coach favors the objective with less independent practice. It first considers objectives without an independent pass, then those with a first unassisted original configuration or NetworkPolicy check, then those with a fresh independent delayed check or first unassisted Service case pass. Within the same group it considers untouched objectives, then those with a quiz or work in progress, then checked objectives in order of least recent manifest check. Equal choices use the stable objective order. A new account starts with the configuration questions.
4. The coach uses the saved Service score and failed requirement to explain a repair. The result link opens the frozen submission. The draft button opens the latest YAML and diagnosis. The coach and case editor share one hint per failed result. Inspecting a snapshot is independent investigation. Hinted repairs, repairs without a hint and repeat passes keep distinct outcomes, and a later repeat preserves earlier first-pass evidence.
5. Reopening an unfinished session preserves its chosen activity and offers an explicit switch when another takes priority. Dashboard and objective-map links carry the saved session ID. Owners can return from a historical result to the exact coach that opened it.

### Verification

- **Desktop and mobile.** All 52 Chromium browser tests passed on the development app and the optimized build. The coach journeys used 1440 × 900 desktop and 390 × 844 mobile touch emulation. Both sizes verified that a due review outranks a Service miss, the map stays scoped, a newer diagnosis miss wins over an earlier independent pass, and an unfinished activity requires an explicit switch. Both reopened the saved YAML, diagnosis, missed result and subsequent hinted repair across restarts. Eight focused production journeys passed on the final ranking and hint logic. Two more confirmed that inspecting one snapshot resumes the case with that inspection and zero checks. Six screenshots are saved under `work/coach-service-{newer-miss,scoped-repair,untouched}-{desktop,mobile}.png`.
- **Account upgrade and full restart.** A synthetic account created by the previous merged release (`00e10e7`) had an unfinished dashboard lesson, a separate NetworkPolicy session, a dated review, quiz history and a Service case with a 4/4 independent check followed by a 3/4 worker-selection miss. The upgraded dashboard kept the lesson until the learner accepted the switch. After both the optimized web server and API restarted, the dashboard and scoped sessions reopened the exact 3/4 result, its original feedback, the later edited YAML and saved diagnosis. The prior account views, including the review and study plan, matched.
- **SQLite and PostgreSQL 17.** All 290 API tests passed on each database. Coverage includes same-case successive misses, diagnosis and selector feedback, first and repeat checks, shared result-bound hints, scope isolation, and installations that have the two older coaches. Both runs emitted the existing test-client deprecation warning.
- **Publication and local app.** TypeScript, generated API contracts, the optimized web build, three immutable content packs, seven active exercises and the repeatable content-upgrade check passed. On restart, all 13 table fingerprints in the personal SSD database matched their pre-restart values. The local app served its home page and required sign-in at the coach endpoint. Grading uses local snapshots.

## Previous release — First coached Service troubleshooting case

Verified locally on November 24, 2026. **Restore endpoints for the inventory Service** opens from **Trace a Kubernetes Service to its Pods** and directly from `troubleshooting-05` on the CKA objective map. The map counts one troubleshooting case for that objective. The dashboard coach continues to choose between `workloads-02` and `networking-02`.

## Case and decision rules

The revision-1 ticket names two intended API Pods in namespace `study`. Learners choose which of three labeled snapshots to inspect, select a diagnosis, and edit the supplied Service YAML. All three ready Pods carry `app=inventory`. The original Service selector requires both `app=inventory` and `tier=backend`. None of the Pods has the latter label. The two API Pods have different `track` labels. The worker shares the blue track with one API Pod. The Service-associated EndpointSlice contains no endpoints.

| Observation in the submitted repair | Feedback or coaching action |
|---|---|
| No Pods match | Report the empty selection. A requested hint directs the learner to compare each Service selector label with the labels on a ready API Pod. |
| Only some intended Pods match | Report partial API coverage. The hint points to labels that differ between the two API Pods. |
| The worker matches, alone or alongside API Pods | Report the unintended workload. The hint asks the learner to compare the worker’s labels with those shared by both API Pods. |
| Both API Pods match and the worker is excluded | Award the selector requirement. A full 4/4 also requires the selector-mismatch diagnosis, preserved Service identity and ClusterIP configuration, and TCP forwarding from 80 to 8080. |
| A selector is invalid, or another requirement fails | Explain the affected requirement. A hint for the latest miss addresses one finding in order of Service structure or identity, forwarding, Pod selection, then diagnosis. |

The grader evaluates the conjunction of the submitted equality labels against same-namespace Pods in the supplied fixture. Both `{tier: api}` and `{app: inventory, tier: api}` pass. The result is labeled **manifest checked**. All grading runs locally and evaluates the supplied snapshot. [Kubernetes Services](https://kubernetes.io/docs/concepts/services-networking/service/) · [Service label selectors](https://kubernetes.io/docs/concepts/overview/working-with-objects/labels/#service-and-replicationcontroller) · [EndpointSlices](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/)

Independent inspection records the chosen snapshots once per account and fixture revision. A requested hint is tied to its failed result ID. A first successful check on this revision earns first-unassisted credit. A pass following a miss is recorded as a repair, with or without a requested hint since the previous pass. A further pass following a successful check earns repeat practice credit. Each result freezes the ticket, fixture, submitted YAML and diagnosis, inspections, hints and feedback as they stood at submission. Later inspections, hints and edits leave that record intact.

## Verification

- **Content and grading.** An independent review checked readiness, namespace, Service association, forwarding and membership against the Kubernetes documentation. A separate membership calculation agreed with the grader for 48 selectors, including 2 equivalent exact matches, 32 zero matches, 6 partial matches, 7 worker-inclusive matches and 1 invalid empty selector. The published SHA-256 is `803b51d409c23fdaa18c7af5ee2e432a52b9060141972b30c5ccaa8dfb58e02e`.
- **Desktop and mobile.** All 48 browser scenarios passed on the development app and the final optimized production build. The four new journeys used 1440 × 900 desktop Chromium and 390 × 844 mobile touch emulation. Each viewport covered a 4/4 first unassisted check after inspecting evidence, then a separate account with three distinct selector misses, one requested hint, and a 4/4 hinted repair. Both entry points, saved diagnosis, edited draft, exact result URLs and older feedback reopened across API restarts. Eight screenshots from the final production run are saved under `work/service-case-{snapshot,independent,targeted-hint,hinted-repair}-{desktop,mobile}.png`.
- **Previous release and full restart.** A synthetic account created with merged commit `0e43c1d` retained all eight captured account views across the schema-5-to-6 upgrade, including the dashboard and networking coach sessions, practice history, study plan, dated NetworkPolicy review and original checks. On the upgraded account, a new Chromium context reopened the exact missed and hinted Service results after restarting both the production web server and API. Its inspected evidence, hint, submitted diagnosis and later edited draft also matched.
- **Backend and publication.** All 281 API tests passed on SQLite and PostgreSQL 17, including 25 case-specific tests. The tests cover malformed YAML, selector membership, identity and forwarding, a diagnosis-only edit, first save, retry, concurrent hint requests, access controls, migration, and historical results after a fixture update. Both database runs emitted the existing test-client deprecation warning. Generated contracts, TypeScript, optimized build, three immutable content packs, seven active exercises and the repeatable content-upgrade check passed.
- **SSD account.** A private SQLite backup was made before restarting the personal app. Initialization advanced the schema version to 6 and added an empty case-progress table. The other 11 original tables matched their pre-upgrade fingerprints. The app home page and API health check succeeded, and a signed-out case request returned 401. Learner checks used disposable accounts.

## Previous release — Coaching after delayed reviews

Verified locally on November 24, 2026. The dashboard coach uses the learner’s saved results for application configuration (`workloads-02`) and NetworkPolicy (`networking-02`). The lesson, quiz, exercise and delayed-review viewers reopen account-owned snapshots. Content pack 3, the six local YAML exercises and their graders are reused.

## How the coach chooses one activity

| In priority order | Decision for a new dashboard session |
|---|---|
| Eligible review is due | Offer the oldest scheduled date, breaking ties by stable review ID. Link the original repair that prompted the review. For an already missed review, link its exact failed check and identify one requirement to fix. |
| Manifest requirement is unresolved | Check the latest draft revision for each original exercise and the configuration variation. A newer miss outranks an earlier pass and any quiz or completed review. Configuration wins across objectives at this priority. Within an objective, use the most recent unresolved check, then exercise ID for a time tie. |
| Only one objective has a fresh first unassisted delayed pass | Choose an activity on the other objective. A first success on a previously seen delayed task earns repeat practice credit. A delayed miss followed by a pass earns repair credit. A later repeat or repair preserves the independent first result and its link. |
| Both objectives have equivalent independent evidence | Choose the objective with no recorded practice or manifest check first, then the one with only quiz practice. An unfinished quiz counts as practice. If both have passing checks, revisit the objective whose latest passing original or variation check is older. Configuration wins an exact tie. |

A learner can inspect the result cited by the coach and return to the same session. The one-sentence reason and its evidence IDs are saved with the decision. A new higher-priority activity is offered as an explicit switch when the learner has unfinished work. Each objective-map coach filters its choices and evidence to the selected objective. On older saved sessions, an absent evidence list stays empty until a new decision supplies exact IDs.

## Verification

- **Upgrade and restart.** A synthetic account created with merged commit `4424359` earned a fresh 5/5 delayed NetworkPolicy pass and then a separate 5/5 repeat. Its older original NetworkPolicy check and newer original configuration check made the previous dashboard recommend networking. The updated coach selected configuration on that same account. Both delayed results reopened by their original IDs. The unfinished scoped networking activity, dated reviews, edited configuration draft, original and delayed workspaces, practice history and study plan survived restart.
- **Full app restart.** Chromium opened the fresh result from the dashboard. After stopping and restarting both the production web server and API, a new browser context with the saved sign-in reopened the same result URL, returned to the same coach session and opened the separate repeat. All ten captured account views matched the previous release, including review dates, draft text and versioned results.
- **Desktop and mobile.** All 44 browser scenarios passed on the optimized production build and on the development app. The coaching journeys used 1440 × 900 desktop Chromium and 390 × 844 mobile touch emulation. They established the dashboard’s choice before and after the delayed pass, opened the exact saved quiz, reviewed separate repair/repeat results, and switched from unfinished configuration work to a newer 4/5 NetworkPolicy miss. The miss reopened the learner’s edited draft. Eight screenshots record the choice, newer miss, repaired pass and repeat on both viewports in `work/coach-after-review-{choice,newer-miss,repaired,repeat}-{desktop,mobile}.png`.
- **Server.** All 256 API tests passed on SQLite and all 256 passed on isolated PostgreSQL 17. Five new regressions cover the shift in both directions, same-time fresh and repeat evidence, stable equivalent-evidence ordering, repaired versus independent credit, missed requirements, explicit switching and restart. Both suites emitted the existing Starlette test-client deprecation warning.
- **Content and build.** Contract generation, TypeScript, the production build and validation of three immutable packs and six active exercises passed. The content-upgrade test reopened saved attempts, dated reviews, exercise drafts and both coach scopes across API restarts. YAML grading stays local and retains the **manifest checked** label.
- **Personal SSD installation.** The web app and API restarted on schema 5. Read-only fingerprints of all 12 account database tables matched before and after restart. The home page and health check succeeded, and the signed-out coach request returned 401. Grading and browser checks used disposable accounts.

## Previous release — Delayed NetworkPolicy reviews

Verified locally on November 24, 2026. After a coached repair of the original NetworkPolicy, CloudForge offers a review three calendar days later. The offer identifies one failed requirement and records whether the learner requested a coach hint. Each accepted invitation belongs to the account and uses the original repair result ID. Accepting twice creates one review. Learners can choose a date, reschedule, skip, or defer a due review for the current session.

## Selection and evidence

| Situation | Verified behavior |
|---|---|
| Configuration and NetworkPolicy reviews are due | The dashboard chooses the oldest scheduled date across both objectives, then the lowest stable review ID when dates tie. Each objective-map coach offers and selects only its own objective’s reviews. |
| A learner has unfinished work | The existing activity stays selected. Switching opens the exact review. Deferral restores the underlying activity, survives restart within the session, and retains the scheduled date. |
| The delayed policy is new to the learner | A successful first check can earn a first unassisted delayed pass. Prior exposure to the reporting Deployment still allows a fresh first policy check. Opening the same delayed policy through another invitation makes a later first-check success a practice pass. |
| A check misses a port | The learner reopens the saved draft with one action about ingress protocol and port. After repair, the first 4/5 result and later 5/5 result both reopen independently of the original coached repair. All three keep the **manifest checked** label. |

## Independent assessment review

The revision-1 task **Restrict ingress to the metrics Pods** uses destination `component=metrics`, source `caller=collector` within `study`, and TCP port `9090`. Five requirements cover resource identity, destination selection, ingress-only isolation, allowed sources and allowed ports. An independent review checked the task against the Kubernetes descriptions of policy isolation, additive ingress rules, peer namespaces and selector equivalence. The grader evaluates the submitted policy locally. Live-cluster enforcement is outside the assessment. [Network Policies](https://kubernetes.io/docs/concepts/services-networking/network-policies/) · [Labels and Selectors](https://kubernetes.io/docs/concepts/overview/working-with-objects/labels/)

All 33 independent grading cases passed. They covered equivalent selectors and split peer sets, explicit or implicit TCP, broader and narrower permissions, old labels and ports, malformed documents, and rejection of each task’s correct manifest by the other task’s grader. The published definition SHA-256 is `f44f72dc7d8a25de42a5cc2bdf2d43a3727e2ba87cf9ecc14c58cdcb291c6f43`. The template is available through the scheduled review workspace. The objective map continues to count one directly mapped NetworkPolicy exercise.

## Account continuity and release verification

- **Previous-release account.** The merged executable at `00b0bff` saved a completed configuration review with two checked results, a second failed configuration review with a later draft edit, a future accepted configuration review, a dated quiz review and a hinted original policy draft. Two updated API processes reopened the captured configuration review IDs, dates, draft text, grades, result snapshots, plan and practice history. Completing the prior policy repair on the updated app created one NetworkPolicy offer. Its acceptance and checked source result survived restart.
- **Desktop and mobile.** All 42 browser tests passed on the development app and the optimized production build. Chromium covered 1440 × 900 desktop and 390 × 844 mobile touch emulation. The new journeys exercised scoped offers, mixed date and ID ordering, explicit switching, duplicate acceptance, rescheduling, skipping and session-only deferral. A delayed check used an unseen task after completing a configuration review. A separate learner missed the port, reloaded the exact draft after an API restart and passed after repair. A subsequent invitation for an already seen policy earned practice credit. Six production screenshots are under `work/coach-network-review-{offer,repair,pass}-{desktop,mobile}.png`.
- **Server and content.** All 251 API tests passed on SQLite and all 251 passed on isolated PostgreSQL 17. Both runs emitted the existing Starlette test-client deprecation warning. Public contract generation, TypeScript, the production build and content validation passed. The repeatable content-upgrade test installed the sixth exercise into an existing pack-3 installation and reopened both saved coach scopes. The three immutable packs passed validation.
- **Personal SSD app.** The updated app restarted on schema 5. Read-only fingerprints of all 12 database tables matched across activation. The local home page and health check returned success, and a signed-out request for saved reviews returned 401. All learner verification submissions used disposable accounts.

## Previous release — Two-objective 15-minute coach

Verified locally on November 24, 2026. The dashboard coach chooses between application configuration (`workloads-02`) and NetworkPolicy (`networking-02`). Each objective-map entry starts or resumes its own scoped session. Every recommendation names one activity and gives a one-sentence reason based on that account’s saved evidence.

## Dashboard decision order

| Priority | Decision |
|---|---|
| 1. A configuration review is due | Open the earliest eligible scheduled date, using the review ID for a date tie. Cite the date and original repair. |
| 2. A manifest still misses a requirement | Use each exercise’s latest checked result. Open the saved draft and identify one failed requirement, even if the learner passed the quiz. Within an objective use the most recent unresolved check, then the exercise ID. |
| 3. An objective has no recorded practice or manifest check | Start its five-question diagnostic. With no history on either objective, explain the tie and start with application configuration. |
| 4. An objective has quiz evidence only | Resume an unfinished diagnostic or use the saved score and lesson activity to choose the next exercise, lesson, or diagnostic. |
| 5. Both objectives have successful manifest checks | Recommend practice on the objective whose latest successful check is older. Include its date. |

Application configuration wins equal objective ranks, including equal timestamps for the refresher. Returning through an entry retains its unfinished activity and the coach offers an explicit switch when a different activity becomes eligible. Scoped activity links carry the saved session ID. The first compatible dashboard or workloads entry can resume the active configuration session from the previous release.

## NetworkPolicy evidence

The coach reuses the published NetworkPolicy lesson, five practice questions, account draft and local five-requirement grader. A 5/5 quiz next to a 4/5 manifest with an overly broad ingress source leads back to the policy editor. Its hint directs the learner to the ingress rule’s source Pods and namespaces. Hints are recorded against the failed result and follow that repair across entry points. A successful first check without a coach hint, a repair with or without a hint, and a repeated practice pass have distinct outcomes. The learner can reopen the frozen **manifest checked** result. This exercise checks YAML locally and does not measure cluster enforcement.

## Verification

- **Desktop and mobile.** The full 36-test browser suite passed in development and against the optimized production build. Chromium covered a 1440 × 900 desktop and a 390 × 844 touch-emulated mobile viewport. Both sizes exercised cold-start ties, keeping an unfinished dashboard activity, explicitly switching to the saved NetworkPolicy draft, a targeted hint and repair, and a first unassisted pass. The same account received the policy repair while its configuration review was still in the future and the exact configuration review once due. Both entry points reopened their original activities after an API restart. After one configuration quiz answer was saved, a new dashboard session chose untouched NetworkPolicy practice. The original configuration attempt retained its ID, deadline and selected answer. The browser also verified the oldest-successful-check fallback and preserved plan dates, results and practice history. Four production screenshots are under `work/coach-two-objective-{recommendation,first-pass}-{desktop,mobile}.png`.
- **Upgrade from the merged release.** A disposable owner on `c7283ee` saved a configuration quiz, a dated quiz review, an accepted configuration follow-up, three manifest results, an unfinished worker draft, and an edit to a failed NetworkPolicy draft. The new dashboard retained the old session ID and worker activity. The networking map opened the policy repair in its own session. A second API process reopened both decisions. Starting a new dashboard session selected the exact due review. Comparisons of the captured account data included dates, manifests, grades and result IDs. A separate visible-browser walkthrough opened the old account’s exact dashboard review and policy draft at both screen sizes.
- **Server and release.** All 244 API tests passed on SQLite and all 244 on isolated PostgreSQL 17. Ten added cases cover scoping, restart, cross-session hint attribution, first and later passes, fallback ordering, unresolved variation repair, legacy session adoption and live versus expired quiz recovery. The existing Starlette test-client deprecation warning appeared. Contract generation, TypeScript, the production build, content validation and the real pack 1 → 2 → 3 upgrade passed. The upgrade check now also compares independent dashboard and NetworkPolicy sessions across restart.
- **Personal SSD installation.** The app restarted on schema 5. The first restart preserved all 12 table fingerprints. After the final restart, all 11 tables outside authentication sessions still matched, including users, drafts, grades, coach sessions and plan dates. The authentication-session table contained one anonymous browser session and its fingerprint changed. The home page returned 200, the health check passed, and a signed-out dashboard-coach request returned 401. Learner verification used disposable accounts.

## Previous release — Due reviews in the 15-minute coach

Verified locally on November 24, 2026. A new **Coach my next 15 minutes** session for `workloads-02` recommends the owner’s oldest due configuration review before new practice. The recommendation gives its scheduled date and the evidence from the original repair, including the score and whether the learner requested a hint. It opens that review’s own workspace.

| Situation | Learner experience |
|---|---|
| Several reviews are due | Earliest scheduled date first, then ascending stable review ID for equal dates. Offered, future, skipped and completed reviews are excluded. |
| The learner resumes unfinished work | The current activity remains primary. The learner can explicitly switch to the due review or keep working. This also applies when an earlier-ranked review becomes eligible during a review already in progress. |
| The learner leaves the review for another session | The review keeps its date and results. Deferral survives a restart of this session. A new session can recommend it again. |
| The learner changes the date | Only the selected review changes. An unfinished review retains its saved draft, failed result and recommendation when rescheduled. |
| A check misses a requirement | The coach identifies one action tied to the failed requirement and reopens the exact draft. |
| A check passes | The coach shows the recorded outcome, links to the frozen result and selects the next eligible review or returns to the regular activity. Fresh first passes, repaired passes and practice passes use the existing assessment rules. |

## Verification

- **Previous-release restart.** The committed app at `ae7a8bc` saved two same-day reviews, four original manifest results, a scheduled practice review and an unfinished transfer draft for a disposable owner. The updated app resumed the same transfer session and offered the lower-ID review as a switch. A new session selected that exact review. Deferral survived a second API startup and expired when the learner ended the session. The original plan, review dates, results, history and draft matched their captured values.
- **Desktop and mobile.** All 30 browser journeys passed in development and against the production build. Visible Chromium covered desktop at 1440 × 900 and touch emulation at 390 × 844. On both sizes, learners rescheduled the oldest of several overdue reviews, deferred another through a real API restart, and reopened it in a new session. A first unassisted pass advanced to the remaining eligible review. A separate learner kept an unfinished original draft, explicitly switched to a due review, missed a Secret key, and reopened the exact failed draft after restart. Repairing it earned 6/6, showed a repaired outcome, and preserved the first check. The tests compared existing study-plan entries and prior results and used a disposable server clock to advance the calendar. Six production screenshots are saved under `work/coach-due-{oldest,switch,outcome}-{desktop,mobile}.png`.
- **Server and release checks.** All 234 API tests passed on SQLite and all 234 passed on isolated PostgreSQL 17. Five new cases cover ordering and exclusions, explicit switching, session-only deferral, rescheduling a failed check, competing commands, and content installations without the delayed exercise. The existing Starlette test-client deprecation warning appeared on both databases. The generated contracts, TypeScript check, production build, content validation, cross-release content upgrade and whitespace checks passed.
- **Personal installation.** The SSD app restarted on schema 5. A read-only comparison of all 12 database tables matched before and after activation. The home page loaded, the health check returned OK, and the coach required sign-in. All learning activity used disposable test accounts.

## Previous release — Coach-scheduled follow-up reviews

Verified November 24, 2026. After a coached repair on `workloads-02`, CloudForge offers a review three calendar days after the repair. The offer cites the source task, how many requirements the learner met and whether they requested a coach hint. The learner can accept the suggested date, choose another date, or skip. Accepted reviews appear on the dashboard and study plan, including accounts without a generated lesson schedule. Each link opens the review for that specific repair.

| Delayed check | Recorded outcome |
|---|---|
| First check meets all six requirements on a genuinely fresh delayed task | First delayed check passed without a coach hint |
| Same-day pass, or the account previously saw this task in another review | Practice pass |
| First check misses a requirement | One action tied to the finding, plus a link to the saved draft |
| A subsequent check meets all requirements | Passed after repair, with the original failed result still available |

Freshness uses exposure recorded by this installation. The server gates the task until the accepted date, follows the host’s local calendar and records the first opening even if the learner leaves without submitting. Moving an already opened task to a later date cannot turn it into fresh delayed evidence. The original repair, immediate worker variation and delayed review each retain their own checked results. Repeated scheduling requests share the original repair ID and keep a single review. Existing lesson dates and quiz reviews remain independently editable.

## Content and verification

- **Independent assessment.** The reporting Deployment and regular container are named `reporter`. Its `EXPORT_TOKEN` variable reads the `export-token` key from the `report-access` Secret in namespace `study`. The supplied value is `cloudforge-demo-only`. The editor explains that drafts and submitted YAML are saved to the account. A separate reviewer checked the instructions, notice and six requirements, then ran 26 grader cases covering equivalent representations and orders, incorrect references, malformed input, and rejection of the correct reporting manifest by the two older graders. The task and grader begin at revision 1. The task definition SHA-256 is `e62c871281fc2acdffc9a611e1f5e4c0f227453cfac2e7772c4dd9d3b2ea72bb`. [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/) · [Using Secrets in containers](https://kubernetes.io/docs/tasks/inject-data-application/distribute-credentials-secure/) · [Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- **Prior-release upgrade.** The previous committed app (`16daae5`) saved a 5/5 quiz, a separately scheduled quiz review, a 5/6 original Secret check, a 6/6 hinted repair and a 6/6 immediate variation. The schema-5 app recovered the offer from that saved repair. Two identical acceptance requests produced one review, and rescheduling it preserved all existing plan entries and dates. Another API process reopened the identical review, coach session, exercise workspaces, practice history and checked result snapshots.
- **Desktop and mobile.** All 26 browser journeys passed against both the development app and the production build. Visible Chromium covered desktop at 1440 × 900 and touch emulation at 390 × 844. On both sizes, independent accounts exercised a 6/6 first delayed pass and a wrong referenced key that scored 5/6 before a 6/6 repair. The journeys covered choosing the suggested or a different date, skipping, deduplication, rescheduling, dashboard and plan links, and reloading the exact first result after restart. A test-only server clock advanced five days, with real API restarts and sign-in. Six production screenshots are saved under `work/coach-followup-{date,repair,pass}-{desktop,mobile}.png`.
- **Server and build.** All 229 API tests passed with SQLite and all 229 passed with an isolated PostgreSQL 17 database. Coverage included concurrent accepts, replay on another day, blocked early access, repeated final checks, prior exposure without a submission, and migration of earlier repair evidence. Both suites emitted the existing Starlette test-client deprecation warning. The production build, TypeScript check, public API generation, content validation, content-upgrade test and whitespace checks passed. Content validation reported three immutable packs and five active exercise definitions.
- **Personal installation.** Before upgrading the SSD database, a private SQLite backup passed its integrity check. After migration, all prior rows in the ten existing account and learning tables matched the backup. The local home page and health check loaded, and the follow-up endpoint required sign-in. All test activity used disposable accounts.

## Previous release — Coach my next 15 minutes

Verified November 24, 2026. The dashboard and the `workloads-02` objective row open an account-saved coach for **Supply application configuration using ConfigMaps and Secrets**. Each recommendation names one next activity and gives a sentence explaining the evidence behind it. Learners can open that activity, switch to another or end the session. Fifteen minutes is a suggested study budget. The existing timed practice and saved manifest editors keep their normal behavior.

| Learner evidence | Coach action | Result recorded |
|---|---|---|
| No submitted configuration quiz | Open the existing five-question diagnostic | The submitted score informs the next decision |
| Latest quiz at least 4/5 and an original manifest misses a requirement | Reopen that exercise’s current saved draft and offer one hint tied to the failed requirement | The session records each hint revealed and whether the successful repair followed a hint |
| A learner returns after a successful coached repair | Resume and offer the worker Deployment variation | The session distinguishes a first successful unassisted check on a fresh task from a later successful retry |

A score below 4/5 directs the learner to the configuration lesson. A strong quiz with no original manifest check leads to the original Secret exercise. The rules use the signed-in owner’s submitted quiz and frozen manifest feedback. Redirecting, ending, or resuming coaching preserves existing study-plan entries and exercise histories. Local scoring evaluates manifests without running a cluster. “Unassisted” refers to assistance recorded by this coach.

## Independent assessment and verification

- **Reviewed variation.** The worker exercise requires a Deployment and regular container named `worker`. Its `QUEUE_TOKEN` environment variable reads `queue-token` from `worker-credentials` in namespace `study`. Its only supplied Secret value is `cloudforge-demo-only`. The account-storage notice appears before the editor. A separate reviewer tested 25 cases covering equivalent document orders and encodings, namespace, names, container, key, incorrect sources, literals and malformed input. The task and grader are revision 1 with definition SHA-256 `dbfcba735216c4cc03f1623d44ddb5d252a491b1054b957baaeab46785d119c8`. It has its own draft and checked history. Learners reach it through coaching, keeping the objective row at one direct lesson, five questions and two instructional exercises. [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/) · [Using Secrets in containers](https://kubernetes.io/docs/tasks/inject-data-application/distribute-credentials-secure/) · [Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- **Real upgrade and restart.** The prior schema-3 executable saved a 5/5 quiz, a scheduled review, three original exercise results and three later draft edits for a disposable owner. After migration the coach identified the 5/6 Secret check and reopened the repair path. A requested hint, its count, the reason, target and session revision matched across API restart. The prior attempt, plan entries, drafts and checked histories matched their original records. The repeatable content-upgrade command also published revisions 1 through 3 and reopened a saved diagnostic decision.
- **Desktop and mobile.** All 22 journeys passed against both development and production. Visible Chromium covered desktop at 1440 × 900 and touch emulation at 390 × 844. Each device used a disposable account and a real API restart to verify the no-history diagnostic, redirect and end, the saved-draft repair, a requested hint, and the return to an independent variation. The repaired original and the variation each earned 6/6. The final page identified the assisted repair and the first unassisted check separately. The old manifest result and scheduled review reopened. Six screenshots are saved under `work/coach-{diagnostic,repair,outcome}-{desktop,mobile}.png`.
- **Server and build.** All 217 API tests passed with SQLite and all 217 passed with PostgreSQL 17. The suites emitted the existing Starlette test-client deprecation warning. Cases include stale revisions, competing sessions, prior variation results, retry attribution, and returning across sessions after requesting a hint. Content validation checked three immutable packs and four exercise definitions. The generated contracts, TypeScript check, production build and whitespace check passed.
- **Personal installation.** Before activating schema 4, the SSD database was backed up with SQLite and the backup passed its integrity check. After migration all prior rows across nine account and learning tables matched the backup. The new `coach_sessions` table was present, the app was healthy on loopback and its coach endpoint required sign-in. All test submissions used disposable accounts.

## Previous release — CKA content pack revision 3

Published and verified locally on November 24, 2026. **Supply application configuration using ConfigMaps and Secrets** is a 15-minute lesson for `workloads-02`. On desktop and mobile the objective map shows **1 directly mapped lesson, 5 practice questions and 2 configuration exercises**. The catalog now has **8 lessons, 40 concept questions and 3 graded exercises**.

The learner chooses a resource for a setting, locates the consuming container and its environment variable, and follows the reference to the resource name, Pod namespace and exact key. The examples use only `cloudforge-demo-only` for the Secret. Both the new lesson and the Deployments lesson open the existing ConfigMap and Secret exercises. Each exercise keeps its own account draft and versioned **manifest checked** history.

## Editorial review and publication

- An independent Codex reviewer checked the lesson, five original prompts, all 20 answer choices, five scoring keys and five explanations against the cited Kubernetes documentation. The review covered resource choice, access to sensitive data, container scope, same-namespace references and case-sensitive keys. Each worked example paired with the lesson’s Deployment earned 6/6 in its existing local grader. [Kubernetes ConfigMaps](https://kubernetes.io/docs/concepts/configuration/configmap/) · [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/) · [Using Secrets in containers](https://kubernetes.io/docs/tasks/inject-data-application/distribute-credentials-secure/)
- The lesson ID is `cka-application-configuration`. The five items use the same prefix with suffixes `-q01` through `-q05`. All six assets begin at revision 1. Publication validated the approved review, curriculum pin, asset revisions, objective mappings and exercise references before updating the active index. Tests rejected unknown, duplicate and malformed exercise links without publishing a file or changing the index.
- The published pack SHA-256 is `ce5dbdbe5c98b9a34e8ad7b3c98406e3225ff96f3b27462f5d925425eefe94a0`. Validation found three immutable packs and three active exercises. The two earlier pack files matched their committed bytes. The seven earlier lessons and 35 questions also matched their definitions in the new pack.

## Account continuity and learner verification

- **Previous executable.** A disposable owner used the committed revision 2 app (`3c19107`) to submit practice, schedule its review, save an answer in a second active attempt and earn 5/5, 6/6 and 6/6 on NetworkPolicy, ConfigMap and Secret. The owner saved an additional ungraded edit on each exercise. Two new revision 3 API processes reopened the same database. The attempts, history, review entries, drafts, submitted manifests, scores, feedback, timestamps and revisions matched the captured originals. The comparison excluded the current server clock and catalog-dependent plan warnings.
- **Repeatable upgrade.** `npm run test:content-upgrade` published revisions 1, 2 and 3 in a disposable registry. It compared prior practice and exercise records after publication and again after a restart. The test also confirmed the objective changed from 0 lessons, 0 questions and 2 exercises to 1 lesson, 5 questions and 2 exercises.
- **Desktop and mobile.** All 18 browser journeys passed against both the development app and the production build. Visible Chromium at 1440 × 900 and mobile touch emulation at 390 × 844 exercised both lesson entry points and verified the map counts. The desktop learner submitted five correct answers for 5/5. The mobile learner deliberately missed one and received 4/5. Both reviewed the server’s explanations after submission. Six local screenshots are saved in `work/pack3-{objective,lesson,result}-{desktop,mobile}.png`.
- **Release checks.** All 203 API tests passed with SQLite and all 203 passed with isolated PostgreSQL 17. Both runs emitted the existing Starlette test-client deprecation warning. TypeScript checking, the production build and regenerated public contracts passed. The active-attempt response withheld scoring keys and explanations, and none of the five new explanations appeared in the seven public production JavaScript chunks inspected.
- **Local installation.** The SSD app restarted on loopback using its existing schema-3 database. Its health check and home page returned success and the new lesson endpoint required sign-in. All verification submissions used disposable accounts.

## Previous release — Secret-backed Deployment exercise

Verified November 24, 2026. **Configure a Deployment from a Secret** is available from the Deployments lesson and CKA objective `workloads-02`. The objective map shows **Exercise only**, with **0 directly mapped lessons, 0 practice questions and 2 configuration exercises**. Both the ConfigMap and Secret exercises are accessible from that row. The catalog contains seven lessons, 35 practice questions and three configuration exercises.

## Learner experience and grading

The notice above the YAML editor tells learners to use only `cloudforge-demo-only` because drafts and submitted YAML are saved to their account. The editor includes this notice in its accessible description. When the learner checks a draft, the account history preserves the notice, original task, submitted YAML, score, feedback and exercise and grader revisions under **manifest checked**.

The local server grades one Secret and one Deployment in either document order. It accepts the supplied text in `stringData` and the equivalent standard base64 bytes in `data`. When both contain the key, `stringData` supplies the effective value. Six findings cover the resource pair and selector, namespaces, Secret name and type, key and effective bytes, the target container and its environment variable, and the reference between the resources. Feedback identifies incorrect names, keys, namespaces, container placement, a literal value, or use of `configMapKeyRef`. The server reads the submitted fields locally. It does not contact a cluster or execute a workload. [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/) · [Using Secrets in containers](https://kubernetes.io/docs/tasks/inject-data-application/distribute-credentials-secure/)

## Review and verification

- **Reviewed content.** An independent Codex reviewer approved the instructions, storage notice and six requirements, and exercised 44 grading cases. These included reversed document order, both representations, conflicting keys, malformed base64, and specific reference failures. The reviewed `cka-secret-deployment` definition and grader are revision 1. The definition SHA-256 is `3716352ec8c2cb4f418b01542c1c2538e8a30d4a55031243c997ff52cbb98f09`.
- **Upgrade from the previous app.** On commit `ba04a4d`, a disposable owner earned 6/6 on ConfigMap and 5/5 on NetworkPolicy, then saved a different ungraded edit for each. Two fresh processes running the updated app reopened both old workspaces and complete results with identical YAML, scores, feedback, timestamps, revisions and histories. The new Secret draft persisted independently. Database schema 3 served both releases.
- **Repeatable restart test.** `npm run test:content-upgrade` installed the third exercise over a two-exercise catalog, saved and checked a Secret draft, restarted the API, and compared all three tasks’ saved work. Its earlier checks for practice attempts and scheduled reviews also passed.
- **API and publication.** All 198 tests passed with SQLite and all 198 passed with an isolated PostgreSQL 17 configuration. Both emitted the existing Starlette test-client deprecation warning. Content validation checked two immutable packs and three active exercises. The shared API definitions, TypeScript check and production build passed.
- **Browser QA.** All 16 journeys passed in development and against the production build. Visible Chromium covered a 1440 × 900 desktop and a 390 × 844 emulated mobile touch screen. Both followed the map and lesson links, checked the notice, restored a saved draft after sign-in, reopened an earlier failed check, and preserved the original YAML and notice. The desktop used Secret-first plain text and the mobile test used Deployment-first base64. Both earned 6/6. The notice and result screenshots are in `work/secret-notice-{desktop,mobile}.png` and `work/secret-result-{desktop,mobile}.png`.
- **Local installation.** The SSD app restarted with its existing database. Its health check returned OK, the home page loaded, and the exercise endpoint required sign-in. All grading and browser test submissions used disposable accounts.

## Previous release — ConfigMap-backed Deployment exercise

**Configure a Deployment from a ConfigMap** is available from the Deployments lesson and from CKA objective `workloads-02`. The objective map shows **Exercise only** with **0 directly mapped lessons, 0 practice questions and 1 configuration exercise**. The task covers the ConfigMap portion of this objective. The active catalog now contains seven lessons, 35 questions and two configuration exercises.

## What the task checks

The learner submits two YAML documents, a ConfigMap and a Deployment, separated by `---` in either order. The server identifies the resources by kind and follows `APP_LOG_LEVEL` on the `api` container to `app-settings.data.LOG_LEVEL`. Six findings cover resource structure and the Deployment selector, explicit namespaces, ConfigMap name, text key/value, the container environment entry, and the reference between the resources. A literal `info` earns feedback explaining how to read the supplied value through `valueFrom.configMapKeyRef`.

The task uses the existing account draft editor and **manifest checked** history. Results preserve the original submitted YAML, score, requirement labels, feedback, and exercise and grader revisions. Both releases use database schema 3. All checking happens locally. The score covers the named requirements, without performing full Kubernetes admission, fetching an image or running a rollout.

## Review and verification

- **Content and grader review.** A separate Codex workstream reviewed the actual revision-1 prompt and rubric and exercised 39 submission variants. These included reversed document order, selector expressions, an additional container, a sidecar-only variable, mismatched names or namespaces, absent or incorrect keys, mixed or hard-coded sources and malformed YAML. The reviewed definition for `cka-configmap-deployment` has grader revision 1 and SHA-256 `6b817c65acf8c92ee89bb0809f992fd1dd76fce004bb4d7832db8c1a0db075f2`. [Kubernetes ConfigMaps](https://kubernetes.io/docs/concepts/configuration/configmap/) · [ConfigMaps in Pods](https://kubernetes.io/docs/tasks/configure-pod-container/configure-pod-configmap/) · [Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- **Existing NetworkPolicy work.** A disposable owner using the previous committed app (`e0b1987`) saved a 5/5 NetworkPolicy result and then saved another edit to the draft. The updated app opened the same database. After two API restarts the prior workspace, draft, timestamps, history, submitted YAML and complete result matched the originals field for field. The new exercise saved its own independent result. The NetworkPolicy definition and its registered digest remained unchanged.
- **Repeatable release check.** `npm run test:content-upgrade` starts with only the original exercise, saves NetworkPolicy work, then installs the published ConfigMap task and verifies the saved records. It also restarts the API and reopens records for both exercises after a fixture-only NetworkPolicy revision change.
- **Backend.** All 144 tests passed with SQLite and all 144 passed with an isolated PostgreSQL 17 database configured. The suite adds 42 cases, including both document orders, equivalent selectors, unrelated container settings, incorrect or missing reference fields, hard-coded text including an empty literal, invalid document pairs, publication references and independent objective counts. Filesystem-only and explicitly SQLite-specific tests run the same way in both configurations. The existing test-client deprecation warning appeared in both runs.
- **Desktop and mobile.** All 14 browser journeys passed against both the development app and the production build. Production verification used visible Chromium at 1440 × 900 on desktop and touch emulation at 390 × 844. The new journeys opened the task from the map and lesson, restored account drafts after signing in, checked broken references and literal values, earned 6/6 with the two document orders, and reopened the original submitted text and feedback after a later result. The prior NetworkPolicy work remained accessible. Six local screenshots cover the objective row, draft and result on both layouts under `work/configmap-{objective,draft,result}-{desktop,mobile}.png`.
- **Release checks.** Content digests, generated API contracts, TypeScript, the production build and the whitespace check passed. The SSD app restarted on schema 3, returned a healthy response and required sign-in for the exercise workspace.

## Previous release — first graded CKA configuration exercise

**Restrict ingress to the API Pods** is available from the NetworkPolicy lesson and objective `networking-02`. The exercise adds one configuration task to the seven lessons and 35 concept questions in pack 2. The objective map shows the three counts separately. A saved check can be reopened from the exercise’s **Saved checks** list or its result URL.

## What the learner can do

- Write one NetworkPolicy for the `study` namespace, save the YAML to the signed-in account and resume it after leaving. The editor can save outstanding edits when the learner selects **Check manifest**. A stale save preserves the local text and lets the learner compare it with the account draft.
- See a **manifest checked** result with five findings covering resource identity, destination selection, traffic direction, allowed sources and ports. Invalid YAML receives a diagnostic. A failing policy remains available for comparison even after a successful submission.
- Reopen the exact submitted manifest, task wording, requirement labels, feedback, score, check time and exercise/grader revisions. A later check creates a separate result. An identical retry of a checked draft revision returns the original record.

## Grading and publication

Exercise `cka-network-policy-ingress` revision 1 uses grader revision 1. An independent Codex workstream reviewed the task and five requirements against the Kubernetes NetworkPolicy and selector documentation. The checked-in definition includes the reviewer, date and evidence, and its SHA-256 digest is recorded in the exercise index. The API validates the definition and resolves its lesson and objective references. [Kubernetes Network Policies](https://kubernetes.io/docs/concepts/services-networking/network-policies/) · [Labels and selectors](https://kubernetes.io/docs/concepts/overview/working-with-objects/labels/)

The server interprets the submitted policy locally. The task assumes one policy and ordinary Pod-to-Pod traffic. The exercise uses label selectors and numeric ports, a single YAML document and bounded parser input. Cluster admission, CNI enforcement and observed connectivity are outside the assessment. Exercise results are separate from lesson completion and quiz scores.

## Verification for the configuration exercise

- **Grader and API.** All 102 backend tests passed with SQLite and all 102 passed with PostgreSQL 17 configured on a disposable database. The suite includes 34 added exercise cases. They cover equivalent selectors and defaults, overly broad sources and ports, invalid YAML, parsing limits, ownership, stale drafts, duplicate and concurrent checks, release validation, and migration. Filesystem and explicitly SQLite-specific cases also run in the PostgreSQL-configured suite. Both runs emitted the existing test-client deprecation warning.
- **Independent grading review.** A separate reviewer checked 33 example policies against the final grader. A single peer selector and a union of complementary peers can earn the same score. Omitting one subset, broadening a namespace, adding a rule that allows all ingress, or using the wrong protocol changes the appropriate feedback. The parser rejects unsupported input and the checker reports when a selector union exceeds its analysis budget. The final reviewed definition has SHA-256 `a6aede4f6c14edbfc65e159f2affb6e47ee67165a7f5902c5678a0652ebbd2a7`.
- **Content update and restart.** `npm run test:content-upgrade` installed the shipped revision 1 in a temporary registry, saved a 5/5 result and a subsequent ungraded edit, and added a second exercise revision with a distinct title and digest. Two fresh API processes reopened the original result with identical fields. The account draft survived. After explicitly saving it against the new task, the learner could check it again and reopen both results. Revision 2 was a verification fixture. The app ships exercise revision 1.
- **Existing accounts.** An independent check created a scored quiz and scheduled review using committed release `7ae6743`, then migrated that database to schema 3. All original account and learning rows, the reopened quiz result and the study plan matched. The personal SSD installation was backed up in `.data/backups/`, migrated and restarted. A read-only comparison confirmed that every pre-upgrade account and learning row remained present. The app returned a healthy response and required sign-in for the exercise.
- **Desktop and mobile.** All 12 journeys passed in visible Chromium against the production build. The new exercise journeys ran at 1440 × 900 on desktop and 390 × 844 with Pixel 7 touch emulation. Both used the real API. They followed the map and lesson links, saved a draft, signed out and back in, checked failing and equivalent valid submissions, reloaded a result, and reopened a previous check with its submitted YAML and all five feedback messages. Visual QA identified a wrapping score denominator on mobile. The fix and regression check kept both numbers on one line at both sizes.
- **Release checks.** Shared API definitions were regenerated. TypeScript checking, the production build, content digest validation and the whitespace check passed. Ten server-only feedback messages were checked against all ten public production JavaScript chunks. None appeared in the bundles. The final desktop and mobile draft, result and history screenshots are saved locally under `work/configuration-{draft,result,history}-{desktop,mobile}.png` using disposable account data.

## Previous release — CKA objective coverage and versioned content

Verified locally on November 24, 2026. The active pack contains seven lessons and 35 server-scored concept questions.

## Curriculum and coverage

The map represents all 27 bullets on page 2 of CNCF's CKA v1.37 curriculum. Each label paraphrases one bullet. CloudForge assigns its own stable objective IDs in source order within each domain. The downloaded PDF matched Git blob `7732bda869493f67ae13705b6e8a0b79831e3541` at commit `f5ab45e0ed85cb38a23252a71eb05891e513da66`. Its SHA-256 digest is `634b793704485c2ac424a90902e0f8b28f7348a49814393434f808e3e78ec18c`. The source record lives in `services/api/cloudforge/curriculum.json`. [Pinned CNCF curriculum](https://github.com/cncf/curriculum/blob/f5ab45e0ed85cb38a23252a71eb05891e513da66/CKA_Curriculum_v1.37.pdf)

| Domain | Official objectives | With direct lessons | With direct questions | Gaps in pack 2 |
|---|---:|---:|---:|---:|
| Cluster Architecture, Installation & Configuration | 8 | 1 | 1 | 7 |
| Workloads & Scheduling | 5 | 2 | 2 | 3 |
| Services & Networking | 6 | 2 | 2 | 4 |
| Storage | 3 | 3 | 3 | 0 |
| Troubleshooting | 5 | 2 | 2 | 3 |
| **Total** | **27** | **10** | **10** | **17** |

The two coverage columns count objectives with at least one direct asset. On an objective row the app counts distinct lessons and distinct questions. A lesson can cover part of more than one objective. For example, the storage lesson introduces three objectives, but completing it provides no hands-on assessment. Supporting links explain how prerequisites fit. Four context questions support RBAC, while one directly asks about authorization and counts with the five RBAC questions. Personal activity is tracked separately.

## Publication and content review

- Pack 1 assigns stable identities and revisions to the existing six lessons and 30 questions. An independent comparison against release `091f628` verified the original lesson materials, options, answer keys and explanations. Nine objectives have direct coverage in pack 1.
- Pack 2 adds `cka-network-policy` and five original questions for `networking-02`, previously a gap. The pack records the review date, reviewer and evidence. The lesson and questions cite official Kubernetes documentation. A separate Codex workstream checked enforcement prerequisites, direction of isolation, peer namespace selection, additive permissions and the need for both source egress and destination ingress to allow a connection. This was a source-based editorial review by Codex. [Kubernetes Network Policies](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
- Published packs live in the backend. New attempts record their pack, curriculum, lesson and item versions alongside frozen prompts, shuffled options and private scoring data. Older attempts use their stored questions and answers. Where an early snapshot lacks stable item or pack provenance, the API can return a null value.
- Run `npm run content:validate` to verify the registry. For local publication instructions, see the root README. Restart the API after a new pack is published. Existing plans keep their saved entries and dates until the owner explicitly regenerates them.

## Verification for the versioned-content slice

- **Backend.** All 68 tests passed with the default SQLite configuration and all 68 passed with a disposable PostgreSQL 17 database configured. Tests that explicitly create SQLite files and filesystem-only publication tests run the same way in both configurations. The test client emitted one dependency deprecation warning in each run.
- **Publication.** Both shipped pack digests validate. Negative tests cover duplicate IDs, unknown objective and lesson references, invalid prerequisites, missing review evidence, invalid keys, changed contents under an existing asset revision, backward revisions, and digest mismatch. A simulated failure before the new index became visible left the previous release readable. Retrying with identical candidate bytes completed the publication. The current publisher keeps previously published lessons and their prerequisites available to saved plans.
- **Actual release upgrade.** A disposable account on the previous committed app (`091f628`) submitted a storage attempt with a saved choice, edited its six-lesson plan and scheduled a review. After upgrading and starting the new API twice, that review opened the same attempt ID, options, choice, score, deadline and explanations. History, saved plan entries and previous warnings matched. The app added a notice that regeneration can include the new lesson.
- **Repeatable pack upgrade.** `npm run test:content-upgrade` published pack 1 in a clean registry, saved a submitted result, an active attempt and a dated review, then published pack 2 and started two fresh API processes. The saved result and active attempt matched field for field except the current server clock. The original plan, review and history persisted. The new NetworkPolicy practice recorded pack 2.
- **Browser and visual checks.** All 10 Chromium browser journeys passed, including the full map with 27 rows, supporting-only material, mapped lesson and practice links, saved progress and archived review navigation. The suite used 1440 × 1000 and 390 × 844 viewports. A separate visible Chromium run exercised the production build at 1440 × 900 and 390 × 844, checked keyboard focus after a domain jump, verified the NetworkPolicy counts and Gateway API gap, and opened the new lesson. Both layouts fit horizontally. The desktop app’s built-in browser could not initialize against the workspace symlink, so the separate visual check used Playwright to drive visible Chromium. Mobile verification used a browser viewport.
- **Release checks.** Regenerated OpenAPI and TypeScript definitions, passed TypeScript checking and built the production web app. All 35 private rationale strings were absent from the ten public production JavaScript chunks. API tests separately checked grading-key privacy before submission. The personal app restarted on the SSD, returned a healthy API response and required sign-in to open objective data.
- **Local screenshots.** `work/coverage-map-desktop.png`, `work/coverage-map-mobile.png`, `work/coverage-networkpolicy-desktop.png` and `work/coverage-networkpolicy-mobile.png` show the production build. These disposable-account screenshots are excluded from Git.

The map measures available concept material. Seventeen objectives still have no direct lesson or question, and the platform does not assess hands-on competency. Pack publication currently uses a local command and a recorded editorial review. An approval dashboard and practical labs remain future work.

## Previous release — practice history and targeted review

The History screen lists the owner's submitted and expired practices across all six lessons, newest result first. Selecting a result opens its saved choices, score and explanations. An incorrect-selection filter and an unanswered filter support targeted review. Opening an older attempt keeps a newer active attempt available.

With an existing study plan, the owner can schedule one ten-minute follow-up per finalized attempt. Each review links back to the exact result and supports editing the date, skipping, and manually marking completion. The plan counts outstanding review minutes toward the weekly budget. Schedule regeneration keeps review dates and reports a conflict if a proposed start date would exclude one. Earlier lesson entries use the same schema version 2. The history list is currently unpaginated.

## Verification for this slice

- Additional visual QA used screenshot-guided mouse and keyboard input in visible Chromium on an isolated installation. A Services practice with one correct selection, one incorrect selection and three blanks displayed 1/5 and the expected explanation. Its November 25 follow-up survived sign-out/sign-in and reopened the same result. The completed review was readable at a 390 px viewport. This check originally found that “View scheduled review” opened the top of the study plan.
- The button now brings the selected review into view and gives its card keyboard focus. A Chromium regression check reproduced zero visibility on the previous UI, then verified both reviews for the same lesson at 1440 × 900 and 390 × 844 on the updated UI. Assertions checked the exact focused row and at least 75% visibility before interacting with the plan. All 9 browser tests and the production build passed.

- All 48 backend tests passed on SQLite and in the disposable PostgreSQL 17 run. The suite includes owner isolation, answer-key privacy, expiry, duplicate and concurrent scheduling, plan revisions and persistence. One pre-existing initialization test explicitly uses SQLite in both runs.
- An independent check created a scored attempt and an edited plan with the committed version (7b1341f), stopped the API, and opened the database with this version. The new history returned the original explanations. Signing out, restarting the API again and signing back in restored the new follow-up, the score and every original plan-entry value.
- All 9 browser tests passed on a disposable account and database, including exact archived result selection during active practice, missed and unanswered filters, scheduling, sign-out/sign-in, reloading and review completion.
- Shared API types were regenerated and the final production build passed. The personal app restarted successfully on DevSSD, served its web page, and required sign-in for practice history.

## Previous release — second MVP slice

Verified locally on November 24, 2026. Scope: six CKA lessons, thirty concept questions, a partial objective map and a saved study plan in the standalone personal app. These features use the real API and database; no mock progress or simulated integrations are shown.

## Implemented and verified

| Capability | Implementation | Verification |
|---|---|---|
| Owner identity | Existing owner setup, Argon2id hashes, local sign-in/out and durable sessions retained | Session, setup race, authorization, CSRF, Origin and throttling regressions retained |
| Lessons | Contexts, RBAC, Deployments, Service selectors, storage and Pod troubleshooting | Six authenticated lessons render; original Service lesson and item definitions remain byte-for-byte unchanged |
| Practice | Five original questions per lesson; thirty total; one active attempt per lesson | All thirty correct answers scored; active projections omit keys/rationales; per-lesson idempotency and isolation checked |
| Assessment integrity | Private frozen snapshots, server scoring and ten-minute deadlines, saved answers, explicit submit | Wrong/blank answers, stale writes, expiry, concurrency and question-five early-submit regression |
| Progress | Account-scoped lesson completion, per-lesson best scores and attempts, overall completion | Browser reload and sign-out/sign-in; restarted app reads |
| Objective map | Fifteen original starter outcomes under five official CKA domains; visible uncovered topics | Domain weights, mapping integrity and not-started/in-progress/studied states checked |
| Study plan | Weekly budget, start date, suggested order, editable dates, skip/unskip and explicit regeneration | Six budget fixtures, calendar boundaries, persistence, warnings and browser confirmation |
| Plan integrity | Owner-scoped storage, revisions and serialized mutations | Competing creates and edits produce one winner; stale-tab recovery; foreign-entry access denied |
| Data upgrade | Transactional, repeatable schema version 1 → 2 migration | Original values retained; active session/attempt resumes; future versions rejected before DDL; injected failure rolls back schema and data on both engines |
| Interface and contracts | Responsive Next.js UI, generated API types and real error recovery | TypeScript, release build, eight browser journeys and visual inspection |

## Recorded checks

- **39 backend tests passed on SQLite**, in 4.13 seconds.
- The same **39-test suite passed with PostgreSQL** selected for shared database fixtures. Thirty-eight tests exercised PostgreSQL; one explicit fresh-initialization test deliberately uses a separate SQLite database.
- **8 browser tests passed** in 8.3 seconds through `npm run test:e2e`, using a fresh disposable database. These cover prior security/scoring journeys, second-lesson practice persistence, objective coverage, saved plan dates/skips, competing tab edits, explicit regeneration and layouts from 320 to 1440 pixels.
- `npm run contracts`, TypeScript checking and `npm run build` passed. Next.js 16.4.6 compiled the release build.
- Independent upgrade checks used the archived first-slice implementation to create genuine old-schema records. On SQLite and PostgreSQL, two successive upgrades preserved every original account, session, completion, answer snapshot, response, score, deadline and idempotency value.
- The actual personal SQLite database was backed up privately, upgraded twice, and compared against hashes of every original column. All original values were unchanged. No owner account or test learning data was seeded into that database.
- The normal app was restarted on loopback ports 3000/8000. Web, API health and session checks returned HTTP 200; the installation still awaits its first owner setup.
- Desktop catalog, objective map and study-plan screenshots, plus the mobile study plan, were captured during real browser journeys and inspected. Test artifacts remain in ignored `work/` and test-result directories.
- The disposable PostgreSQL 17 container and temporary credentials were removed after verification. No new runtime dependencies were added for this slice.

The browser runner stops its own services and removes only its generated temporary database. It never resets the personal database. Backend PostgreSQL tests reset tables only in an explicitly selected disposable database whose name begins `cloudforge_test`.

## Content and completion boundaries

This is a partial starter pack, not the complete CKA curriculum or an exam simulation. Domain names and weights follow the official CKA source; individual learning outcomes and practice items are original CloudForge content. Lessons link to official Kubernetes documentation. The original Service lesson and existing attempts retain their identities and revisions.

“Studied” means self-reported lesson completion. A plan activity becomes complete only when its lesson is marked studied and a practice has been submitted. A zero score still records participation; expiry alone does not complete the activity. Neither status establishes practical competency. Repeated questions are not independent readiness evidence.

Initial schedules use one activity per day, fit the weekly budget and follow the suggested order. Weeks are seven-day periods anchored to the start date. Completed activities cost zero in scheduling and remaining-work totals. Manual changes stay saved even when they cause budget or prerequisite warnings. Regeneration requires explicit confirmation and preserves lessons and assessment records.

## Remaining limitations and proposed work

- One local owner; no OIDC, email verification, password recovery, public signup or public deployment hardening. Services bind to loopback; the local HTTP cookie intentionally does not use Secure.
- Six short lessons and thirty fixed concept items. Broader reviewed coverage, editorial publication, content retirement and an adaptive item bank remain proposed.
- A partial objective map using original starter outcomes, not a complete exam blueprint. It does not calculate practical mastery or predict certification success.
- A deterministic activity schedule. Adaptive recommendations, calendar sync, reminders, measured study time and AI planning are not implemented.
- AI tutoring, retrieval, labs, cloud execution, spending controls and Cortexa reuse are not implemented or simulated.
- Only the explicit version 1 → 2 upgrade is supported. A general migration framework, automated backup/restore, export/delete workflows and cross-database data transfer remain future work.
- Attempt expiry is enforced on relevant API access; there is no background finalization worker.
- Local verification used macOS, Python 3.12.1, Node 26.3.0, Chromium 149, SQLite and PostgreSQL 17. This is not a full screen-reader/WCAG audit. The authored GitHub Actions workflow has not run on hosted CI.
- TestClient emits an upstream `httpx` deprecation warning; tests pass. No dependency change was made solely to silence it.

## Parallel workstreams

Backend owned `services/api`; frontend owned `apps/web`; independent verification owned `tests/e2e`. The coordinator owned shared contracts, generated types, documentation, integration, private backup, independent upgrade checks and PostgreSQL verification. Work followed `docs/SLICE2_CONTRACT.md` while preserving legacy API aliases. No remote repository, pull request or public deployment was created.
