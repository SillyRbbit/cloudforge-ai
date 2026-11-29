# Why didn’t the third replica start?

**CKA troubleshooting-02 · snapshot exercise · revision 1.** This offline companion to *Locate the failed control-plane component* follows an accepted scale request from the Deployment to its ReplicaSet, then to a Pod and its node assignment. Both packets use one control-plane host and a stable Pod template. All data is fictional. The standard-library CLI reads local JSON and keeps choices in memory.

## Walkthrough

From the worktree root, run

```sh
python3 labs/cka-local/third-replica/exercise.py
```

1. Choose packet `a` or `b`. Open **replicas**, then **pods**. Match the ReplicaSet UID to each Pod’s controller owner UID. Compare the ReplicaSet’s desired count with the number of Pods it owns. If you find a third owned Pod, inspect its nodeName.
2. Use **scale** and **deployment** to compare the API readback with the generation the controller observed. **scheduling** shows placement constraints, available capacity, and events. Check each event’s timestamp and Pod UID. **host** shows the component states observed on cp-1 at the time of the incident. Cards can be opened repeatedly in any order.
3. Choose **assess**. Identify the first missing change, cite the component observation you inspected, and select the smallest recovery. You receive separate feedback on each. You can revisit the cards and retry.
4. Predict what would prove the selected recovery. Then examine the synthetic timeline and trace all three Ready Pods to the intended ReplicaSet and Deployment. To verify application behavior you would also need a successful request and the expected response. Enter `q` to leave.

## Fixture review

Both timelines start with two Ready Pods owned by the existing ReplicaSet. The scale changes replicas from two to three and the Deployment generation from 7 to 8. Its template revision stays b7f4. A separate Job controls a Pod with the same inventory label. The component inventory and both workload inventories use the same incident timestamp.

| Packet | First missing change and confirming evidence | Recovery witness |
| --- | --- | --- |
| A | The Deployment still reports observedGeneration 7 and the existing ReplicaSet still wants two Pods. The current host record shows the controller manager stopped before the scale while the scheduler remains healthy. | The same ReplicaSet scales to three at 10:05:06 UTC and creates the third Pod one second later. The two original UIDs and the new UID are all Ready in the follow-up. |
| B | The Deployment reports observedGeneration 8. The owned ReplicaSet wants three and has created three. The newest has no assigned node. Worker capacity fits the request and the current host record shows the scheduler stopped. | The same third Pod UID receives its binding to worker-1 at 10:05:07 UTC. Its creation time is preserved. All three owned Pods are Ready. |

The archived insufficient-CPU event predates the change and refers to a different Pod UID. A **fresh** FailedScheduling event from the scheduler for the **actual pending UID** would show that the scheduler had evaluated it. That counterfactual would redirect investigation toward constraints and capacity. The component responsibilities and the choice of node-local component evidence were checked against the lesson’s pinned guidance. [Kubernetes architecture](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/architecture/_index.md#control-plane-components) · [Debugging the cluster](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/tasks/debug/debug-cluster/_index.md#control-plane-nodes)

## Local verification

```sh
python3 -B -m unittest discover -s labs/cka-local/third-replica -v
```

All 10 tests passed. They exercised both correct diagnoses, swapped stages and repairs, ambiguous API results, stale events, host inspection and retry, and the proof required before follow-up. Altered follow-ups with a different Deployment, a missing owned Pod replaced in the count by the Job-owned Pod, a duplicate UID, or a newly substituted Pod in the scheduler case failed verification.

Separate smoke runs through the walkthrough command completed both packets and earned all three diagnosis checks. Packet A recorded scaling ReplicaSet UID ending in 102 and creating Pod UID ending in 105. Packet B bound Pod UID ending in 205 to worker-1. Both follow-ups verified three Ready Pods in the original ownership chain. The smoke runs used only the supplied snapshots.
