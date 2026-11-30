# CloudForge CKA mock pilot

Open **CKA course → CloudForge CKA mock pilot → Prepare a mock attempt**. This original four-ticket local exercise has a 30-minute clock and 100 available points. Course completion, the course final and the 20-minute practical keep their own records.

## Operator and learner workflow

1. In the **operator terminal**, use the existing [approved disposable target profile](../runtime/README.md#configure-the-operator-terminal-once) with both [storage pins](../storage/README.md#operator-prerequisites). The local operator uses the same existing SQLite file as the learning app. Obtain authorization for this attempt and target before setup. The pilot uses the approved local k3d node, preloaded BusyBox, network-policy witness, reviewed local-path provisioner and Delete reclaim policy. It needs namespaced RBAC and ServiceAccount TokenRequest support.
2. Run the setup command shown for your attempt. It verifies the target, creates a dedicated restricted namespace, applies its fixtures, and confirms baseline readiness and a bound 1 MiB claim. Refresh the attempt and select **Start 30-minute mock**. Setup time is outside the timer.
3. Follow **Open your learner terminal**. Run the access command in the operator terminal. In a **separate learner shell**, set KUBECONFIG to that newly created private file before issuing kubectl commands. The context is named `mock`, and its default namespace matches the attempt. Keep the operator terminal on its original profile throughout. Request access as soon as you start. The terminal checks the issued token against the deadline, reserving 60 seconds for JWT leeway, 10 seconds for cached successful authentication, and 2 seconds for clock tolerance on the reviewed K3s release. The request budgets a further 10 seconds for delivery. Kubernetes requires at least 10 minutes in a token request, so a new or replacement kubeconfig may be unavailable near the end. Choose a new path if a previous file exists.
4. Open tickets in any order. Bookmark the URL of a ticket to return after reload or sign-in. Use kubectl in the learner shell to inspect the live objects and make changes. Allow time for the controllers and the kubelet's projected ConfigMap to converge.
5. Open **Submit for grading** and run its command in the operator terminal **before the deadline**. This withdraws the learner role binding and service account before the read-only grading probes. Refresh to see one saved result and feedback. Unavailable evidence is marked per ticket and earns zero points. If all ticket observations are unavailable, retry before the original deadline. Rerunning submit reopens the original score. If the terminal stops, run submit again before the original deadline. If the deadline passes without complete observations, the attempt expires ungraded.
6. Use **Clean up this attempt** after submission or expiry. An unstarted setup can also be retired. Keep the operator profile and backing available through cleanup. The command removes UID-bound resources, verifies volume and directory reclamation, and retains the attempt namespace as an ownership record. An unfamiliar replacement halts cleanup. Delete your generated learner kubeconfig after use. A new attempt gets a fresh namespace and clean fixtures.

Operator commands from the repository root (replace ATTEMPT with the displayed UUID):

```sh
.venv/bin/python scripts/cka_mock_terminal.py setup ATTEMPT
.venv/bin/python scripts/cka_mock_terminal.py access ATTEMPT --output "$HOME/.kube/cloudforge-ATTEMPT.yaml"
.venv/bin/python scripts/cka_mock_terminal.py submit ATTEMPT
.venv/bin/python scripts/cka_mock_terminal.py cleanup ATTEMPT
```

## Fixture revision 2

Revision 1 results remain readable. Retire an unfinished revision 1 attempt with the usual cleanup command once eligible, then reserve a new attempt. The app checks the file-backed SQLite requirement before allowing new reservations or starts.

| Ticket | Course objective | One observable requirement worth 25 points |
| --- | --- | --- |
| Bring the mixing desk online | workloads-01, Deployment management | The current Deployment generation requests two replicas and reports two updated, available replicas. |
| Route cue requests | networking-03, Service endpoints | The internal cue Service exposes TCP 80, selects the ready cue-receiver on TCP 8080, and returns the expected HTTP body through its ClusterIP from the owned and storage-independent cue probe Pod. |
| Mount the take archive | storage-03, persistent volumes and claims | The original claim retains its verified provisioner backing. The current take-reader template and its single ready updated replica mount that claim at /archive read-only. This measures a configured mount on a ready replica. |
| Recover the level meter | workloads-02 and workloads-04, configuration and resilient workloads | The input setting matches the probe's requirement and the original meter Pod reports Ready. This is workload troubleshooting practice. |

The server binds history to the enrollment, attempt, fixture revision, absolute deadline and saved findings. Kubernetes credentials stay in terminal files. Only the operator records observations. The browser can reserve and start attempts, and read results. A broken rubric prerequisite (for example, an unavailable backing witness) leaves grading incomplete. The pilot measures one cluster state over the grading interval, without recording shell history. Its four equal weights are local design choices.

## Public references

Objective mapping follows the [CNCF curriculum index](https://github.com/cncf/curriculum/blob/main/cka/README.md) and [pinned v1.37 objectives used by CloudForge](https://github.com/cncf/curriculum/blob/f5ab45e0ed85cb38a23252a71eb05891e513da66/CKA_Curriculum_v1.37.pdf). The [Linux Foundation CKA page](https://training.linuxfoundation.org/certification/certified-kubernetes-administrator-cka/) describes the full timed, command-line, performance-based exam. The public [Killer.sh simulator description](https://killer.sh/cka) and [BrokenCluster format overview](https://brokencluster.com/exams/cka-mock-1) informed pacing, terminal work and end-of-attempt feedback. CloudForge authored the tickets, fixtures, rubrics and explanations independently.

Kubernetes documents the behavior used for [EndpointSlice targets](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/), [service account tokens](https://kubernetes.io/docs/concepts/security/service-accounts/) and [persistent volume claims](https://kubernetes.io/docs/concepts/storage/persistent-volumes/).

Before expanding to two hours, time independent learner attempts, add alternate original tasks (including cluster architecture in a separately approved environment), and review domain coverage and task independence. This pilot supplies no certification pass prediction.
