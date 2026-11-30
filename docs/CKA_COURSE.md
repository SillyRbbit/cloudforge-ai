# Private CKA course

From the dashboard, choose **Open CKA course**, then **Start course**. On a return visit select **Resume course**. The syllabus groups lessons by the five domains of the pinned CNCF curriculum. Each lesson has a worked example, an observable outcome, practice with expected results and cleanup, and a five-question knowledge check. The lesson’s source links open the upstream revision used for the review.

Use the **Objective map** to find lessons and exercises by skill. Use the **Study plan** to reserve time and the dashboard coach for a recommendation based on your saved work. Due reviews keep their dates. The course completion view distinguishes the lessons you marked as studied, quiz scores, assisted repairs, unassisted practical results and the final assessment.

On troubleshooting-05, networking-02 or storage-03, choose **View objective evidence**. Open a saved finding to see its original result, a linked practice run or the later submission that resolved it. [Evidence guide](OBJECTIVE_EVIDENCE.md)

## Take your study dates to a calendar

Open **Study plan → Download study calendar (.ics)** to save `cloudforge-cka-study-plan.ics`. Import it into your calendar as all-day events. The count beside the button includes saved lessons and reviews, even overdue ones, and excludes skipped and completed entries. Save any date edits you want included. If CloudForge reports a plan conflict, refresh the plan first.

Each download is a snapshot. A rescheduled entry keeps its event UID. Your calendar app decides how it handles a second import.

## Evidence you can produce on this Mac

