"""Original partial CKA starter curriculum; server-only concept question banks."""

import secrets
import uuid

from .content import LESSON as SERVICE_LESSON, _ITEMS as SERVICE_ITEMS

DEFAULT_LESSON_ID = "cka-service-selectors"
DOMAIN_TITLES = {
    "cluster": "Cluster Architecture, Installation & Configuration",
    "workloads": "Workloads & Scheduling",
    "networking": "Services & Networking",
    "storage": "Storage",
    "troubleshooting": "Troubleshooting",
}


def lesson(id, title, subtitle, minutes, domain_id, objective_ids, prerequisite_ids, sections, sources):
    return {"id": id, "revision": 1, "title": title, "subtitle": subtitle, "minutes": minutes,
            "domain": DOMAIN_TITLES[domain_id], "domain_id": domain_id, "objective_ids": objective_ids,
            "prerequisite_ids": prerequisite_ids, "sections": sections, "sources": sources}


LESSONS = [
    lesson("cka-contexts", "Choose the right cluster and namespace", "Check the destination before running a Kubernetes command.", 10,
           "cluster", ["cluster-context"], [], [
        {"heading": "1. Inspect the current context", "paragraphs": [
            "A kubeconfig context links a cluster, a user identity, and a namespace. Its name is a convenient label, not proof of which cluster is behind it. Inspect the selected context before making changes.",
            "These examples use a practice environment. CloudForge displays commands for study and does not execute them. Never paste production credentials into lesson notes."],
         "code": "kubectl config current-context\nkubectl config get-contexts\nkubectl config view --minify"},
        {"heading": "2. Be explicit about the destination", "paragraphs": [
            "Use --context to select a context for one command and -n to select a namespace. A namespace flag applies to namespaced resources; it does not turn cluster-scoped resources into namespaced ones.",
            "Choosing a different namespace does not grant access. Authentication identifies the caller; authorization determines what that caller may do."],
         "code": "kubectl --context=study -n practice get pods"},
        {"heading": "3. Treat access files as sensitive input", "paragraphs": [
            "A kubeconfig can include credentials and executable authentication configuration. Inspect unfamiliar files before using them; a file received from someone else is not automatically safe.",
            "Checkpoint: identify the cluster, identity, and namespace that a command will use. Reading this lesson is a self-report, not evidence of safe cluster administration."]},
    ], [{"title": "Kubernetes: Organizing cluster access", "url": "https://kubernetes.io/docs/concepts/configuration/organize-cluster-access-kubeconfig/"},
        {"title": "Kubernetes: Namespaces", "url": "https://kubernetes.io/docs/concepts/overview/working-with-objects/namespaces/"}]),
    lesson("cka-rbac", "Reason about access with Roles and bindings", "Separate permissions, subjects, and namespace scope.", 15,
           "cluster", ["cluster-rbac"], ["cka-contexts"], [
        {"heading": "1. Describe the permission", "paragraphs": [
            "A Role describes allowed actions on resources in a namespace. For a read-only Pod inspection task, think in terms of verbs such as get and list on pods. The Role alone does not assign those permissions to a person or ServiceAccount.",
            "A ClusterRole can describe reusable permissions or access to cluster-scoped resources. Avoid using cluster-admin to solve an ordinary namespace task."]},
        {"heading": "2. Bind the intended subject", "paragraphs": [
            "A RoleBinding connects subjects to a Role in the same namespace or to a ClusterRole. When a RoleBinding references a ClusterRole, the binding still grants namespaced access only within its own namespace.",
            "A ClusterRoleBinding grants its referenced ClusterRole at cluster scope. Names and scope must match the intended access boundary; similarly named identities are not interchangeable."]},
        {"heading": "3. Check the exact operation", "paragraphs": [
            "Use an authorization query to check a specific operation as the current identity. A positive result for listing Pods does not prove permission to read Secrets or create Deployments.",
            "Checkpoint: explain which subject, resource, verb, and namespace a proposed binding affects before applying it."],
         "code": "kubectl auth can-i list pods -n practice\nkubectl auth can-i create deployments -n practice"},
    ], [{"title": "Kubernetes: RBAC authorization", "url": "https://kubernetes.io/docs/reference/access-authn-authz/rbac/"},
        {"title": "Kubernetes: Authorization overview", "url": "https://kubernetes.io/docs/reference/access-authn-authz/authorization/"}]),
    lesson("cka-deployments", "Read desired state and follow a rollout", "Connect a Deployment's template, replicas, and observed status.", 15,
           "workloads", ["workloads-replicas", "workloads-rollout"], ["cka-rbac"], [
        {"heading": "1. Describe the desired workload", "paragraphs": [
            "A Deployment manages ReplicaSets, which maintain the desired number of Pods. The replica count is a request for desired state, not a promise that all Pods are currently healthy.",
            "The Deployment selector must match labels on its Pod template. Read the template to identify the container image and configuration that replacement Pods will use."]},
        {"heading": "2. Distinguish scaling from replacing Pods", "paragraphs": [
            "Changing the Pod template, such as a container image, triggers a rollout. Changing only the replica count changes scale; it does not by itself create a new template revision.",
            "Manually deleting a controller-managed Pod generally causes its controller to create a replacement. Fix the desired configuration instead of treating Pod deletion as a durable configuration change."]},
        {"heading": "3. Observe before declaring success", "paragraphs": [
            "Inspect rollout status, replicas, and Pod events. An accepted API update does not guarantee a successful rollout; a bad image or a readiness failure may prevent healthy replacement Pods.",
            "Checkpoint: compare desired and available replicas, then explain what evidence is still missing."],
         "code": "kubectl -n practice get deployment catalog\nkubectl -n practice rollout status deployment/catalog --timeout=60s\nkubectl -n practice describe deployment catalog"},
    ], [{"title": "Kubernetes: Deployments", "url": "https://kubernetes.io/docs/concepts/workloads/controllers/deployment/"},
        {"title": "Kubernetes: ReplicaSet", "url": "https://kubernetes.io/docs/concepts/workloads/controllers/replicaset/"}]),
    {**SERVICE_LESSON, "domain_id": "networking", "objective_ids": ["networking-services"], "prerequisite_ids": ["cka-deployments"]},
    lesson("cka-storage", "Trace a storage claim to its volume", "Distinguish requests, backing storage, and provisioning.", 15,
           "storage", ["storage-claims", "storage-classes"], ["cka-service-selectors"], [
        {"heading": "1. Separate the request from the resource", "paragraphs": [
            "A PersistentVolume is a cluster-scoped storage resource. A PersistentVolumeClaim is a namespaced request for storage. A Pod references a claim in its namespace; the claim binds to suitable backing storage.",
            "Inspect requested capacity, access modes, and storage class when a claim remains Pending. The status alone does not identify a single root cause."]},
        {"heading": "2. Understand provisioning and access modes", "paragraphs": [
            "A StorageClass describes a provisioning policy and its provisioner. Dynamic provisioning depends on a working provisioner and compatible configuration; merely creating a claim does not guarantee that a volume can be created.",
            "ReadWriteOnce means read-write mounting by a single node. It does not mean exactly one Pod: multiple Pods on that node may share access where the storage supports it."]},
        {"heading": "3. Check lifecycle implications", "paragraphs": [
            "Before deleting a claim, examine the volume's reclaim policy and the storage provider's behavior. A successful practice score cannot establish that your real data is backed up or recoverable.",
            "Checkpoint: identify the claim, bound volume, and storage class, and explain which part is still pending."],
         "code": "kubectl -n practice get pvc\nkubectl -n practice describe pvc catalog-data\nkubectl get pv\nkubectl get storageclass"},
    ], [{"title": "Kubernetes: Persistent volumes", "url": "https://kubernetes.io/docs/concepts/storage/persistent-volumes/"},
        {"title": "Kubernetes: Storage classes", "url": "https://kubernetes.io/docs/concepts/storage/storage-classes/"}]),
    lesson("cka-troubleshooting", "Collect evidence for a failing Pod", "Use status, events, and the right container logs to narrow a failure.", 20,
           "troubleshooting", ["troubleshooting-state", "troubleshooting-logs"], ["cka-storage"], [
        {"heading": "1. Start with what the system reports", "paragraphs": [
            "Check the namespace, Pod status, and events before editing manifests. A Pending Pod may be waiting for scheduling or resources; describe output helps locate the reason.",
            "ImagePullBackOff directs attention to image retrieval, such as the image reference, registry access, or credentials. It is not proof that application code started and crashed."],
         "code": "kubectl -n practice get pods -o wide\nkubectl -n practice describe pod catalog-example"},
        {"heading": "2. Choose the right logs", "paragraphs": [
            "For a restarting container, inspect current logs and, when available, logs from its previous terminated instance. With multiple containers, name the container explicitly so you inspect the intended process.",
            "CrashLoopBackOff describes repeated restarts with backoff. Logs, exit state, and events help investigate the cause; the label itself is not a diagnosis."],
         "code": "kubectl -n practice logs catalog-example -c app\nkubectl -n practice logs catalog-example -c app --previous"},
        {"heading": "3. Make one evidence-backed change", "paragraphs": [
            "State a hypothesis, identify the observation that supports it, and make a limited change in a practice environment. Recheck the original failure after the change rather than assuming success from a command exit code.",
            "Checkpoint: record the symptom, relevant evidence, proposed cause, and next check. This starter lesson does not cover full node or control-plane recovery."]},
    ], [{"title": "Kubernetes: Debug Pods", "url": "https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/"},
        {"title": "Kubernetes: Debug running Pods", "url": "https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/"}]),
]
LESSON_BY_ID = {item["id"]: item for item in LESSONS}


