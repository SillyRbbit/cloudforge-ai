# Prove data survives Pod replacement

A container writes a file under its mounted claim. Your task is to show that a different Pod can read those exact bytes from the same volume. A matching filename, a second Pod in Running state, or two identical Pod names would each leave that question open.

Open the [storage lab on the verification Mac](http://127.0.0.1:3014/#storage-lab) or choose **Open live storage lab** from the storage-03 objective. Start or resume a run. Run each command shown by the course in a terminal in the SSD checkout, then select **Refresh observations**. History links reopen the saved observations.

| Step | What to look for |
| --- | --- |
| Prepare and preflight | The operator checks the dedicated cluster and approved StorageClass before creating the run namespace. Inspect the captured class identity, binding mode and reclaim policy. |
| Write | The verifier creates the run’s claim and writer. With delayed binding, scheduling the writer lets Kubernetes choose suitable storage. Once bound, the writer mounts the claim and verifies a unique synthetic marker. Record the writer UID, claim UID, volume name and UID. |
| Replace | The verifier retires the recorded writer and starts a different Pod with the same claim mounted read-only. Compare the two Pod UIDs, the claim and volume identities, and the exact marker read back. The data survives because Kubernetes remounts the volume that holds the file. The replacement does not recreate it. |
| Cleanup | The verifier removes the owned consumer and claim with identity checks. Under Delete, look for both the original volume object and its run-specific backing directory to disappear. Under Retain, look for the same volume to become Released and its directory to remain. The empty run namespace stays available for inspection. |

The result applies to replacement of the consumer Pod on this node. Node loss and backup restoration are separate storage behaviors. A failed check keeps the stage open. Inspect the recorded reason, address the prerequisite or observation, then retry the same command. Only verified replacement and verified cleanup following a successful write can complete this run. Ending early leaves an incomplete result.

If you linked this run from a timed storage miss, choose **Return to linked storage practice** on the run or any saved observation. That page shows your original grade, the verified replacement and cleanup evidence as they arrive, and a choice to revisit the timed practical.

## Operator prerequisites

Use the [Service lab operator profile](../runtime/README.md#configure-the-operator-terminal-once) for the dedicated local cluster and owner database. Add **both** optional fields `storage_class` and `storage_class_uid` using independently confirmed values for an existing class. In explicit terminal mode, supply `LAB_STORAGE_CLASS` and `LAB_STORAGE_CLASS_UID` alongside the complete existing target settings. The owner web services have no cluster execution endpoint.

The supported backing for this exercise is the disposable K3s local-path provisioner on the dedicated k3d server. It must be running, and its approved class must use known binding and reclaim behavior. The terminal needs read access to the local Docker socket to inspect the exact PV directory inside the verified node. The verifier checks the node’s cluster identity before inspecting that directory. The operator observes reclaim through both the Kubernetes API and a read-only directory check. The storage controller owns reclaim. A Retain class leaves its allocation on the node and requires operator management before future reuse.

The verification Mac now has the provisioner from its pinned K3s release and a dedicated, non-default class named `cloudforge-disposable` with WaitForFirstConsumer and Delete. Its name and UID are pinned in the private terminal profile. Open the saved [replacement observation](http://127.0.0.1:3014/#storage-lab/b85427c1-69e6-4d77-a6a8-38c8402ef5d3/6dfd97b0-f012-4a57-af84-b3a9a1e76f2d) to see both Pod UIDs and the recovered marker. Choose **Start another live lab** to repeat the exercise with a fresh claim. On a cluster without an approved class, preparation records the missing capability before creating a namespace.

For the Kubernetes binding model, see [Persistent Volumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/) and [Storage Classes](https://kubernetes.io/docs/concepts/storage/storage-classes/). For the node-local dependency, see the [K3s storage guide](https://docs.k3s.io/add-ons/storage) and the [bundled manifest for the target K3s release](https://github.com/k3s-io/k3s/blob/v1.34.13%2Bk3s1/manifests/local-storage.yaml).
