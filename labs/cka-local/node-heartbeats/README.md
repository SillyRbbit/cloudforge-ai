# Why is this worker NotReady?

**CKA troubleshooting-01 · snapshot exercise · revision 1.** This offline companion to “Triage a node that stops reporting” uses two synthetic tickets. The worker name and ticket wording are the same in each. Each packet uses one UTC clock and a configured node-monitor grace period of 50 seconds. The Python CLI reads checked-in records and keeps choices in memory.

## Walkthrough

From the worktree root, run

```sh
python3 labs/cka-local/node-heartbeats/exercise.py
```

1. Choose `a` or `b`. Open `conditions` and find the **current** condition whose type is Ready. Compare its `status` with the Lease’s `spec.renewTime` in `leases`. Compare the two Lease reads with each other and the second renewal with its observation time.
2. Inspect `summary`, `kubelet` and `runtime` in any order. Cards can be reopened. For a diagnosis using only control-plane evidence, choose `assess` after reading the condition and the Leases. If the cause is still unknown, say so and choose to inspect the host. You can then continue the same ticket.
3. Submit the control-plane conclusion, the observation that identifies the failed service, and the smallest supported action. Each receives separate feedback. Revisit the evidence after a miss.
4. Predict what would establish recovery. The follow-up appears after a supported repair and proof choice. Check the UID, the current Ready condition and both later Lease renewals. Type `q` at any prompt to leave.

## Fixture review and verification

| Packet | What the API recorded | What the worker recorded |
| --- | --- | --- |
| A | Ready=False, reason KubeletNotReady. Lease renewals advanced from 10:01:50 to 10:02:00. | The running kubelet logged a connection refusal at 10:01:58 on its configured CRI endpoint. At 10:02:02 the matching containerd unit was stopped. Restore the runtime. |
| B | Ready=Unknown, reason NodeStatusUnknown. At 10:02:02 the last renewal was 10:00:20, 102 seconds earlier. The controller had marked Ready unknown after the 50-second grace period. | The host recorded the kubelet stopping at 10:00:22. At 10:02:02 it remained stopped while the runtime reported RuntimeReady=true. Restore the kubelet. |

The distinction follows the course-pinned guidance on condition status and the two heartbeat mechanisms. Node status and Lease updates are independent. The last renewal gives the last observed heartbeat. Identifying the stopped process takes a host observation. [Nodes and node heartbeats](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/architecture/nodes.md#node-heartbeats) · [Node Status and conditions](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/reference/node/node-status.md#conditions)

In both follow-ups the original Node UID reports Ready=True at 10:02:57. Its Lease advances from 10:03:00 to 10:03:10 across the later reads. Together these records establish node recovery in the packet. Application recovery would require a request through the inventory Service and the expected response.

Run the tests from the worktree root

```sh
python3 -B -m unittest discover -s labs/cka-local/node-heartbeats -v
```

All 10 tests passed locally. Checks covered timing and identity, out-of-order card inspection, both correct paths, swapped repairs, stopping at an evidence-limited conclusion, a fresh Lease paired with Ready=False, and rejection of an archived Ready=True condition. Altered follow-ups with the wrong UID or stalled renewals failed the recovery check. Separate smoke runs through the launch command completed both packets. Packet B accepted the intermediate unknown diagnosis and continued to the stopped-kubelet evidence. All observations and outcomes are synthetic.
