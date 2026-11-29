# Why didn’t the HorizontalPodAutoscaler add a replica?

**CKA workloads-03 · snapshot exercise · fixture revision 1**

“The inventory API is busy, but the Deployment is still at three replicas.” Use the evidence to decide whether the controller could calculate a scale target, what change the ticket authorizes, and how many Pods were actually ready. This standalone exercise extends the course lesson *Explain and check a horizontal scaling decision*.

## Walkthrough

From the worktree root, launch with Python 3. The CLI uses the standard library and reads two checked-in JSON files. All observations are synthetic. Answers last for the current terminal session.

```sh
python3 labs/cka-local/hpa-decision/exercise.py
```

1. Choose `a` or `b`. Open `status` and find the condition with `type: ScalingActive`. Read its status and reason. That tells you whether the HPA could use its single CPU metric.
2. Open evidence cards in any order. Compare the CPU metric and bounds in `spec` with the admitted requests in `pods`. Match the names to the timestamps and usage in `samples`. Check the Deployment template and its desired and ready counts in `deployment`. You can revisit any card.
3. Choose `predict`. Enter the utilization percentage, raw recommendation, and Deployment target after reconciliation. Use `?` for a quantity the evidence cannot determine. Choose an evidence statement and one authorized repair. Read the three feedback lines independently.
4. An effective repair opens a dated follow-up even if your calculation needs another look. Inspect its cards to compare the requested replicas and the observed readiness. An ineffective repair lets you revisit the initial packet. To try the other case, run the same command again.

## Fixture review and answer walkthrough

Both packets use one reconciliation with three ready, single-container API Pods, complete 30-second CPU samples and a single resource-utilization target of 50%. The Pods are past initialization. Scale-up rate, tolerance and stabilization permit a change from three to five. The status cards are excerpts. Compare them with the Deployment scale target and the sampled Pods at the indicated time. [Course-pinned Kubernetes HPA algorithm and resource-metric guidance](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale.md#algorithm-details)

| Revision 1 observation | Inventory A | Inventory B |
| --- | --- | --- |
| Fresh usage at 10:00 UTC | 200m on each of three Pods | 200m on each of three Pods |
| Admitted CPU request | 250m per container | Absent on every container |
| Utilization and raw recommendation | 80%. Three times 80/50 is 4.8, rounded up to 5. | Undefined utilization. The single metric yields no recommendation. |
| Decisive evidence | ScalingActive is True and ScalingLimited reports TooManyReplicas. Maximum is 3. | ScalingActive reports FailedGetResourceMetric. Samples exist for these exact Pods. There is no CPU request to use as the denominator. Maximum is already 6. |
| Initial desired and observed ready | 3 desired, 3 ready | Previous desired count retained at 3, 3 ready |
| Smallest effective change | Raise only the maximum to the authorized 5. | Add the approved 250m request to the API container in the Deployment template. |
| Follow-up at 10:30 UTC | Same three sampled Pods and requests. Raw 5, desired 5, observed ready 3. | Rollout complete. Three different ready Pods have 250m requests and fresh 200m samples. Raw 5, desired 5, observed ready 3. |

The follow-ups end immediately after the HPA updates the scale target. Confirming that five replicas eventually serve would require a later observation. The missing-request case retains the last desired count when the controller cannot compute any metric. Condition names and this status behavior were checked against the controller implementation. [Kubernetes HPA controller](https://github.com/kubernetes/kubernetes/blob/v1.35.0/pkg/controller/podautoscaler/horizontal.go)

## Local verification

From the worktree root:

```sh
python3 -B -m unittest discover -s labs/cka-local/hpa-decision -v
```

All 10 tests passed on Python 3.12.1. They checked both correct paths, swapped repairs, blaming the metrics service despite fresh samples, zero versus undefined utilization, rounding down, and confusing raw demand with the bounded target. Fixture checks matched Pod names to sample timestamps, compared admitted requests with the template, and verified replacement identities and status fields. CLI subprocess tests opened and revisited cards, graded the three answers independently, withheld the follow-up after an ineffective change, and reopened evidence for the replacement Pods after a successful retry. These checks used disposable terminal input and local fixture files.