| Activity | What the result establishes |
| --- | --- |
| Lesson quiz | A server-scored response to each of five questions. Explanations appear on submission. A repeat uses the same lesson bank. |
| Manifest exercise | A local static grader checked the submitted YAML. For a saved NetworkPolicy miss, compare the exact connection and preview the current draft before submitting a full check. |
| Troubleshooting case | The learner inspected a supplied snapshot, diagnosed the case and checked a repair against the fixture. The app tracks requested hints separately. |
| Kustomize overlay prediction | Open **Predict and check my Kustomize overlay** from cluster-06 or its lesson. Predict the replicas and the ConfigMap reference, then compare your answer with a real local render. The detail follow-up changes the generator input. **Local render verified** records what the client produced. You can reopen checks, predictions and requested hints from your account. |
| Offline client practicum | Run the supplied context and Kustomize exercises with kubectl, and render the included chart with Helm. Inspect the selected namespace, rendered resources, replica count and generated reference. Verification is local to the command line. [Exercises and cleanup](../labs/cka-local/README.md) |
| Final assessment | Each form has ten questions, two per domain, and a connected workload and ingress-policy capstone. Passing requires at least eight knowledge answers and all manifest requirements on the same attempt. The result identifies missed objectives and links to review. Two distinct forms are available before repeat practice. |
| CloudForge CKA mock pilot | Choose Form A or Form B. Each has four original, independently scored kubectl tickets on an approved disposable cluster. Setup precedes the explicit 30-minute start. [Take the pilot](../labs/cka-local/mock-pilot/README.md). |
| Optional timed live practical | Investigate one incident that combines Service routing, worker isolation and volume persistence. The server sets a 20-minute deadline after setup. Each requirement is scored from live observations. Open **Coach me from my live practical** on a result for one activity tied to its observed miss or the exact submission that resolved it. For a storage miss, **Practice this storage miss, then retry** links the result to guided marker readback and cleanup. A separate timed retry is optional. [Assessment guide](../labs/cka-local/practical/README.md) |
| Guided live Service repair | Start the [private live lab](http://127.0.0.1:3000/#live-lab). Its separate terminal verifier checks an approved environment, deployment, traffic, selector fault, repair, recovery and cleanup. Choose **Resume live lab** for unfinished work or **Start another live lab** for a new run with its own namespace. History retains the exact observation from each stage. See the [operator prerequisites and commands](../labs/cka-local/runtime/README.md). |
| Guided Deployment rollout | Open the lab from the Deployments lesson or workloads-01 objective map. Inspect the original response, the stalled revision and the recovery and cleanup records. [Learner and operator guide](../labs/cka-local/rollout/README.md) |
| Guided Pod incidents | Predict each change, then inspect the target and peer UIDs, container restart counts, ready endpoints and Service response. The Deployments lesson and workloads-04 objective map open the lab. [Learner and operator guide](../labs/cka-local/pod-incidents/README.md) |
| Guided storage-03 lab | Write a unique marker through a PVC and verify the exact readback after replacing the consumer Pod. The history records Pod, claim and volume identities and the observed reclaim outcome. [Learner and operator guide](../labs/cka-local/storage/README.md) |
| Cluster execution | Requires observations from a designated disposable cluster. The demo does not record API-server admission, controller reconciliation, network traffic or node maintenance as verified by a static result. |

Marking all lessons studied and passing a final completes this local course. You can take the final before finishing the readings, reopen a submitted result after restart, and retry without replacing that result. The course is a private study aid for the [pinned CNCF CKA v1.37 curriculum](https://github.com/cncf/curriculum/blob/f5ab45e0ed85cb38a23252a71eb05891e513da66/CKA_Curriculum_v1.37.pdf).

## Practical checks on a disposable cluster

The [workload and network repair lab](../labs/cka-local/runtime/README.md) has been verified on a real disposable cluster. Its saved run covers the ConfigMap-backed response, intended and denied traffic, and Service selector fault and recovery. See the [verification record](../IMPLEMENTATION_STATUS.md#first-real-cluster-cka-service-repair-verification) for the observed results and the repeat-run entry on this Mac.

The [storage-03 lab](../labs/cka-local/storage/README.md) also passed on this cluster. A different Pod read the writer’s exact marker from the original bound volume. Cleanup removed the claim, volume and backing directory. [Reopen the live evidence](http://127.0.0.1:3014/#storage-lab/b85427c1-69e6-4d77-a6a8-38c8402ef5d3).

The **workloads-01 rollout lab** passed on the dedicated cluster. Two original replicas kept serving when the new Pod failed readiness. Rollback restored the original Pod template and ReplicaSet at revision 3. The Service returned `summary` before, during and after the stall. Cleanup retained the namespace with zero run-owned workload objects. [Reopen the live run](http://127.0.0.1:3073/#rollout-lab/6878f8e9-c4ee-4b70-9109-ad58ce9ab115)

The **workloads-04 Pod incident lab** passed all three live incident checks. A readiness failure removed one endpoint with zero restarts. Liveness recovery increased the same Pod’s restart count to one. Deletion produced a new UID under the original ReplicaSet and restored two ready endpoints. The client read `summary` at each check. [Compare the live observations](http://127.0.0.1:3076/#pod-lab/e28a4a6e-f391-4419-bb56-256d5183b9b8)

The following are runtime observations to collect when the listed resources are available. The supplied examples, local client rendering, snapshots and semantic grading can be used now. For any later run use a separately designated disposable environment, record the starting state, and use the cleanup in the relevant lesson. Changes to node and cluster infrastructure require a restorable lab; deleting a namespace cannot undo those changes.

| Objective | Live observation | Additional resource needed |
| --- | --- | --- |
| cluster-01 | Check that a namespaced RoleBinding permits the intended verb and denies it in another namespace. | Two lab namespaces, test identity and permission to check its authorization. |
| cluster-02 | Observe kubelet and runtime readiness after checking node addresses, CRI endpoint and cgroup configuration. | An accessible disposable Linux node with kubelet and CRI runtime. |
| cluster-03 | Observe control-plane startup and worker registration after a kubeadm bootstrap and join. | Dedicated, resettable kubeadm control-plane and worker hosts with a compatible CNI. |
| cluster-04 | Observe a controlled upgrade and workload recovery after drain, version change and uncordon. | Version-compatible kubeadm lab nodes, spare capacity and a restorable backup. |
| cluster-05 | Observe API availability and etcd quorum through loss and restoration of one control-plane member. | Disposable HA control plane, stable endpoint and three healthy voting etcd members. |
| cluster-06 | Observe a local chart or Kustomize installation reconcile, verify its resources and remove only that installation. | Target cluster and lab namespace for release installation. The supplied chart, Helm CLI and client-only rendering were tested locally. |
| cluster-07 | Identify which runtime, network and storage component handled a Pod sandbox, connectivity and volume attachment. | Disposable cluster with observable CRI, CNI and CSI components. |
| cluster-08 | Observe a custom resource accepted after its CRD is established and reconciled by its operator. | Reviewed local CRD/operator bundle and a disposable cluster with extension installation rights. |
| workloads-02 | Confirm the intended container receives configuration after Pod creation from the referenced ConfigMap and synthetic Secret. | Namespace with an image that can report the synthetic test values. |
| workloads-03 | Observe HPA desired replicas respond to measured CPU demand. | Metrics Server, CPU requests and bounded test load in a lab namespace. |
| workloads-05 | Observe admission and scheduling decisions for requests, limits and node affinity. | Lab namespace with a LimitRange and nodes with controlled labels and capacity. |
| networking-01 | Observe Pod-to-Pod connectivity across two nodes. | A two-node CNI-enabled cluster and approved client/server images. |
| networking-02 | Observe allowed client traffic and excluded worker traffic on the selected port. | NetworkPolicy-enforcing CNI, two source Pods and a listening destination. |
| networking-03 | Follow a Service through its EndpointSlices and test each address type in the lesson. | Ready backends, reachable node port and a local LoadBalancer implementation for the LoadBalancer check. |
| networking-04 | Verify Gateway listener and HTTPRoute status, then send a request through the accepted route. | Gateway API CRDs, matching GatewayClass/controller and reachable listener. |
| networking-05 | Verify host/path routing to the expected backend through the selected IngressClass. | Ingress controller, class and local listener address. |
| networking-06 | Resolve a Service from the same and another namespace and inspect CoreDNS health during a lookup failure. | Cluster DNS, test Service and approved DNS client Pod. |
| storage-01 | Observe a dynamic provisioner create a volume for a claim. | Working CSI provisioner, StorageClass and disposable backing store. |
| storage-02 | Verify mount behavior and the backing asset’s disposition under the chosen reclaim policy. | Disposable storage driver and volume compatible with the access mode. |
| troubleshooting-01 | Trace a real NotReady node condition to its kubelet or runtime evidence and verify recovery. | Disposable node with approved host log access and restorable fault. |
| troubleshooting-02 | Diagnose a failing control-plane component and observe its recovery and API health. | Resettable control-plane node with component manifests and logs. |
| troubleshooting-03 | Compare live node and Pod consumption with requests and limits. | Metrics API with samples for a running workload. |
| troubleshooting-04 | Retrieve current and previous container output for the correct container after a restart. | Multi-container Pod with retained prior logs. |
| troubleshooting-05 | Trace an actual Service request to the intended ready backend and verify recovery after a selector repair. | Service, ready API and worker Pods, EndpointSlices and a local client. |
