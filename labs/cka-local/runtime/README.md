# Repair and verify a Service on a disposable Kubernetes cluster

**Ticket.** The reporting client should receive the API’s configured mode through its Service. The worker must be excluded. Find the cause of the interrupted client connection, repair it and show that the intended and excluded paths still behave correctly.

Open [the guided live lab](http://127.0.0.1:3000/#live-lab) in the private course, sign in, and select **Start live lab**. Keep the run page open. It supplies a terminal command for each stage and a **Refresh observations** button. You can return to this run or an individual observation from **History**. The app labels only verified operator measurements as **Live cluster evidence**. A learner’s diagnosis and a blocked check are recorded separately.

## Start or resume

Open the lab in the owner account. **Resume live lab** reopens unfinished work; **Start another live lab** creates a new run when the previous one has ended. The course shows the exact run ID, namespace and next command. From the checkout, run the displayed preparation command, for example:

```sh
.venv/bin/python scripts/cka-live-lab.py RUN_ID prepare
```

Replace `RUN_ID` with the UUID from your own account, or copy the complete command from the page. Select **Refresh observations**. Run **preflight** next, then follow the stages below. Preparation is an operator action. It grants no grade. You can repeat it to check the namespace and resume an active run at its current stage.

Each new run gets a namespace named `cloudforge-cka-<run-id>`. The terminal records its creation intent before asking the API server to create it and verifies its UID afterward. A second preparation reuses the same verified namespace. If the name is already occupied, ownership has changed, or the inventory contains an unfamiliar resource, read the terminal explanation and inspect that resource before retrying. Prior namespaces and their evidence remain available. Cleanup retains the namespace and removes only this run’s lab resources.

## Configure the operator terminal once

Use an explicitly approved disposable cluster. Keep its dedicated kubeconfig in the terminal environment and select the same local SQLite database used by the learner’s app. The browser and web API receive neither kubeconfig nor a command-execution interface. On the approved verification Mac the profile is already configured for the [dedicated owner demo](http://127.0.0.1:3014/#live-lab).

For another explicitly approved installation, create `.data/live-lab-operator.json` in the checkout with the following six fields. Replace every example with the approved value. Use absolute paths to files on the operator’s computer. Set the file mode to `0600` and keep it owned by the terminal user. This file is ignored by Git. The cluster UID is the independently confirmed UID of the target’s `kube-system` namespace.

```json
{
  "context": "approved-lab-context",
  "api_endpoint": "https://127.0.0.1:16443",
  "cluster_uid": "<approved kube-system UID>",
  "witness_namespace": "approved-witness",
  "kubeconfig": "/absolute/path/to/dedicated/kubeconfig",
  "sqlite_database": "/absolute/path/to/owner.sqlite3"
}
```

The [storage persistence lab](../storage/README.md) can use this same profile with an optional pair of storage class identity fields.

The checked-in verifier loads the profile in a fresh terminal. Explicit target environment variables take precedence as a complete group. If using that mode, set `KUBECONFIG`, `LAB_CONTEXT`, `LAB_API_ENDPOINT`, `LAB_CLUSTER_UID`, `LAB_WITNESS_NAMESPACE` and the owner’s local SQLite `CLOUDFORGE_DATABASE_URL` together. Use the context’s exact HTTPS endpoint with certificate verification. The timed practical additionally requires the installed private profile with both StorageClass pins. A terminal override for a disposable learner database must keep the cluster, witness, kubeconfig and storage settings equal to that profile.

The [Deployment rollout lab](../rollout/README.md) uses this profile and requires separate approval for each exact run.

The [workloads-04 Pod incident lab](../pod-incidents/README.md) uses the same profile and a separate run-specific approval.

### Cluster prerequisites

- Ready, schedulable Linux nodes with the exact `busybox:1.36.1` tag preloaded. The six reviewed objects use `imagePullPolicy: Never`.
- Working cluster DNS and ingress NetworkPolicy enforcement. The verifier observes an existing separate witness namespace with the healthy `report-api` Deployment, two ready API Pods, a ClusterIP Service (80 → TCP 8080), the `client` and `worker` Pods and the reviewed `reporting-ingress` policy. From both Pods it resolves the absolute Service name using the namespace search suffix. The client must read `summary` and the worker must experience a transport denial.
- Terminal permission to verify cluster identity and node image reports, read and probe the witness, create the run’s namespace, inventory its listable resources and operate the six fixture objects and bounded probes. Preparation creates a namespace on the approved cluster. No cluster provisioning is part of the verifier.
- Runs created before the repeatable workflow retain their original history, namespace and stage. An unfinished legacy run uses its original operator-approved `cloudforge-cka-demo` namespace and the matching `LAB_APPROVED_RUN` environment setting. Use **Resume live lab** for that run.

## Complete the run

| Stage | What to do and observe |
| --- | --- |
| Prepare | Run the displayed command and refresh to see readiness for preflight. |
| Preflight | Refresh the run. Confirm the observed context, API endpoint, cluster and namespace UIDs, Ready node count, image availability, working DNS, policy witness and empty namespace. |
| Deploy | Run the displayed deploy command. It renders the pinned fixture, creates the reviewed ConfigMap, Deployment, ClusterIP Service, two Pods and ingress policy, and waits for both API replicas and both source Pods. Partial creation can be resumed. |
| Baseline | Observe the two ready EndpointSlice targets. Their Pod UIDs must match the API Deployment’s ready Pods, through their ReplicaSet, on TCP 8080. The client reads `summary`. The worker resolves the Service but its connection is denied. |
| Fault | Trigger the guided fault. The verifier patches the exact Service, waits for no ready targets, observes two ready API Pods and confirms the client transport failure. Inspect the saved selector and endpoint count. |
| Diagnose | Choose the cause in the course. An incorrect diagnosis can be retried. The choice is recorded as learner input. |
| Repair | Run the repair command to restore `app=report-api` on the same Service. The verifier checks the observed selector. |
| Recovery | Confirm two intended ready endpoints, the client response and the excluded worker again. Reopening this result reads frozen fields. |
| Cleanup | Run the displayed cleanup command. The verifier deletes only this run’s six objects, using UID and resource-version preconditions, waits for the workload descendants and EndpointSlices to disappear, and verifies the original namespace still exists. Only a complete successful sequence earns a pass. Early cleanup closes an incomplete run without a pass. |

Every new run uses the checked-in terminal command of the form `.venv/bin/python scripts/cka-live-lab.py RUN_ID STAGE`. Keep the run-specific ID from your own course page. No learner-provided command, manifest or transcript is accepted. Temporary control-plane errors, unexpected traffic or changed ownership require a new observation before progression.

**Local-only rehearsal.** `kubectl kustomize labs/cka-local/runtime` renders the six source objects. Rendering does not establish endpoint readiness, network enforcement, recovery or cleanup on a real cluster.
