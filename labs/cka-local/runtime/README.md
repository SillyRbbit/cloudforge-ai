# Repair and verify a Service on a disposable Kubernetes cluster

**Ticket.** The reporting client should receive the API’s configured mode through its Service. The worker must be excluded. Find the cause of the interrupted client connection, repair it and show that the intended and excluded paths still behave correctly.

Open [the guided live lab](http://127.0.0.1:3000/#live-lab) in the private course, sign in, and select **Start live lab**. Keep the run page open. It supplies a terminal command for each stage and a **Refresh observations** button. You can return to this run or an individual observation from **History**. The app labels only verified operator measurements as **Live cluster evidence**. A learner’s diagnosis and a blocked check are recorded separately.

## Prepare the approved environment

Use an explicitly approved disposable cluster under your control. The terminal verifier shares the owner’s local SQLite database with the app. It reads kubeconfig only in the operator’s terminal. The browser and API have no command-execution or evidence-upload interface. Kubeconfig, tokens, certificates, command output and credentials do not belong in the course.

The operator must have the following resources in place before deploying:

- The exact kubeconfig context and its approved HTTPS API endpoint, with certificate verification. Record the nonsecret context alias and endpoint in the approval. A run also binds the cluster identity via the kube-system namespace UID.
- A dedicated, previously unused, empty active namespace named `cloudforge-cka-demo`, reserved exclusively for this run and annotated `cloudforge.ai/approved-run` with its run UUID. An administrator supplies this namespace. The verifier inventories all listable namespaced resources and permits only the automatically created default ServiceAccount and root CA ConfigMap. It retains the namespace on cleanup.
- Ready, schedulable Linux nodes with the exact `busybox:1.36.1` tag already present. The six reviewed objects use `imagePullPolicy: Never`.
- Working cluster DNS and a CNI that enforces ingress NetworkPolicy. To verify both **before creating anything**, the runner observes an existing, separately designated witness namespace. It must already provide the fixture’s healthy `report-api` Deployment (two ready replicas labeled `app=report-api`), ClusterIP Service (80 → TCP 8080), `client` and `worker` Pods (container `shell`, matching role labels, nslookup and BusyBox wget), and its sole NetworkPolicy `reporting-ingress` with the reviewed rule. The verifier uses each probe Pod’s namespace search suffix to query the Service’s absolute DNS name and checks that its answer matches the ClusterIP. Both probes must resolve the Service. The client must read `summary` and the worker must experience a transport denial. A running CNI daemon alone cannot establish these behaviors. The verifier only reads and probes the witness.
- Operator permission to discover/list namespaced resources in the dedicated namespace, read cluster identity, node image reports and witness resources, and exec the fixed probes. The lab writes only its six named objects. Use an exclusive disposable environment for the duration of the run.

Run these exports from the SSD checkout in the terminal that already has access to the approved cluster. Replace the example placeholders with the operator’s approved values. These variables name the target and are not credentials.

```sh
export LAB_APPROVED_RUN='<run UUID from the guided lab>'
export LAB_CONTEXT='<approved context alias>'
export LAB_API_ENDPOINT='<exact approved HTTPS endpoint>'
export LAB_WITNESS_NAMESPACE='<existing witness namespace>'
.venv/bin/python scripts/cka-live-lab.py "$LAB_APPROVED_RUN" preflight
```

Use the same local database as the demo if you configured a custom `CLOUDFORGE_DATABASE_URL`. Each invocation verifies its target. A stage that cannot establish its prerequisites stays open. Restore the approved resources or access and retry the same command. No cluster or namespace is provisioned by the verifier.

## Complete the run

| Stage | What to do and observe |
| --- | --- |
| Preflight | Refresh the run. Confirm the observed context, API endpoint, cluster and namespace UIDs, Ready node count, image availability, working DNS, policy witness and empty namespace. |
| Deploy | Run the displayed deploy command. It renders the pinned fixture, creates the reviewed ConfigMap, Deployment, ClusterIP Service, two Pods and ingress policy, and waits for both API replicas and both source Pods. Partial creation can be resumed. |
| Baseline | Observe the two ready EndpointSlice targets. Their Pod UIDs must match the API Deployment’s ready Pods, through their ReplicaSet, on TCP 8080. The client reads `summary`. The worker resolves the Service but its connection is denied. |
| Fault | Trigger the guided fault. The verifier patches the exact Service, waits for no ready targets, observes two ready API Pods and confirms the client transport failure. Inspect the saved selector and endpoint count. |
| Diagnose | Choose the cause in the course. An incorrect diagnosis can be retried. The choice is recorded as learner input. |
| Repair | Run the repair command to restore `app=report-api` on the same Service. The verifier checks the observed selector. |
| Recovery | Confirm two intended ready endpoints, the client response and the excluded worker again. Reopening this result reads frozen fields. |
| Cleanup | Run the displayed cleanup command. The verifier deletes only this run’s six objects, using UID and resource-version preconditions, waits for the workload descendants and EndpointSlices to disappear, and verifies the original namespace still exists. Only a complete successful sequence earns a pass. Early cleanup closes an incomplete run without a pass. |

The terminal command always has the form `.venv/bin/python scripts/cka-live-lab.py RUN_ID STAGE`. Keep the run-specific ID from your own course page. No learner-provided command, manifest or transcript is accepted. Temporary control-plane errors, unexpected traffic or changed ownership require a new observation before progression.

**Local-only rehearsal.** `kubectl kustomize labs/cka-local/runtime` renders the six source objects. Rendering does not establish endpoint readiness, network enforcement, recovery or cleanup on a real cluster.
