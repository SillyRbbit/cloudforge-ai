# Why is this volume claim still Pending?

**CKA storage-01 · snapshot exercise · revision 1**

“The inventory-data claim is Pending.” Two cases use the same ticket. Decide whether the intended workload has reached the scheduler, then trace the resulting volume back to the original claim. All cards are synthetic Kubernetes field excerpts. The exercise runs locally with Python 3.8 or later and keeps answers in memory.

### Walkthrough

Launch from the root of this worktree.

```sh
python3 labs/cka-local/pending-pvc/exercise.py
```

1. Choose **Cove**, then **Namespace Pod inventory and claim references**. Look for a Pod in the claim’s namespace that actually references `inventory-data`.
2. Open the StorageClass and the original workload manifest. Compare what the manifest requests with what the namespace inventory shows. You can inspect all six evidence cards in any order and reopen them.
3. Choose **Submit choices**. Diagnosis, decisive evidence, and smallest effective action each receive separate feedback. An effective action opens the synthetic follow-up even if an earlier choice needs another look.
4. Trace `PVC.spec.volumeName` to a PV. Read its `spec.claimRef`, then choose the volume and the UID that identify the **original** claim. The binding result is separate from the three earlier choices.
5. Relaunch and choose **Mesa**. Compare the Pod’s node field in the inventory with the manifest as originally submitted. Press `q` at any prompt to finish.

### Fixture review · contains solutions

Both v1 cases received author technical and editorial review against the CKA lesson **Trace a storage claim to its volume** and the Kubernetes references below. They assume ready, schedulable nodes, a compatible synthetic CSI provisioner, sufficient storage, and a StorageClass using `WaitForFirstConsumer` and `Retain`. The Pod list is complete for the depicted namespace at ticket time. Follow-ups illustrate binding only. Verifying a mount or data persistence would require additional observations. [Course lesson pack](../../../services/api/cloudforge/content_packs/cka-starter-v4.json)

| Case | Decisive evidence and smallest effective action | Follow-up |
| --- | --- | --- |
| Cove v1 | No Pod in `cove-stock` references the claim. The approved inventory manifest already mounts it and allows either ready node. Start that workload as written so the scheduler can select a node. | `inventory-data` names `stock-disk-046`. Its PV references the original UID ending in `0011`. The released `stock-disk-019` references an older UID ending in `0010`. |
| Mesa v1 | The existing inventory Pod references the PVC. Its pre-admission manifest explicitly sets `spec.nodeName: mesa-02`. Recreate the consumer with that field omitted and `nodeSelector: {kubernetes.io/hostname: mesa-east}`. The node card shows that this label selects the required host. | The replacement has a new Pod UID and runs on `mesa-02`. The original claim names `stock-disk-027`, whose reverse reference matches its UID. The retained `stock-disk-012` points to the older claim. |

With delayed binding, the scheduler’s node selection gives a topology-aware provisioner the placement information it needs. Setting `nodeName` in the submitted Pod spec bypasses that step. A node name seen only on a live Pod does not establish who set it. [Kubernetes StorageClasses and volume binding mode](https://kubernetes.io/docs/concepts/storage/storage-classes/#volume-binding-mode)

A bound PV and PVC reference each other. The UID distinguishes the original PVC from a later or earlier object with the same namespace and name. A retained PV can still identify its former claim after release. [Persistent volume binding](https://kubernetes.io/docs/concepts/storage/persistent-volumes/#binding) · [Retain reclaim policy](https://kubernetes.io/docs/concepts/storage/persistent-volumes/#retain) · [Kubernetes object UIDs](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/#uids)

### Verified locally

```sh
python3 -B -m unittest discover -s labs/cka-local/pending-pvc -v
```

Nine tests passed on SSD base `d20a6a0`. They checked both packets’ mounts, class and identities, all 120 combinations of diagnosis, evidence and action, and independently broken binding references. CLI journeys ran in empty temporary directories with an empty executable search path and a Python audit hook that rejects network and process execution.

Both successful paths scored 3/3 and verified the binding. Waiting longer or dropping the required host constraint in Mesa scored 2/3 and withheld the follow-up. Blaming the provisioner based on Pending alone while choosing the effective action scored 1/3 and opened the follow-up. Selecting a stale PV or citing the older UID failed the binding check while preserving the original 3/3. The checks also covered repeated cards, invalid input and quitting.
