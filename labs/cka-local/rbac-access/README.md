# Why can’t this ServiceAccount list Pods?

**CKA cluster-01 · snapshot exercise · fixture revision 1**

“The reporting job receives 403 Forbidden when it lists Pods in inventory.” The approved grant is Pod get and list in inventory for reporting/reader. This terminal exercise extends *Reason about access with Roles and bindings*. Each fictional packet supplies the authenticated identity, two request transcripts, both ServiceAccounts, and every Role and binding relevant to the probes. No credentials or cluster connection are needed.

## Play

From the worktree root:

```sh
python3 labs/cka-local/rbac-access/exercise.py
```

1. Choose **a** or **b**. Open **identity** and **bindings** first. Compare the namespace and account name in the authenticated username with `subjects[0].namespace` and `subjects[0].name`. Then check the binding’s own namespace to see where its permissions apply.
2. Open the other cards in any order. In **requests**, compare the paths of the two GET requests. Follow the binding’s `roleRef` to the Role and check its core API group, resource, and verbs.
3. Choose **answer**, identify the failed check, cite the fields, and select a proposed repair. Before the follow-up appears, enter the probe numbers you think that specific repair would authorize. You can enter `none`.
4. Read the three independent grades and compare your predictions with the six before-and-after decisions. **Retry** returns to the original packet. You can try a broader proposal and see exactly which boundary it crosses. Closing the CLI discards the answers.

## Fixture review and expected outcomes

Revision 1 uses exact ServiceAccount subjects and literal namespaced core Pod rules. Its local evaluator covers the two packets and four offered changes. It resolves the referenced Role or ClusterRole, matches the subject namespace and name, applies the binding scope, and checks the verb. No other authorizer or grant affects these six requests.

| Probe | A initially | B initially | Either narrow repair |
| --- | --- | --- | --- |
| reporting/reader lists inventory Pods | Deny | Deny | Allow |
| reporting/reader gets inventory-api-0 in inventory | Deny | Allow | Allow |
| inventory/reader lists inventory Pods | Allow | Deny | Deny |
| inventory/reader gets inventory-api-0 in inventory | Allow | Deny | Deny |
| reporting/reader deletes inventory-api-0 | Deny | Deny | Deny |
| reporting/reader lists reporting Pods | Deny | Deny | Deny |

**A.** The binding names inventory/reader. Changing just its subject namespace transfers the existing grant to reporting/reader and removes the unintended grant. Appending the intended account leaves the old account authorized.

**B.** The binding already selects reporting/reader. HTTP GET on the named Pod succeeded, while GET on the collection returned 403. Add list to the dedicated Role’s verbs and retain get. In either packet a new cluster-wide Pod read grant makes the ticket request succeed but also permits listing Pods in reporting.

The review used Kubernetes documentation pinned by the course at `8817d358864b70a9710c5ad34f78df6a239be33d`. RBAC grants accumulate, and a RoleBinding grants access within its own namespace. The ServiceAccount username encodes the caller’s home namespace and name. Request path and method together determine the Kubernetes verb. [RBAC roles and bindings](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/reference/access-authn-authz/rbac.md#rolebinding-and-clusterrolebinding) · [ServiceAccount identity](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/reference/access-authn-authz/authentication.md#service-account-tokens) · [Request verbs](https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/reference/access-authn-authz/authorization.md#determine-the-request-verb)

## Local verification

```sh
python3 -B -m unittest discover -s labs/cka-local/rbac-access -v
```

All nine tests passed on Python 3.12.1. The checks covered the recorded GET responses, role references and namespace scope, all four proposals in both packets against all six probes, independent grading, and the exact edits to each corrected grant. Three CLI tests covered arbitrary card order, retry after an overbroad proposal, and withholding feedback until a valid prediction. All inputs and follow-ups were synthetic.
