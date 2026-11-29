# Did the API accept my change, and did the operator act on it?

**CKA cluster-08 · snapshot exercise · revision 1**

“I changed the inventory Report from summary to detail, but the detail Job never appeared.” This exercise extends *Separate a custom API from its controller*. Both fictional timelines begin at 09:00 UTC with a reconciled summary Report and its owned Job in the warehouse namespace. The CLI uses only bundled JSON excerpts and holds answers in memory.

## Walkthrough

From the worktree root, run:

```sh
python3 labs/cka-local/operator-reconcile/exercise.py
```

1. Choose **a** or **b**. Compare **update** with **report**. Read the submitted spelling and response, then check the stored mode and generation against the baseline.
2. Open **crd**, **controller**, and **jobs** in any order. Discovery establishes that the Report API is served. The controller card shows the approved count, desired replicas, and available replicas.
3. Choose **answer**. Decide separately whether the submitted change was stored and whether the requested detail work was reconciled. Select the decisive fields and a repair.
4. Predict the Ready condition and the Job that would prove recovery. Review each grade. A miss lets you inspect the original incident again. Six correct decisions open the dated follow-up. Find the matching Job in the complete namespace list.

## The Report operator’s contract

In this fictional API, reconciliation requires a stored Report in the requested mode, a Ready condition with status True and observedGeneration equal to metadata.generation, and a same-namespace Job with matching generation and mode annotations and an owner reference to that Report UID. This convention is part of the supplied operator. It establishes creation of the managed Job; execution of the Job would need further observations.

| Evidence | Inventory A | Inventory B |
| --- | --- | --- |
| API request and response | PATCH submits `details`. HTTP 422 identifies `spec.mode` and its allowed values. | PATCH submits `detail`. HTTP 200 returns generation 2. |
| Stored Report | Summary, generation 1. Ready=True still describes the successful summary work. | Detail, generation 2. Ready=True still describes generation 1. |
| Controller Deployment | One desired and available, as approved. | Zero desired and available. One replica is approved. |
| Smallest effective action | Submit the corrected value. | Restore one controller replica and use the already-saved Report. |
| Follow-up proof | The corrected spec is generation 2. | The saved spec stays at generation 2. |

At 09:15 UTC in both packets, Ready=True refers to generation 2. Job `report-run-m43` has generation 2, detail mode, and an owner reference with the inventory Report UID ending in `0001`. Job `report-run-b16` has the same generation and mode, but its owner UID ends in `0002` and belongs to dispatch. The old summary Job remains visible.

The source review used the course’s Kubernetes website revision `8817d358864b70a9710c5ad34f78df6a239be33d`. The guides cover CRD schema validation, separate spec and status updates, and how a controller acts on stored desired state. [Custom resources and controllers](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/extend-kubernetes/api-extension/custom-resources.md#custom-controllers) · [Operator pattern](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/extend-kubernetes/operator.md) · [CustomResourceDefinition validation and status](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/tasks/extend-kubernetes/custom-resources/custom-resource-definitions.md)

## Local verification

```sh
python3 -B -m unittest discover -s labs/cka-local/operator-reconcile -v
```

All nine tests passed on Python 3.12.1. Four fixture and contract tests checked the old summary, rejected patch, accepted spec, controller recovery, Ready generation, and Job identity. Two grading tests checked independent decisions, swapped repairs, and claims based only on discovery or HTTP success. Three subprocess tests exercised navigation, an incorrect prediction followed by retry, and withholding the follow-up until the learner predicts sufficient evidence. Both cases also passed separate smoke runs through the documented launch command. Each returned six correct decisions and identified exactly one matching Job.
