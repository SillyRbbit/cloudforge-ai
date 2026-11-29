# Why isn’t this HTTPRoute serving traffic?

**CKA networking-04 · snapshot exercise · revision 1**

“The inventory route is configured, but clients cannot reach the API.” Trace one request from listener to route to Service. Each case has one fault, six evidence cards and an archived capture. The exercise uses local JSON and keeps your choices in memory.

### Walkthrough

Launch from the root of this worktree with Python 3.

```sh
python3 labs/cka-local/httproute-status/exercise.py
```

1. Choose **Birch**, then **HTTPRoute status for the intended parent**. Start with `status.parents[].parentRef`: locate Gateway `edge/internal`, listener `web`, under the assigned controller. Compare each condition’s `observedGeneration` with the route’s current `metadata.generation` before interpreting its value and reason.
2. Inspect the listener selector and namespace labels to trace attachment. Inspect the route’s backendRef, Service port and ReferenceGrants to trace backend access. Cards can be opened in any order and revisited.
3. Submit the failed relationship, one decisive condition, and a repair. Each earns one point independently. An effective change opens a synthetic follow-up. A change that also admits an unapproved tenant loses the narrow-repair point.
4. In the follow-up, cite current `Accepted` and `ResolvedRefs` rows separately. Choose the application-level check that would establish whether the client received the inventory response. Exit with `q` or relaunch for **Cedar**.

### Fixture review · solutions

Both v1 packets received author technical and editorial review against the course lesson **Attach an HTTPRoute to the intended Gateway** and its pinned Gateway API revision. The cards are selected fields from synthetic resources. The namespace inventory lists the three tenant namespaces considered by the placement policy, and the grant inventory covers reports and warehouse. Each archived capture is a separate earlier observation. The current status contains one entry for the intended parent. [Course lesson pack](../../../services/api/cloudforge/content_packs/cka-starter-v4.json)

| Case | Decisive condition on edge/internal#web | Narrow repair |
| --- | --- | --- |
| Birch · generation 7 | `Accepted=False / NotAllowedByListeners`. The existing warehouse grant and Service port are valid. The listener selector matches ledger, while reports lacks the approved label. | Add `training.example.test/edge-access=internal` to reports. The same selector now admits ledger and reports while excluding sandbox. |
| Cedar · generation 8 | `Accepted=True` and `ResolvedRefs=False / RefNotPermitted`. The named Service and port exist. The backend namespace has no matching grant. | Create a ReferenceGrant in warehouse. Its source is group `gateway.networking.k8s.io`, kind `HTTPRoute`, namespace `reports`. Its target is core group `""`, kind `Service`, name `inventory-api`. |

The follow-up preserves the route generation because the effective edits change a Namespace, a listener, or a ReferenceGrant. Current True conditions report attachment and reference resolution. End-to-end proof would require an HTTP request through this listener with Host `inventory.example.test`, path `/inventory`, and verification of the expected API response. No HTTP transaction is included.

**Pinned official sources.** The lesson uses Gateway API revision `b11e6b5b0d6c57f9eb53caa4ff50e4b6f490fe5f`. The review checked listener attachment through parentRefs and allowedRoutes, parent-scoped conditions and their freshness, the specific false reasons, and the namespace and fields of the grant. [HTTPRoute attachment and status](https://github.com/kubernetes-sigs/gateway-api/blob/b11e6b5b0d6c57f9eb53caa4ff50e4b6f490fe5f/site/content/en/reference/api-types/httproute.md) · [Troubleshooting and observedGeneration](https://github.com/kubernetes-sigs/gateway-api/blob/b11e6b5b0d6c57f9eb53caa4ff50e4b6f490fe5f/site/content/en/docs/concepts/troubleshooting.md) · [Route condition definitions](https://github.com/kubernetes-sigs/gateway-api/blob/b11e6b5b0d6c57f9eb53caa4ff50e4b6f490fe5f/apis/v1/shared_types.go) · [Cross-namespace ReferenceGrant](https://github.com/kubernetes-sigs/gateway-api/blob/b11e6b5b0d6c57f9eb53caa4ff50e4b6f490fe5f/site/content/en/reference/api-types/referencegrant.md)

### Local verification

```sh
python3 -B -m unittest discover -s labs/cka-local/httproute-status -v
```

Nine tests passed with Python 3.12.1 on SSD base `654d7ed`. They exercised all 96 combinations of relationship, cited row and repair across the two packets. Both correct paths scored 3/3 and verified both follow-up conditions. Swapping repairs and granting in the route namespace left the fault in place. Allowing every namespace in Birch scored 2/3 and exposed sandbox in the follow-up. The same change in Cedar left backend access unresolved.

Checks rejected an archived condition, a mismatched parent, listener, controller or generation, an Unknown follow-up condition, and an unsupported claim of application success. CLI journeys exercised all six cards, repeat inspection, invalid input and quitting. They ran in disposable directories with an empty executable search path and a Python audit hook rejecting network and subprocess execution.
