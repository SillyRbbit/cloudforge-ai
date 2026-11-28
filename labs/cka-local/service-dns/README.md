# Why can’t this Pod resolve the Service?

**CKA networking-06 · snapshot exercise · revision 1**

“The reporting Pod cannot resolve the inventory Service.” In about five minutes per case, trace the DNS failure from the affected Pod, cite the comparison that explains it, and choose the smallest effective client change. All inventory and lookup responses are synthetic. The exercise runs offline and keeps choices in memory.

### Walkthrough

Launch from the root of this worktree with Python 3.8 or later.

```sh
python3 labs/cka-local/service-dns/exercise.py
```

1. Choose **1. Quay**. Read the failed application lookup. For your first comparison, select **Fully qualified Service name via the Pod’s configured resolver**. Read the queried name, resolver and answer together.
2. Inspect the client, its effective `/etc/resolv.conf`, and the Service inventory in any order. You can reopen any transcript. A trailing dot marks an absolute name. A short input can produce several A queries as the client tries its search domains.
3. Choose **Make my four choices** and submit a diagnostic lookup, cause, observation and client change. Each earns one point independently. A returned ClusterIP establishes name resolution for that query. Application access would require a separate request from the reporting Pod to the Service on TCP/8080 and the expected response.
4. Relaunch and choose **2. Ridge**. Start with what name the application already uses. Compare the configured-resolver and explicit cluster-DNS transcripts from that same Pod. Enter `q` at any prompt to leave.

### Fixture review · solutions

Both v1 packets received author technical and editorial review against the course lesson **Follow a Service name through CoreDNS** and the Kubernetes guidance below. Each packet models an ordinary IPv4 ClusterIP Service, a Linux client with `hostNetwork: false`, and a cluster using the domain `cluster.local`. The resolver addresses, cluster domain, and upstream responses belong to these fixtures. [CKA lesson pack](../../../services/api/cloudforge/content_packs/cka-starter-v4.json)

| Case | Decisive comparison from reports/reporting | Smallest effective change |
| --- | --- | --- |
| Quay v1 | Using 10.96.0.10, the short input exhausts the search list with NXDOMAIN. The absolute name `inventory.stock.svc.cluster.local.` at the same resolver returns the expected ClusterIP, 10.96.42.17. | Configure the application with the qualified name. Its client already uses ClusterFirst. Explicitly addressing cluster DNS with the absolute name also earns diagnostic credit because it reaches the same resolver. |
| Ridge v1 | The application already uses the absolute name. The inherited node resolver, 192.0.2.53, returns NXDOMAIN. Explicitly asking 10.96.0.10 from the same Pod returns 10.96.42.17 for that identical name. | Set the client Pod template to ClusterFirst and roll out the client. This changes the resolver for the existing application name. Qualifying the name again repeats the failed query. |

The source review covered cross-namespace Service names, A records for ordinary ClusterIP Services, and how the Pod DNS policy determines its resolver configuration. The debugging guide describes inspecting the client’s resolver and querying from the affected namespace. [Service DNS names](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/#services) · [Pod DNS policies](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/#pod-s-dns-policy) · [Debugging DNS resolution](https://kubernetes.io/docs/tasks/administer-cluster/dns-debugging-resolution/)

### Verified locally

```sh
python3 -B -m unittest discover -s labs/cka-local/service-dns -v
```

All eight tests passed on the SSD worktree based on `e6669ee`. Fixture checks validated the two search lists, A queries, address and response codes. The grader check covered all 162 combinations of the four choices across the two cases. CLI checks ran from empty disposable directories with an empty executable search path and a Python audit hook that rejects network and process execution.

Both solution paths scored 4/4. Swapping the two repairs scored 3/4 in each case. Blaming CoreDNS despite Ridge’s successful direct query scored 3/4. Repeating Ridge’s failing query and citing only the Service inventory scored 2/4. Reopening cards, invalid input and quitting were also checked. The documented launch command was exercised separately for both successful paths.
