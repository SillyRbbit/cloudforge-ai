# Verify the destination and render a reporting workload

Use the two exercises from the repository root. They use a credential-free kubeconfig and local files. They require a kubectl client with Kustomize support. On the demo Mac the executable is also available at `/Applications/Docker.app/Contents/Resources/bin/kubectl`.

## Identify the destination before making a change

A teammate expects a command to operate in inventory. Determine which namespace a command using the supplied context would select. Then inspect the inventory context explicitly.

```sh
kubectl --kubeconfig=labs/cka-local/training.kubeconfig config current-context
kubectl --kubeconfig=labs/cka-local/training.kubeconfig config view --minify -o jsonpath='{.contexts[0].context.namespace}'
kubectl --kubeconfig=labs/cka-local/training.kubeconfig --context=inventory-practice config view --minify -o jsonpath='{.contexts[0].context.namespace}'
```

**Expected result.** The context is `reporting-practice`. The first namespace lookup prints `reporting`. The explicitly selected context prints `inventory`. Explain which lookup identifies where a command with no context override would go. These reads leave the supplied kubeconfig and your own config untouched. Cleanup is complete when the command exits.

## Predict an overlay and trace its configuration

Compare the base with the reporting overlay. Predict the number of desired replicas in each. Identify the generated ConfigMap that supplies `REPORT_MODE` and trace the reference in the rendered Pod template to its key and value.

```sh
kubectl kustomize labs/cka-local/base
kubectl kustomize labs/cka-local/reporting
```

**Expected result.** The base requests one replica. The overlay requests two and places both resources in `reporting`. Its ConfigMap has a content-derived suffix and stores `MODE: summary`. The `api` container’s `REPORT_MODE` points to that exact generated name and key. The Pod labels satisfy the Deployment selector. This verifies client rendering. A Ready Pod and a process reading an environment variable would require separate runtime observations.

**Try a change.** Copy the whole `cka-local` directory into a new temporary directory. In that copy change the generator literal to `MODE=detail`. Render the overlay again. Both the ConfigMap’s suffix and the reference in the Deployment should change together. Leave the base’s replica count at one. Remove only the temporary copy you created when finished. The commands above render to standard output and create no cluster objects.

## Render a Helm release locally

Use the local chart to predict the release name, namespace and value that Helm places in the ConfigMap. From the repository root run the following commands with Helm. The private demo checkout also has the verified local executable at `work/course-verification/client/helm`.

```sh
helm lint labs/cka-local/chart
helm template reporting labs/cka-local/chart --namespace study
helm template reporting labs/cka-local/chart --namespace study --set mode=detail
```

**Expected result.** Lint passes. Both renders produce the ConfigMap `study/reporting-settings`. The default value of `MODE` is `summary`, and the explicit override changes it to `detail`. These commands render locally and install no release. There are no cluster resources to clean up. If you redirected output, remove your own generated files. Installing, checking and uninstalling a release on a real API server is a separate live exercise.

## Optional live exercise

Use the [workload and network repair lab](runtime/README.md) to compare an actual EndpointSlice, a successful client request and an excluded worker. The lab lists its required cluster resources, expected observations and cleanup. Its manifests have been rendered locally. Live execution is pending.