def item(prompt, options, answer, explanation):
    return {"revision": 1, "prompt": prompt, "options": options, "answer": answer, "explanation": explanation}


QUESTION_BANKS = {
    "cka-service-selectors": SERVICE_ITEMS,
    "cka-contexts": [
        item("Which combination is grouped by a kubeconfig context?", ["Cluster, user identity, and namespace", "Deployment, Service, and image", "Node CPU, memory, and disk", "Role, ClusterRole, and password"], 0, "A context groups access settings for a cluster, identity, and namespace. Its label alone does not verify those settings."),
        item("Before changing a workload, which command directly reports the currently selected context?", ["kubectl get pods", "kubectl config current-context", "kubectl delete context", "kubectl get nodes --all-namespaces"], 1, "current-context reports the selected kubeconfig context. Inspect its associated configuration before making changes."),
        item("You want one Pod-list request to use namespace practice. Which flag selects it?", ["--image=practice", "--replicas=practice", "-n practice", "--container=practice"], 2, "The namespace flag selects the namespace for namespaced resources in that request."),
        item("A colleague sends an unfamiliar kubeconfig. What should happen before using it?", ["Publish it in your study notes", "Assume it contains only harmless names", "Run it against production to validate it", "Inspect its source and configuration, including credential execution settings"], 3, "Kubeconfig may contain secrets and executable authentication configuration. Treat it as sensitive, trusted-source input."),
        item("Does selecting a namespace grant permission to create Pods there?", ["Yes, selection grants administrator access", "No, authorization still checks the caller's permissions", "Yes, but only for ten minutes", "Only if the namespace name matches the context"], 1, "Destination selection and authorization are separate. Choosing a namespace does not change the identity's permissions."),
    ],
    "cka-rbac": [
        item("A Role lists get and list on pods in practice. What else grants those permissions to a ServiceAccount?", ["A matching Pod image", "A Service selector", "A RoleBinding to the intended subject", "Renaming the namespace"], 2, "A Role defines permissions; a binding assigns the referenced permissions to specified subjects."),
        item("A RoleBinding in practice references a ClusterRole permitting Pod reads. Where does this binding grant that namespaced access?", ["In every namespace", "Only on the control-plane node", "Only for external clients", "In practice"], 3, "Referencing a ClusterRole from a RoleBinding does not turn the binding into a cluster-wide grant."),
        item("Which binding grants a referenced ClusterRole at cluster scope?", ["ClusterRoleBinding", "RoleBinding", "EndpointSlice", "PersistentVolumeClaim"], 0, "ClusterRoleBinding is the cluster-scoped binding type. Use it only when the required access calls for that scope."),
        item("Which command checks whether your current identity can list Pods in practice?", ["kubectl get roles --all-namespaces", "kubectl auth can-i list pods -n practice", "kubectl config rename-context practice", "kubectl explain pod --recursive"], 1, "The authorization query checks the requested action and namespace for the current identity."),
        item("A user can list Pods. What can you conclude about reading Secrets?", ["All read actions are permitted", "The user must be cluster-admin", "Nothing without checking that separate resource permission", "Secrets inherit the Pod name's permissions"], 2, "Authorization is evaluated for the operation and resource. Pod-list permission does not imply Secret-read permission."),
    ],
    "cka-deployments": [
        item("A Deployment specifies three replicas but only two are available. What does replicas: 3 represent?", ["A guarantee that three applications are healthy", "Desired replica count", "A maximum of three namespaces", "Three completed rollouts"], 1, "The replica field describes desired state. Observed availability must be checked separately."),
        item("Which change directly triggers a new Deployment rollout?", ["Changing a local context name", "Listing its Pods", "Changing only the replica count", "Changing a container image in its Pod template"], 3, "A Pod-template change triggers a Deployment rollout; scaling alone does not change the template revision."),
        item("What should a Deployment selector match?", ["Labels on its Pod template", "The user's email address", "The storage provisioner's name", "Every Pod in every namespace"], 0, "The selector identifies the managed workload through template labels. It must match the Pod template."),
        item("Which observation most directly follows a Deployment rollout's progress?", ["The local shell prompt", "The image tag text alone", "kubectl rollout status deployment/catalog", "The number of kubeconfig files"], 2, "Rollout status reports progress, while Pod events and readiness provide detail when a rollout stalls."),
        item("You delete a Pod managed by a healthy ReplicaSet whose desired count is unchanged. What normally follows?", ["The Deployment permanently loses one desired replica", "The controller creates a replacement Pod", "The Service becomes a public load balancer", "All rollout history is deleted"], 1, "Controllers reconcile desired state. Deleting one managed Pod does not change the desired replica count."),
    ],
    "cka-storage": [
        item("Which object is a namespaced request for persistent storage?", ["PersistentVolumeClaim", "Node", "PersistentVolume", "ClusterRole"], 0, "A PVC is a namespaced storage request. A PV represents cluster-scoped backing storage."),
        item("A Pod in practice references claim catalog-data. Where must that claim exist?", ["Only in kube-system", "In practice", "In any namespace with that name", "In the cluster-wide namespace"], 1, "A Pod's PVC reference uses a claim in the Pod's own namespace."),
        item("What does a StorageClass describe?", ["A Pod's replica count", "A user's authorization role", "A storage provisioning policy and provisioner", "A Service's public address"], 2, "StorageClass configuration guides dynamic storage provisioning; the provisioner must also work."),
        item("What does ReadWriteOnce mean for a volume access mode?", ["Exactly one Pod may ever read it", "Every node may write simultaneously", "The data is automatically backed up once", "Read-write mounting by a single node"], 3, "ReadWriteOnce refers to a single node, not necessarily a single Pod on that node."),
        item("A PVC remains Pending. Which next step gathers relevant evidence?", ["Assume data has been deleted", "Inspect the claim's events, requested class, capacity, and access modes", "Grant cluster-admin to every application", "Change the Service port"], 1, "Pending is a status, not a complete diagnosis. Check binding/provisioning requirements and events before changing configuration."),
    ],
    "cka-troubleshooting": [
        item("A Pod is Pending and has not been assigned a node. Which evidence is useful first?", ["The Service's public DNS name", "The previous exam score", "The Pod's scheduling events and resource constraints", "A random image update"], 2, "Scheduling events help explain why a Pod has not been placed, such as unmet resources or constraints."),
        item("ImagePullBackOff most directly points to which stage?", ["Retrieving the container image", "Scoring a practice exam", "Binding a Role to a user", "Completing an application request"], 0, "Investigate the image reference, registry access, and credentials rather than assuming the application ran."),
        item("A container restarted. Which logs option can retrieve its previous terminated instance's output when available?", ["--all-namespaces", "--previous", "--replicas", "--selector-only"], 1, "kubectl logs --previous can retrieve output from the previous terminated container instance when it is available."),
        item("A Pod has app and sidecar containers. How can you explicitly request app's logs?", ["Set the Service targetPort", "Rename the Deployment", "Change the namespace's labels", "Pass -c app to kubectl logs"], 3, "The container flag chooses the intended container so the collected evidence matches the process under investigation."),
        item("What does CrashLoopBackOff prove by itself?", ["The registry password is wrong", "The storage class is missing", "The container is repeatedly restarting with backoff; the cause still needs investigation", "The cluster must be rebuilt"], 2, "Repeated restart state does not identify the underlying cause. Combine logs, exit state, events, and configuration."),
    ],
}


