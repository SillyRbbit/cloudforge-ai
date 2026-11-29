# The PVC is gone. What happened to the backing volume?

**CKA storage-02 · snapshot exercise · fixture revision 1.** This offline companion to “Trace a storage claim to its volume” asks whether a storage cleanup ticket can close after the last consumer stops and the claim disappears. Each case uses fictional records. The CLI reads checked-in JSON and keeps your choices in memory.

## Walkthrough

From the worktree root, run

```sh
python3 labs/cka-local/volume-reclaim/exercise.py
```

1. Choose packet A or B and open **Last binding before deletion**. Compare the PVC’s `metadata.uid` with the PV’s `spec.claimRef.uid`. Check the namespace and name, then match the PVC’s `spec.volumeName` to the PV’s `metadata.name`. Read `spec.csi.driver` and `spec.csi.volumeHandle` from that PV. The archive card contains a different incarnation of the same claim name.
2. Inspect the six cards in any order. Compare the StorageClass default to the bound PV’s effective reclaim policy. Check the times and look up the original driver and handle in the storage inventory.
3. Select **Assess the original asset**. Choose the asset, predict its lifecycle, and decide what the first observations support. Each answer receives separate feedback. You can revisit the cards after a miss.
4. Predict which evidence would establish the outcome, then request the later snapshot. Read the Kubernetes and storage records before choosing the final ticket disposition. Enter `q` at any prompt to leave.

## Case review

| Packet | Binding and first observation | Evidence at follow-up |
| --- | --- | --- |
| A · Retain override | Before deletion, the approved change set the original PV to Retain. The claim is gone at 09:04 UTC. The PV is Released and inventory shows its handle present. | At 09:10 the same PV and asset still exist. Close as **retained for owner handoff**. A read or restore test would be needed to establish readability or backup recoverability. The ticket grants no deletion authority. |
| B · Delete | At 09:04 UTC the original PV has a deletion timestamp and a CSI provisioner finalizer. The asset is still present. Record **cleanup pending**. | At 09:10 the packet includes the provisioner’s completed deletion at 09:08, an absent PV and an authoritative NotFound for the matching driver and handle. Close as **deletion verified**. |

The bound PV controls reclamation. A dynamically provisioned PV starts with its class’s reclaim policy, which an operator can later change on the PV. A deletion timestamp records a request in progress. The fictional provisioner receipt and authoritative inventory in these packets supply the backing-storage observations. [Course-pinned Persistent Volumes guidance](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/storage/persistent-volumes.md#reclaiming) · [Course-pinned Storage Classes guidance](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/storage/storage-classes.md#reclaim-policy)

## Local verification

```sh
python3 -B -m unittest discover -s labs/cka-local/volume-reclaim -v
```

All 13 tests passed. They covered both correct paths, the class-default error, premature closure, the archived same-named claim, missing or mismatched deletion evidence, the limits of a positive inventory lookup, independent scoring, arbitrary card order and explicit follow-up. Subprocess tests launched the CLI from a disposable directory. Separate smoke runs of the launch command above reached retained handoff for `disk-104` and pending followed by verified deletion for `disk-202`. Both outcomes are synthetic.
