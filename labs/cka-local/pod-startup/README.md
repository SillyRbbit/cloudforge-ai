# The Pod was scheduled. What blocked startup?

**CKA cluster-07 · snapshot exercise · revision 1.** This offline companion to *Route a runtime, network or volume symptom* presents the same ticket in three synthetic packets. Each begins with an inventory Pod assigned to worker-1 whose api container is waiting. The Python standard-library CLI reads local files and keeps choices in memory.

## Walkthrough

From the worktree root, run

```sh
python3 labs/cka-local/pod-startup/exercise.py
```

1. Choose a packet. Open **pod** and **events**. First compare the Pod readback’s **uid** with the event’s **podUID**. The archived FailedScheduling event names the same Pod but has an older UID. Check nodeName, event node, timestamp and attempt before following an error.
2. Inspect kubelet, runtime, network, storage and registration cards in any order. The records are normalized excerpts on one UTC clock. Attempt IDs correlate operations within a packet. A host service or registration inventory applies to its named node. Link it using the socket or driver and observation time.
3. Choose **assess**. If the symptom is all you have, choose **unknown** and select the next card. Otherwise identify the failed operation, choose its interface, and enter the smallest complete set of inspected record IDs in any order. Each choice receives separate feedback. You can revisit a card and retry.
4. Predict which operation would demonstrate recovery. The synthetic follow-up shows the same Pod on a new attempt. Match the operation to the incident and follow its timestamp to container start. Readiness needs a later Ready condition. Application behavior needs a request and the expected response. Enter **q** to leave.

## Fixture review

| Packet | Correlated incident evidence | Observed synthetic recovery |
| --- | --- | --- |
| A | The kubelet dial failed before RPC delivery. Worker-1’s stopped containerd service owns that exact socket. The trace records zero successful sandbox creations for this attempt. | RunPodSandbox succeeded on the configured endpoint. The api container started in the returned sandbox. |
| B | The outer sandbox error and runtime acceptance refer to the sandbox whose ADD operation reached the allocator. Its configured pool had zero allocatable addresses. | ADD allocated 192.0.2.68 from 192.0.2.64/28 for the retry sandbox, then api started there. |
| C | The Pod’s FailedMount event names the bound PV. The PV names disk.csi.example.test, missing from worker-1’s complete driver list. Worker-2 has the driver. | NodePublishVolume succeeded on worker-1 for that driver and inventory-vol-3, then api started. |

The lesson’s pinned upstream sources describe the kubelet/runtime interface, network plugins used for Pod networking, and CSI storage operations. The allocator, evidence IDs and traces are fictional. Each packet supplies its own sequence of observed operations. [Container Runtime Interface](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/containers/cri.md) · [Network plugins](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/extend-kubernetes/compute-storage-net/network-plugins.md) · [CSI volumes](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/storage/volumes.md#csi)

## Local verification

```sh
python3 -B -m unittest discover -s labs/cka-local/pod-startup -v
```

All 11 tests passed. They checked the three incident timelines, binding and registration identities, both equivalent CNI outer-error citations, independent scoring, and deferring a diagnosis to inspect another card. Negative checks included blaming scheduling after assignment, mistaking a wrapped ADD error for a stopped runtime, citing the stale event or unseen records, and treating the claim binding or worker-2 registration as mount proof. Altered retry records with mismatched identities, operation data, or timestamps failed the recovery check.

Separate smoke runs used the launch command above for A, B and C. Each earned all three diagnosis checks and reached its operation-specific follow-up. Packet A also exercised the insufficient-evidence path. Each retry showed api starting for the original Pod UID. All outcomes are snapshot exercise evidence.
