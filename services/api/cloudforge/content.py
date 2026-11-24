"""Original instructional content and private concept-practice definitions.

These are not official exam questions or a CKA readiness assessment.
Only the explicitly projected lesson and question fields reach the browser.
"""

import secrets
import uuid

LESSON = {
    "id": "cka-service-selectors",
    "revision": 1,
    "title": "Trace a Kubernetes Service to its Pods",
    "subtitle": "Use labels, selectors, and EndpointSlices to explain where traffic goes.",
    "minutes": 12,
    "domain": "Services & Networking",
    "sections": [
        {
            "heading": "1. Give changing Pods a stable entry point",
            "paragraphs": [
                "Pods can be replaced, and their IP addresses can change. A Service describes a stable way to reach a logical set of backends. A ClusterIP Service is intended for access within the cluster; creating one does not by itself publish your application to the internet.",
                "This lesson covers ordinary Services with selectors. Services without selectors and ExternalName Services have different behavior and are outside this exercise.",
            ],
        },
        {
            "heading": "2. Match labels, not names",
            "paragraphs": [
                "A Service selector matches labels on Pods in the Service's namespace. The controller does not infer a match from the Deployment name, container image, or Service name. Every selector key and value must match.",
                "For example, a Service selecting app: catalog reaches Pods labeled app: catalog. A Pod labeled app: catalog-api does not match that selector. Inspect actual Pod labels before changing the Service.",
            ],
            "code": "kubectl get service catalog -o yaml\nkubectl get pods --show-labels\nkubectl get pods -l app=catalog",
        },
        {
            "heading": "3. Separate the Service port from the target port",
            "paragraphs": [
                "A client connects to the Service's port. The targetPort identifies the destination port on the backend. These numbers may differ: a Service can accept TCP port 80 while forwarding to an application listening on TCP port 8080.",
                "A matching selector alone does not prove the application is reachable. Check that the process listens on the intended address and port, and then inspect readiness, EndpointSlices, and network policy.",
            ],
            "code": "apiVersion: v1\nkind: Service\nmetadata:\n  name: catalog\nspec:\n  selector:\n    app: catalog\n  ports:\n    - port: 80\n      targetPort: 8080",
        },
        {
            "heading": "4. Inspect the evidence before changing configuration",
            "paragraphs": [
                "EndpointSlices record backend addresses and conditions for a Service. Start with the Service's selector, compare it with Pod labels, then inspect the associated EndpointSlices. No selected Pods is a different problem from selected Pods that are not ready.",
                "For a normal selector-based Service using default readiness behavior, unready Pods should not receive regular Service traffic. Readiness exceptions such as publishNotReadyAddresses require separate analysis. A successful concept quiz cannot demonstrate that you can troubleshoot a live cluster.",
            ],
            "code": "kubectl get endpointslices -l kubernetes.io/service-name=catalog\nkubectl describe service catalog\nkubectl get pods -l app=catalog -o wide",
        },
    ],
    "sources": [
        {"title": "Kubernetes: Service", "url": "https://kubernetes.io/docs/concepts/services-networking/service/"},
        {"title": "Kubernetes: EndpointSlices", "url": "https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/"},
        {"title": "Kubernetes: Debug Services", "url": "https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/"},
    ],
}

_ITEMS = [
    {
        "revision": 1,
        "prompt": "A Service in namespace study selects app: catalog. Which Pod is selected?",
        "options": ["A Pod in study labeled app: catalog", "A Pod in study named catalog with no labels", "A Pod in production labeled app: catalog", "A Pod in study labeled app: catalog-api"],
        "answer": 0,
        "explanation": "For an ordinary selector-based Service, Pod labels must match the selector in the Service's namespace. Pod names and partial label matches do not establish membership.",
    },
    {
        "revision": 1,
        "prompt": "A Service exposes port 80 with targetPort 8080. On which destination port should the backend application listen for this mapping?",
        "options": ["80", "8080", "443", "The Service assigns a random application port"],
        "answer": 1,
        "explanation": "Clients use the Service's port 80. Its targetPort maps that traffic to port 8080 on the backend. The application must actually listen there.",
    },
    {
        "revision": 1,
        "prompt": "A Deployment is called catalog, but its Pods have app: catalog-api. A Service selecting app: catalog has no selected Pods. What is the most direct configuration issue?",
        "options": ["The Deployment and Service use the same name", "The Service selector does not match the Pod labels", "ClusterIP Services cannot select Deployments", "The Service needs a public IP address"],
        "answer": 1,
        "explanation": "The Service selects Pods by their labels, not by their Deployment's name. Compare the intended membership and align the selector or labels after confirming the desired design.",
    },
    {
        "revision": 1,
        "prompt": "You want to inspect backend addresses and readiness conditions for Service catalog. Which resource is the most direct evidence?",
        "options": ["The namespace's ResourceQuota", "The ServiceAccount token", "EndpointSlices labeled kubernetes.io/service-name=catalog", "The Deployment's name alone"],
        "answer": 2,
        "explanation": "Associated EndpointSlices describe the backend addresses and conditions used for Service routing. They help distinguish selection problems from readiness problems.",
    },
    {
        "revision": 1,
        "prompt": "You create an ordinary ClusterIP Service. What does that action alone provide?",
        "options": ["An internet-accessible load balancer", "A stable Service entry point inside the cluster", "A guarantee that every selected application is healthy", "An automatic public DNS record"],
        "answer": 1,
        "explanation": "ClusterIP supplies a cluster-internal Service entry point. External exposure, public DNS, and working application health require additional configuration and verification.",
    },
]


def snapshot_questions() -> list[dict]:
    """Freeze item revisions, opaque IDs, option order, and grading keys privately."""
    snapshot = []
    for definition in _ITEMS:
        options = [{"id": str(uuid.uuid4()), "text": value} for value in definition["options"]]
        correct = options[definition["answer"]]["id"]
        secrets.SystemRandom().shuffle(options)
        snapshot.append({
            "id": str(uuid.uuid4()),
            "revision": definition["revision"],
            "prompt": definition["prompt"],
            "options": options,
            "correct_option_id": correct,
            "explanation": definition["explanation"],
        })
    return snapshot
