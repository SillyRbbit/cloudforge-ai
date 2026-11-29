# Which component returned this 404?

**CKA networking-05 · snapshot exercise · fixture revision 1**

“GET /api/items on inventory.example.test returns 404, but the inventory Pods are Ready.” This exercise extends *Trace host and path through an Ingress controller*. Identify who actually served the response, then repair the route while keeping other hosts and paths on the configured default backend. Each packet is an independent incident. All records are synthetic.

## Play

From the worktree root, launch with Python 3:

```sh
python3 labs/cka-local/ingress-404/exercise.py
```

1. Choose **a** or **b**. Open **http**, then **controller**. Match the HTTP exchange’s request ID to the controller access-log row. Read the matched rule, upstream address, and upstream status.
2. Open **backend**. Find the same ID and compare the backend’s local address and response status with the controller row. Both packets contain another request that also got a 404.
3. Inspect **ingress**, **service**, and **slice** in any order. Trace the Host and path through the selected rule, the named Service port, and its ready endpoint port. Readiness alone cannot tell you which listener handled this request.
4. Choose **answer**. Identify the responder, cite one controller row and one backend row, and select a repair. Predict all four destinations for the change you actually picked. The exercise grades each decision before offering a retry or showing the repaired request and application response. Enter **q** to leave at any choice.

## Fixture review

The internal IngressClass identifies the running fictional controller. The packet contains one rule and a configured default backend for unmatched traffic. The inventory Service exposes TCP api port 80 → targetPort 8080 and diagnostics port 81 → targetPort 9090. Both ready inventory Pod addresses expose those endpoint ports. The controller and listener logs use illustrative fields.

| Incident | Decisive records | Smallest repair |
| --- | --- | --- |
| A | For req-274 the controller records no matched rule and upstream 192.0.2.90:8000. The default backend logs the same request and 404 on that address. Exact /api did not match the child path. | Set pathType to Prefix on the existing host and /api path. |
| B | For req-619 the controller records the inventory rule and upstream 192.0.2.11:9090. The diagnostics listener logs the same request and 404. | Point the backend at the Service port named api. Keep the existing Prefix rule. |

After either narrow repair, /api and /api/items on inventory.example.test reach the API. On that host /apiv2 goes to the default backend because api and apiv2 are different path elements. A different Host also goes to the default backend. A hostless Prefix / rule pointed at the API sends **all four** probes there. Choosing 8080 as an Ingress backend port leaves matched requests with an unresolved Service port in this model. The fixture assigns no HTTP status to that hypothetical configuration.

The dated synthetic follow-up contains a fresh request ID, a controller upstream on port 8080, the corresponding API listener record, and an HTTP 200 inventory response containing notebook and pencil. These records describe the supplied repair only.

The review used the course’s Kubernetes website revision `8817d358864b70a9710c5ad34f78df6a239be33d` for host and path matching, Service backend references, and the role of the controller. The response bodies and default-backend behavior belong to this fixture. [Ingress rules](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/services-networking/ingress.md#ingress-rules) · [Ingress path types](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/services-networking/ingress.md#path-types) · [Ingress controllers](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/services-networking/ingress-controllers.md)

## Local verification

```sh
python3 -B -m unittest discover -s labs/cka-local/ingress-404 -v
```

Nine tests passed on Python 3.12.1. Three fixture checks reviewed the client evidence, class, Service-to-EndpointSlice mapping, and correlated initial and follow-up logs. Three routing and grading tests checked all four changes against both packets, including swapped repairs, port-number confusion, a catch-all, element boundaries, and a citation from the wrong request. Three CLI tests covered card navigation, predicting the selected change, retry and follow-up gating. Both cases also passed separate smoke runs with the documented launch command, seven correct decisions, and the synthetic API response. Verification used local files and disposable terminal input.
