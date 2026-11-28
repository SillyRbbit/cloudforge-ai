# Is the API endpoint down, or has etcd lost quorum?

**CKA cluster-05 · snapshot exercise · revision 1**

“After a control-plane outage, the operator cannot save a ConfigMap.” This exercise extends *Design a control plane that survives a node loss*. Trace one write from the operator to the API server and then to etcd. All excerpts are fictional. The CLI reads only its bundled JSON files and holds answers in memory.

## Walkthrough

Launch from the worktree root with Python 3:

```sh
python3 labs/cka-local/control-plane-ha/exercise.py
```

1. Choose **a** or **b**. Open **client**, then **api**. Compare the operator’s configured server with the destination and outcome of their timestamped PATCH. Did any API server return an HTTP response?
2. Inspect **lb**, **nodes**, and **peers** in any order. The load balancer checks TCP port 6443. Match each stacked node to its failure domain and original voter ID. The peer card lists every working bidirectional pair in the window.
3. Choose **answer**. Enter quorum as required votes/configured voters, then choose the failing layer, decisive comparison, and smallest repair. Predict what would establish recovery before the follow-up opens. Each of the five decisions receives separate feedback. **Retry** reopens the original window.
4. In the follow-up, read the operator’s PATCH and subsequent GET. Compare the endpoint, ConfigMap path, returned resource version, and value of `data.shift`. Relaunch to inspect the other case.

## Fixture review

Both packets use the same three configured members. A strict majority needs two votes. A surviving voter can remain online while unable to form a majority. Restoring an existing member preserves the denominator. [Official etcd quorum FAQ](https://etcd.io/docs/v3.6/faq/#what-is-failure-tolerance) · [etcd majority failure and recovery](https://etcd.io/docs/v3.6/op-guide/failures/#majority-failure)

| Observation | Shift A | Shift B |
| --- | --- | --- |
| Operator’s initial write | The client targets offline cp-1. The connection times out before HTTP. | The shared endpoint routes to cp-3. The API returns HTTP 500 with a storage timeout. |
| Decisive comparison | One second later a PATCH on the same object succeeds through the shared endpoint. Voters e2 and e3 can communicate. | Only e3 is online after rack-west loses connectivity. No peer pair is available. The correlated trace records an uncommitted proposal. |
| Smallest effective recovery | Select the shared endpoint. The healthy voter pair stays the same. | Restore the rack path to cp-2. Original voters e2 and e3 reconnect. The operator keeps the shared endpoint. |
| Recovered write | The operator’s PATCH and GET through the corrected path both return `shift-verified-a`, resource version 819. | After the pair reconnects, the operator’s PATCH and GET both return `shift-verified-b`, resource version 927. |

The HTTP 500 and storage trace are specific to Shift B. The error alone cannot identify quorum loss. A TCP probe describes listener reachability. The matching PATCH and GET provide application-level evidence for the recovery in each supplied snapshot.

The review used the Kubernetes documentation revision pinned by the course, `8817d358864b70a9710c5ad34f78df6a239be33d`. The topology guide describes colocated API servers and etcd members. The HA setup guide describes the stable endpoint and TCP load-balancer checks. [Stacked etcd topology](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/setup/production-environment/tools/kubeadm/ha-topology.md#stacked-etcd-topology) · [API server load balancing](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#create-load-balancer-for-kube-apiserver)

## Local verification

```sh
python3 -B -m unittest discover -s labs/cka-local/control-plane-ha -v
```

Nine tests passed on Python 3.12.1. Four fixture checks verified topology, chronology, routing, voter connectivity, and matching write/readback evidence. Two grading tests checked independent feedback, swapped repairs, using online counts as denominators, and treating TCP or backend health as recovery. Three subprocess tests exercised card order, reinspection, retry, and withholding the follow-up until the learner selected sufficient proof. Both cases also passed separate smoke runs through the documented launch command with disposable terminal input.
