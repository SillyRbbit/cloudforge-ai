# Can I drain this node without breaking the disruption budget?

**CKA cluster-04 · snapshot exercise · revision 1**

“The worker is cordoned for maintenance, but drain cannot evict the inventory API Pod.” This exercise extends *Plan and verify a rolling cluster upgrade*. You have a healthy target, a dated eviction refusal, and two maintenance tickets with different availability constraints. Each packet is fictional and read-only. The Python CLI reads bundled files and keeps answers only for the terminal session.

## Walkthrough

From the worktree root, run:

```sh
python3 labs/cka-local/drain-budget/exercise.py
```

1. Choose **a**, then **budget**. Inspect `status.disruptionsAllowed` first. Check the namespace and selector against the target Pod, then compare `currentHealthy` and `desiredHealthy`.
2. Open **nodes**, **replicas**, **pods**, or **eviction** in any order. The target is still Ready on the cordoned worker. Ordinary new Pods will be scheduled elsewhere. The timestamp in the eviction card belongs to the original request.
3. Choose **answer** to predict the budget decision for the displayed instant, identify the decisive evidence, and select a next action. The CLI grades all three independently. Choose **retry** to return to the same evidence or **next** after a correct decision to inspect the next observation.
4. Open **b** on a second launch. Select **scale** to inspect the authorized one-replica scale-up. Compare the Deployment target and the matching budget before and after. This preview returns you to the initial observation. Choose **next** after the initial decision to answer for the four-replica follow-up.

## Fixture review

All selected Pods belong to one inventory Deployment in the inventory namespace. Each packet has one matching PDB. The target stays healthy on worker-1 throughout, and both packets retain the original 09:00 UTC HTTP 429 eviction response. Each subsequent row is a separate observation on that same synthetic timeline.

| Packet and observation | Ready / replicas | PDB currentHealthy / desiredHealthy | disruptionsAllowed | Supported decision |
| --- | --- | --- | --- | --- |
| A · 09:00:00 | 2 / 3 | 2 / 2 | 0 | Watch the recovering replica on worker-3 and the matching budget. |
| A · 09:02:01 | 3 / 3 | 2 / 2 | 0 | The Pod has recovered. Wait for the budget controller's updated allowance. |
| A · 09:02:03 | 3 / 3 | 3 / 2 | 1 | Retry this healthy target's eviction through the Eviction API. The packet ends before the retry. |
| B · 09:00:00 | 3 / 3 | 3 / 3 | 0 | At 100% availability every desired replica must be healthy. Defer and request an approved plan. |
| B · 09:05:00 | 4 / 4 | 4 / 4 | 0 | The fourth replica is Ready on worker-2. The required healthy count also rose to four. Deferral still applies. |

The first case deliberately separates a Pod readiness update from a PDB status update. Both observations can refer to the same budget generation because readiness changed while the budget spec stayed fixed. A positive allowance supports retrying one eviction at that instant. Establishing drain completion requires a later successful drain observation. A direct Pod deletion would bypass the budget check and violate the ticket.

The fixture review used the Kubernetes website revision pinned by the course, `8817d358864b70a9710c5ad34f78df6a239be33d`. The disruption and configuration guides cover eviction, integer minima, and the effect of 100% availability. The drain and eviction guides cover cordoning, retries, and interpreting the response. [Disruptions](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/workloads/pods/disruptions.md) · [Configure a PDB](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/tasks/run-application/configure-pdb.md) · [Safely drain a node](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/tasks/administer-cluster/safely-drain-node.md) · [API-initiated eviction](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/scheduling-eviction/api-eviction.md)

## Verification

From the worktree root:

```sh
python3 -B -m unittest discover -s labs/cka-local/drain-budget -v
```

All 10 tests passed locally with Python 3.12.1. Three fixture tests checked placement, selector, target readiness, the retained refusal and both status timelines. Four grading tests checked all five decisions, early retry, the fourth-replica assumption and direct deletion. Three terminal tests exercised card navigation, failed decisions and retry, scale-up preview and return, deferral, and declining the follow-up. All verification used synthetic snapshots and disposable terminal input.
