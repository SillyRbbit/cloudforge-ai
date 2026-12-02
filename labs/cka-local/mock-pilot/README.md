# CloudForge CKA mock pilot

Open **CKA course → 30-minute CKA mock → Open CKA mock → choose Form A or Form B → Reserve Form A or Reserve Form B**. Each original four-ticket local form has a 30-minute clock and 100 available points. Course completion, the course final and the 20-minute practical keep their own records.

## Operator and learner workflow

1. In the **operator terminal**, use the existing [approved disposable target profile](../runtime/README.md#configure-the-operator-terminal-once) with both [storage pins](../storage/README.md#operator-prerequisites). Both forms use this existing terminal approval profile. Form B uses Pod-local scratch and reserves zero claims. The local operator uses the same existing SQLite file as the learning app. Obtain authorization for this attempt and target before setup. The pilot uses the approved local k3d node, preloaded BusyBox, network-policy witness, reviewed local-path provisioner and Delete reclaim policy. It needs namespaced RBAC and ServiceAccount TokenRequest support.
2. Run the setup command shown for your attempt. It verifies the target, creates a dedicated restricted namespace, applies its fixtures, and confirms the form’s baseline. Form A also verifies its bound 1 MiB claim. Form B verifies the three available Deployments, the unschedulable dispatch Pod and all four initially unmet requirements. Refresh the attempt and select **Start 30-minute mock**. Setup time is outside the timer.
3. Follow **Open your learner terminal**. Run the access command in the operator terminal. In a **separate learner shell**, set KUBECONFIG to that newly created private file before issuing kubectl commands. The context is named `mock`, and its default namespace matches the attempt. Keep the operator terminal on its original profile throughout. Request access as soon as you start. The terminal checks the issued token against the deadline, reserving 60 seconds for JWT leeway, 10 seconds for cached successful authentication, and 2 seconds for clock tolerance on the reviewed K3s release. The request budgets a further 10 seconds for delivery. Kubernetes requires at least 10 minutes in a token request, so a new or replacement kubeconfig may be unavailable near the end. Choose a new path if a previous file exists.
4. Open tickets in any order. Bookmark the URL of a ticket to return after reload or sign-in. Use kubectl in the learner shell to inspect the live objects and make changes. Allow time for the controllers and the kubelet's projected ConfigMap to converge.
5. Open **Submit for grading** and run its command in the operator terminal **before the deadline**. This withdraws the learner role binding and service account before the read-only grading probes. Refresh to see one saved result and feedback. Unavailable evidence is marked per ticket and earns zero points. If all ticket observations are unavailable, retry before the original deadline. Rerunning submit reopens the original score. If the terminal stops, run submit again before the original deadline. If the deadline passes without complete observations, the attempt expires ungraded.
6. Use **Clean up this attempt** after submission or expiry. An unstarted setup can also be retired. Keep the operator profile and backing available through cleanup. The command removes UID-bound resources, verifies volume and directory reclamation when the attempt used a claim, and retains the attempt namespace as an ownership record. An unfamiliar replacement halts cleanup. Delete your generated learner kubeconfig after use. A new attempt gets a fresh namespace and clean fixtures.

Operator commands from the repository root (replace ATTEMPT with the displayed UUID):

```sh
.venv/bin/python scripts/cka_mock_terminal.py setup ATTEMPT
.venv/bin/python scripts/cka_mock_terminal.py access ATTEMPT --output "$HOME/.kube/cloudforge-ATTEMPT.yaml"
.venv/bin/python scripts/cka_mock_terminal.py submit ATTEMPT
.venv/bin/python scripts/cka_mock_terminal.py cleanup ATTEMPT
```

## Form A · fixture revision 2

Revision 1 results remain readable. Retire an unfinished revision 1 attempt with the usual cleanup command once eligible, then reserve a new attempt. The app checks the file-backed SQLite requirement before allowing new reservations or starts.

| Ticket | Course objective | One observable requirement worth 25 points |
| --- | --- | --- |
| Bring the mixing desk online | workloads-01, Deployment management | The current Deployment generation requests two replicas and reports two updated, available replicas. |
| Route cue requests | networking-03, Service endpoints | The internal cue Service exposes TCP 80, selects the ready cue-receiver on TCP 8080, and returns the expected HTTP body through its ClusterIP from the owned and storage-independent cue probe Pod. |
| Mount the take archive | storage-03, persistent volumes and claims | The original claim retains its verified provisioner backing. The current take-reader template and its single ready updated replica mount that claim at /archive read-only. This measures a configured mount on a ready replica. |
| Recover the level meter | workloads-02 and workloads-04, configuration and resilient workloads | The input setting matches the probe's requirement and the original meter Pod reports Ready. This is workload troubleshooting practice. |

The server binds history to the enrollment, attempt, fixture revision, absolute deadline and saved findings. Kubernetes credentials stay in terminal files. Only the operator records observations. The browser can reserve and start attempts, and read results. A broken rubric prerequisite (for example, an unavailable backing witness) leaves grading incomplete. The pilot measures one cluster state over the grading interval, without recording shell history. Its four equal weights are local design choices.

## Form B · fixture revision 3

Each reservation pins a globally unique fixture revision. Historical revisions 1 and 2 identify Form A. Revision 3 identifies Form B. Choosing a form leaves learner records untouched until the learner selects **Reserve Form A** or **Reserve Form B**. Open the current attempt to finish or clean it up before reserving another form. The existing attempt and ticket bookmarks work for both forms.

| Original ticket | Objective practiced | 25-point observation |
| --- | --- | --- |
| Plan a seamless changeover | workloads-01 · Deployment rolling updates | The owned continuity Deployment has one current available replica and a RollingUpdate strategy with integer limits of zero unavailable and one surge. This observes policy and current state. |
| Register the talkback port | networking-03 · Service endpoints, with troubleshooting-05 practice | The fixed Service targets a named port. The current ready server Pod advertises that name at TCP 8080, and the Service-owned EndpointSlice has that Pod as its single ready target at that port. No HTTP request is scored here. |
| Share a scratch handoff | storage-02 · volume types and mounts | The current handoff template and ready replica expose the same whole disk-backed emptyDir at /handoff to writer and reader, with write access for the writer and a read-only mount for the reader. No PVC or backing file is created. |
| Recover the dispatch worker | workloads-05 · Pod scheduling, practiced by diagnosing a Pending Pod | Setup observed an unschedulable Pod. At grading the obsolete placement selector is gone, the Deployment template delegates placement to the default scheduler, and one current worker is scheduled and Ready. |

The learner may update four named Deployments inside the attempt namespace. The Service, namespace controls and nodes stay under operator control. The terminal uses the same target and identity checks, cutoff, access withdrawal, per-ticket unavailable state and foreground cleanup as Form A.

### Coverage across the five CKA domains

| Domain | Form A | Form B | Examples still needed for a longer mock |
| --- | --- | --- | --- |
| Cluster architecture, installation and configuration | No scored ticket | No scored ticket | Independently approved cluster lifecycle or component administration. Operator setup and RBAC do not earn learner credit. |
| Workloads and scheduling | Replica availability, configuration and readiness | Rolling-update policy and scheduling constraints | Broader rollout, rollback and placement decisions |
| Services and networking | Pod label, endpoint identity and a ClusterIP HTTP check | Named-port resolution to a ready endpoint | DNS, traffic policy and additional routing scenarios |
| Storage | Persistent claim consumed by a ready replica | Shared ephemeral volume and mount access | Provisioning, reclaim and recovery scenarios |
| Troubleshooting | Unready Pod and disconnected Service | Unschedulable Pod and unresolved named Service port | Node and control-plane diagnosis, plus failures with multiple plausible causes |

### Supervised calibration

For timestamped observations from a separate facilitator terminal, use the [local timing console and report](FACILITATOR.md).

Use an unfamiliar learner and a fresh, separately approved attempt. Give the ordinary setup instructions, record the form and revision, and start timing at **Start 30-minute mock**. Record interruptions and prior exposure. Avoid showing the rubric during the attempt. Use one row per visit so a skipped ticket can be resumed without counting the intervening work twice.

| Ticket | Entry and exit time relative to Start | Skipped or resumed | Help given and when | Wording the learner found ambiguous |
| --- | --- | --- | --- | --- |
| | | | | |

After submission, total each ticket’s time across visits and record the finishing time, points, unavailable checks and cleanup outcome. Keep operator setup, convergence waits and help visible in the notes. If time expires, record the attempt as incomplete. Compare the two forms across independent learners and alternate their order where appropriate. The blank worksheet and automated test durations supply no human timing evidence.

## Public references

Objective mapping follows the [CNCF curriculum index](https://github.com/cncf/curriculum/blob/main/cka/README.md) and [pinned v1.37 objectives used by CloudForge](https://github.com/cncf/curriculum/blob/f5ab45e0ed85cb38a23252a71eb05891e513da66/CKA_Curriculum_v1.37.pdf). The [Linux Foundation CKA page](https://training.linuxfoundation.org/certification/certified-kubernetes-administrator-cka/) describes the full timed, command-line, performance-based exam. The public [Killer.sh simulator description](https://killer.sh/cka) and [BrokenCluster format overview](https://brokencluster.com/exams/cka-mock-1) informed pacing, terminal work and end-of-attempt feedback. CloudForge authored the tickets, fixtures, rubrics and explanations independently.

Kubernetes documents the behavior used for [EndpointSlice targets](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/), [service account tokens](https://kubernetes.io/docs/concepts/security/service-accounts/) and [persistent volume claims](https://kubernetes.io/docs/concepts/storage/persistent-volumes/).

Form B uses upstream documentation for [rolling updates](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/#rolling-update-deployment), [named Service ports](https://kubernetes.io/docs/concepts/services-networking/service/#port-definitions), [emptyDir volumes](https://kubernetes.io/docs/concepts/storage/volumes/#emptydir), and [node selectors](https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/#nodeselector).

Before expanding to two hours, time independent learner attempts, author cluster architecture tasks in a separately approved environment, and review domain coverage and task independence. This pilot supplies no certification pass prediction.
