# Why does this NodePort work on only one node?

**CKA networking-03 · snapshot exercise · revision 1.** Two synthetic tickets trace one external client’s GET /inventory request through a NodePort Service to a ready backend. All timestamps are UTC. The CLI reads checked-in JSON, keeps choices in memory and performs no networking.

## Walkthrough

From the worktree root, run

```sh
python3 labs/cka-local/nodeport-local/exercise.py
```

1. Choose packet `a` or `b` and open `requests`. Compare **destinationIP** and **destinationPort** in RA and RB. Look up both addresses on the nodes card. Both belong to the configured eligible NodePort address range.
2. Open the Service card. Trace the three distinct fields: `nodePort` on the node, `port` on the Service and `targetPort` on the backend. Read the external traffic policy.
3. Open the Pod and EndpointSlice cards. The slice card lists all endpoints for this Service at that observation. Trace each endpoint’s nodeName, address, readiness and targetRef UID to its Pod. All supplied endpoints are non-terminating.
4. Choose `assess`. Identify the first mismatch, cite inspected record IDs and select the smallest authorized repair. Each choice receives separate feedback. Choose `unknown` to defer judgment and inspect another card. Cards can be reopened in any order.
5. Predict what would prove recovery before opening the follow-up. Then compare each external request with the actual inventory response and the ready local backend UID. Type `q` to leave.

## Fixture review

The external client is 198.51.100.24. The eligible node IPs are 192.0.2.11 and 192.0.2.12. The Service publishes TCP NodePort 31080, Service port 8080 and backend port 8000. Both tickets require externalTrafficPolicy Local.

| Packet | Decisive incident evidence | Synthetic recovery |
| --- | --- | --- |
| A | RB targets worker-b at 31080. The sole ready endpoint belongs to worker-a. Local external routing leaves worker-b without an eligible inventory backend. | One additional replica on worker-b becomes ready. Its Pod UID appears in the Service’s EndpointSlice and in the inventory response through 192.0.2.12:31080. Worker-a still responds from its original Pod. |
| B | Both nodes have ready local endpoints. RB targets worker-b at 8080, the Service port. The published NodePort is 31080. | The corrected probe reaches 192.0.2.12:31080. Both response UIDs match their original ready local Pods. The Service, workload and endpoints are preserved. |

The course-pinned sources describe the published node port, the target port, endpoint locality and conditions, and forwarding external traffic under Local policy. The transcripts and response bodies containing backend identity are fictional. [Kubernetes Services](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/services-networking/service.md#type-nodeport) · [EndpointSlices](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/services-networking/endpoint-slices.md) · [External traffic policy](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/reference/networking/virtual-ips.md#external-traffic-policy)

## Local verification

```sh
python3 -B -m unittest discover -s labs/cka-local/nodeport-local -v
```

All 11 tests passed. They checked both diagnoses, independent grading, swapping repairs, switching policy, confusing the three ports, and deferring from the ticket or a timeout. Negative recovery tests included a remote response UID, a terminating or unready endpoint, a substituted original Pod, a response from the wrong application and worker-a alone.

Separate smoke runs through the launch command completed both packets. In A the original worker-a UID ended in 102 and the new worker-b UID ended in 103. In B the original UIDs ending in 202 and 203 served the corrected checks. All four follow-up responses recorded inventory HTTP 200 through the contacted node at 31080. These results are snapshot exercise evidence.
