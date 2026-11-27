# Did my container restart, or was my Pod replaced?

Open **Deployments** in the CKA course and choose **Open Pod incident lab**. The workloads-04 objective map and lab history open the same exercise. Your ticket reports that one replica stopped receiving traffic and later recovered. Use the target’s Pod UID, container restart count and ready Service endpoints to determine what happened.

1. Start the lab or resume your existing run. From the checkout connected to this demo’s local SQLite database, run the displayed `plan` command. Check the context, HTTPS endpoint, cluster UID, namespace, image and cleanup scope. Approve this specific run in the operator terminal before preparation. Keep the kubeconfig there. [Terminal profile setup](../runtime/README.md#configure-the-operator-terminal-once)
2. Follow the displayed commands for preparation, preflight, deploy and baseline. After each command, choose **Refresh observations**. Fixture revision 1 deploys two API replicas behind a ClusterIP Service and one client. Each uses the preloaded `busybox:1.36.1` image with pull policy `Never`. The verifier selects one particular Pod as the target and tracks the other as its peer.
3. Save one prediction before each incident. You may request one hint for the run. After the verifier records a check, inspect **Before** and **After**. You can return to your exact prediction even when it differed from the observation.

| Incident | What to compare |
| --- | --- |
| Readiness failure and restoration | The selected Pod leaves the ready Service endpoints while its UID and restart count stay fixed. It rejoins with the same identity and count. The other Pod serves throughout. |
| Liveness failure | In the same Pod, the API container’s restart count rises by one. Both endpoints are ready after recovery. A one-shot marker in the Pod’s `emptyDir` ties the restart to this incident. |
| Pod deletion | The target UID disappears. A replacement with a different UID becomes ready under the saved ReplicaSet. Compare the peer UID and the response through the Service. |

4. Run cleanup. The verifier removes the run-owned Deployment, Service and client, verifies their descendants are gone, and retains the namespace. A verified full sequence plus cleanup earns the live pass. Cleanup is also available if you end the lab early.
5. Reopen the run and select a numbered record to see the evidence from that check. Predictions and optional hint use have separate entries. Rehearsals use the **Synthetic test evidence** label.

After an interruption, reopen the same run, refresh it and use its current command. Marker state protects the selected container from a second liveness fault. Deletion uses the selected Pod UID, a run-owned finalizer and a receipt on the Deployment so a retry can finish without deleting the replacement. If ownership cannot be verified, the run stays resumable. [Revision 1 fixture](v1/resources.yaml)
