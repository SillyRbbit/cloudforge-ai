# Observe a real workload repair

**Verification status.** Local Kustomize rendering was verified. Live execution requires an approved disposable cluster with an ingress-policy-enforcing CNI, working cluster DNS, and BusyBox 1.36.1 already loaded on the candidate nodes. This exercise creates a private ClusterIP Service and requests no external load balancer.

**Ticket.** The reporting API should return its configured mode to the reporting client. The batch worker should be excluded. Predict the Service port, destination port, endpoint labels and client identity before applying anything.

### Prepare

Work only in a disposable context you control. Set `LAB_CONTEXT` to that exact context name. Verify its API endpoint using `kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" config view --minify`. The exercise needs a new, empty namespace. If the create command reports that the namespace exists, stop and use a fresh disposable environment. The manifests set `imagePullPolicy: Never`.

```sh
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" create namespace cloudforge-cka-demo
```

After successful creation, render and install the exercise, then wait for both API replicas and both source Pods.

```sh
kubectl kustomize labs/cka-local/runtime
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo apply -k labs/cka-local/runtime
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo rollout status deployment/report-api --timeout=120s
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo wait --for=condition=Ready pod/client pod/worker --timeout=120s
```

### Observe the workload and network

```sh
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo get endpointslice -l kubernetes.io/service-name=report-api -o yaml
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo exec client -- wget -T 3 -q -O- http://report-api/
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo exec worker -- wget -T 3 -q -O- http://report-api/
```

**Expected results.** Find two ready API targets on TCP 8080 across the EndpointSlices. The Service accepts port 80 and forwards to 8080. After policy convergence, the client prints `summary` and exits zero. The worker request fails. The successful client lookup and response establish a functioning path before you interpret the worker result. An unexpected successful worker request calls for checking the CNI’s enforcement and other applicable policies.

### Diagnose a selector fault and repair it

In this exercise’s namespace, change the Service selector to `app=report-old` and observe the EndpointSlices again. Allow the controller to reconcile. Record the absence of ready endpoints, the actual labels on the ready API Pods and the result of a client request. Restore the original manifest and repeat the client and worker checks.

```sh
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo patch service report-api --type=merge -p '{"spec":{"selector":{"app":"report-old"}}}'
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo get pods -l app=report-api --show-labels
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo get endpointslice -l kubernetes.io/service-name=report-api -o yaml
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo exec client -- wget -T 3 -q -O- http://report-api/
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo patch service report-api --type=merge -p '{"spec":{"selector":{"app":"report-api"}}}'
```

**Expected repair.** The two ready backends return after reconciliation, the client can read `summary`, and the worker remains excluded. The app’s local manifest checks and this cluster observation are separate records.

### Clean up

After the repair, delete the objects using the same kustomization. Then delete the dedicated namespace you created for this exercise and verify its absence.

```sh
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" -n cloudforge-cka-demo delete -k labs/cka-local/runtime
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" delete namespace cloudforge-cka-demo
kubectl --context="${LAB_CONTEXT:?Set LAB_CONTEXT to the designated disposable context}" get namespace cloudforge-cka-demo
```

The final lookup should report `NotFound`.
