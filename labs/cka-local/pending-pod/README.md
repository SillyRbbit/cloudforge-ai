# Why is this Pod still Pending?

**CKA workloads-05 · offline snapshot exercise · revision 1**

“The API Pod was admitted but remains Pending.” You have the same ticket in two environments. Your job is to identify what excludes each node and find a single change that makes placement possible.

From this checkout, launch with Python 3.8 or later:

```sh
python3 labs/cka-local/pending-pod/exercise.py
```

1. Choose **1. Harbor**. Read the Pod’s request and required label, then compare them with each node’s inventory. The scheduler event summarizes the scheduling attempt across the nodes.
2. For each node, choose its blocker and the smallest set of comparisons that establishes it. CPU is in millicores (1000m = one CPU). Treat the current CPU-usage sample as a separate measurement.
3. Submit one proposed change. Compare the before and after for both nodes, including any node that remains ineligible. Retry by launching the exercise again, or choose **2. Orchard** for a different placement decision. Enter **q** to leave any prompt.

The program reads synthetic JSON, applies one hypothetical change to an in-memory copy and reports every eligible node. Both fixtures assume two ready, schedulable nodes, one single-container Pod and sufficient resources other than CPU. The required affinity consists of one label expression with the operator `In`. These cases model filtering only. They produce no binding or live cluster evidence.

### Why the two comparisons matter

Subtract the sum of the CPU requests already assigned to a node from its allocatable CPU. The incoming request fits when it is at most that remainder. A quiet node can still have substantial CPU reserved. [Kubernetes resource management](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/#how-pods-with-resource-requests-are-scheduled) · [Kubernetes scheduler CPU fit implementation](https://github.com/kubernetes/kubernetes/blob/v1.34.0/pkg/scheduler/framework/plugins/noderesources/fit.go)

A required node-affinity expression must match at scheduling time, including when a node has ample CPU. This builds on the [workloads-05 lesson and worked example](../../../services/api/cloudforge/content_packs/cka-starter-v4.json). [Kubernetes node affinity](https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/#node-affinity)

### Fixture review and verification

The following review notes contain solutions. Both v1 cases received an author technical and editorial review against the scheduling lesson and the linked Kubernetes sources. The review checked the event counts against the individual nodes, each cited comparison against the inventory, and all six proposed changes against the two filters.

| Fixture | Original observations | Tested changes |
| --- | --- | --- |
| Harbor v1 | Quay matches the SSD requirement but has 2000m − 1500m = 500m for a 750m request. Jetty has 1400m available and an HDD. | Completing the 250m index job on Quay gives an exact 750m fit. Lower measured use on Quay or freeing requests on Jetty leaves the Pod Pending. |
| Orchard v1 | Grove has 600m available and Ridge has 1000m for a 600m request. Neither has the required legacy pool label. | Allowing both approved API pools makes both nodes eligible. Allowing only west-api makes Ridge eligible. Releasing the batch job alone leaves both excluded. |

Run the checks from this checkout:

```sh
python3 -B -m unittest discover -s labs/cka-local/pending-pod -v
```

All nine tests passed. Five fixture tests covered the six changes, exact fit and a 1m shortfall, a missing label, combined blockers, misleading CPU usage and preservation of the starting fixtures. Four CLI tests ran from disposable working directories with an empty executable search path. They exercised both tickets, independent feedback for diagnosis and evidence, a change that leaves the Pod Pending, listing multiple eligible nodes, invalid input and quitting.