def snapshot_questions(lesson_id=DEFAULT_LESSON_ID):
    snapshot = []
    for definition in QUESTION_BANKS[lesson_id]:
        options = [{"id": str(uuid.uuid4()), "text": value} for value in definition["options"]]
        correct = options[definition["answer"]]["id"]
        secrets.SystemRandom().shuffle(options)
        snapshot.append({"id": str(uuid.uuid4()), "revision": definition["revision"],
                         "prompt": definition["prompt"], "options": options,
                         "correct_option_id": correct, "explanation": definition["explanation"]})
    return snapshot


OBJECTIVE_DOMAINS = [
    {"id": "cluster", "title": DOMAIN_TITLES["cluster"], "weight_percent": 25, "objectives": [
        {"id": "cluster-context", "title": "Identify the cluster, identity, and namespace before a command", "lesson_ids": ["cka-contexts"]},
        {"id": "cluster-rbac", "title": "Explain a Role and binding's access scope", "lesson_ids": ["cka-rbac"]},
        {"id": "cluster-upgrades", "title": "Plan and verify a control-plane upgrade", "lesson_ids": []},
    ]},
    {"id": "workloads", "title": DOMAIN_TITLES["workloads"], "weight_percent": 15, "objectives": [
        {"id": "workloads-replicas", "title": "Distinguish desired replicas from observed availability", "lesson_ids": ["cka-deployments"]},
        {"id": "workloads-rollout", "title": "Choose evidence to investigate a Deployment rollout", "lesson_ids": ["cka-deployments"]},
        {"id": "workloads-scheduling", "title": "Design placement with affinity and tolerations", "lesson_ids": []},
    ]},
    {"id": "networking", "title": DOMAIN_TITLES["networking"], "weight_percent": 20, "objectives": [
        {"id": "networking-services", "title": "Trace Service selection, ports, and endpoints", "lesson_ids": ["cka-service-selectors"]},
        {"id": "networking-policy", "title": "Validate allowed and denied traffic with NetworkPolicy", "lesson_ids": []},
        {"id": "networking-dns", "title": "Diagnose cluster DNS resolution", "lesson_ids": []},
    ]},
    {"id": "storage", "title": DOMAIN_TITLES["storage"], "weight_percent": 10, "objectives": [
        {"id": "storage-claims", "title": "Distinguish a storage claim from its backing volume", "lesson_ids": ["cka-storage"]},
        {"id": "storage-classes", "title": "Explain provisioning and access-mode constraints", "lesson_ids": ["cka-storage"]},
        {"id": "storage-recovery", "title": "Validate a persistent-data recovery procedure", "lesson_ids": []},
    ]},
    {"id": "troubleshooting", "title": DOMAIN_TITLES["troubleshooting"], "weight_percent": 30, "objectives": [
        {"id": "troubleshooting-state", "title": "Use status and events to narrow a Pod failure", "lesson_ids": ["cka-troubleshooting"]},
        {"id": "troubleshooting-logs", "title": "Select logs for the intended container instance", "lesson_ids": ["cka-troubleshooting"]},
        {"id": "troubleshooting-node", "title": "Investigate node and control-plane component failures", "lesson_ids": []},
    ]},
]
