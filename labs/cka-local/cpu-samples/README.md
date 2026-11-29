# Which workload accounts for the worker’s CPU increase?

**CKA troubleshooting-03 · snapshot exercise · fixture revision 1.** This offline companion to *Interpret resource usage across Pods and nodes* asks which workload accounts for a change in the inventory worker node’s measured CPU. Each ticket uses two single-container Pods. The CLI keeps submissions in memory until you quit.

## Walkthrough

From the worktree root, run

```sh
python3 labs/cka-local/cpu-samples/exercise.py
```

1. Choose packet `a` or `b`. Open `node` and `cpu`. Compare **timestamp** and **window** first. The timestamp is the UTC end of the interval over which CPU was averaged. Match each container reading to its corresponding node interval.
2. Use `pods` to trace namespace, Pod UID, container and node. Use `limits` to inspect the requests and limits in effect across the packet. Reopen any card in any order.
3. Choose `assess`. Identify the largest current consumer, calculate the changes, identify the workload that accounts for the node increase and cite the worker’s two sample IDs in order. Use `unknown` for an unsupported conclusion and `missing` for an absent citation. Numeric answers accept millicores or cores, such as `250m` or `0.25 cores`. A bare number means cores.
4. If an observation is missing, specify the UID, container, target timestamp and window using the request menu. Inspect the returned reading and submit the follow-up. The final recap includes the initial answer, follow-up and any retries in order. Type `q` to leave.

## Fixture review

| Packet | Available measurements | Supported interpretation |
| --- | --- | --- |
| A | Both node and Pod samples cover 60-second windows ending at 10:01 and 10:02 UTC. The node rises from 900m to 1300m. The API stays at 600m. The worker goes from 100m to 500m. | The API uses the most CPU at the end. The worker accounts for the 400m increase. Subtracting both Pods from the node total leaves 200m in each window. |
| B, initial | The node and API readings match A. W1 covers the first worker window. W0 ends at 09:59, before both target windows. | The node increase is measurable. The worker’s change and the second-window ranking are unknown. The fixture supplies no independent measurement of the remaining node CPU from which to infer the missing sample. |
| B, requested follow-up | W2 reports 500m for the original worker UID and container in the 60-second window ending at 10:02 UTC. | W1 and W2 now support worker attribution. The initial insufficient-evidence judgment remains in the recap. |

Both containers request 250m and have a one-core limit. CPU use can exceed a request. To establish throttling, inspect container CPU throttling counters across the same interval. To establish application latency, inspect timed requests or latency traces. These packets contain neither measurement. The teaching excerpts use normalized synthetic records with explicit placement and identity. [Course-pinned resource metrics pipeline](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/tasks/debug/debug-cluster/resource-metrics-pipeline.md#cpu) · [Course-pinned resource management](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/configuration/manage-resources-containers.md)

## Local verification

```sh
python3 -B -m unittest discover -s labs/cka-local/cpu-samples -v
```

All 11 tests passed. Checks covered both packets, equivalent units, sample identity and window mismatches, missing-as-zero, stale or reversed citations, confusing peak rank with change, unsupported impact claims, and preserving the initial assessment through a follow-up retry. The CLI tests used disposable working directories.

Separate smoke runs through the walkthrough command completed both packets. Packet A recorded the API as the largest consumer and the worker as the contributor. Packet B recorded an unknown worker delta, then recorded 400m after explicitly requesting W2. Both runs calculated the residual as 200m in each window. All results are snapshot exercise evidence.
