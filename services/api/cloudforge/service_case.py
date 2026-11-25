"""Local Service troubleshooting assessment against a published incident snapshot."""
import yaml
from sqlalchemy import select

from .manifest import ManifestError, ManifestLoader, label_key, label_value
from .models import ExerciseResult, ServiceCaseProgress

ID = "cka-service-selector-repair"
FOLLOWUP_ID = "cka-service-worker-routing-followup"
REQUIREMENTS = ("diagnosis", "service", "port", "selector")
SOURCE = "https://kubernetes.io/docs/concepts/services-networking/service/"
HINTS = {
    "document": "Start with the Service snapshot and compare its single YAML document with the text in your draft.",
    "service": "Compare the resource identity, namespace and ClusterIP settings with the original Service.",
    "port": "Trace the supplied Service port to the numeric container port used by the ready API Pods.",
    "none": "Compare each equality label in spec.selector with the labels on a ready API Pod.",
    "subset": "Look for a selector label whose value differs between the two API Pods.",
    "unintended": "Compare the worker's labels with the labels shared by both API Pods.",
    "invalid": "Use a nonempty key–value mapping directly under spec.selector, with text on both sides.",
    "diagnosis": "Trace the original Service selector to the ready Pods before choosing the cause of the empty EndpointSlice.",
}


def ready(pod):
    return any(row.get("type") == "Ready" and row.get("status") == "True"
               for row in pod.get("status", {}).get("conditions", []))


def selected_pods(selector, pods, namespace):
    return {pod["metadata"]["name"] for pod in pods if pod["metadata"]["namespace"] == namespace
            and all(pod["metadata"]["labels"].get(key) == value for key, value in selector.items())}


def validate_routing(pods, intended, service, endpoint_slice, worker_routing):
    namespace = service["metadata"]["namespace"]
    selected = selected_pods(service["spec"]["selector"], pods, namespace)
    endpoints = endpoint_slice["endpoints"]
    if not worker_routing:
        return not selected and endpoints == []
    names = {pod["metadata"]["name"] for pod in pods}
    if len(intended) != 2 or len(names - intended) != 1 or selected != names:
        return False
    expected = {pod["metadata"]["name"]: pod["status"]["podIP"] for pod in pods}
    service_port, = service["spec"]["ports"]
    return (len(endpoints) == len(names) and len(set(expected.values())) == len(names)
            and endpoint_slice["addressType"] == "IPv4"
            and endpoint_slice["ports"] == [{"name": service_port.get("name", ""), "protocol": "TCP", "port": service_port["targetPort"]}]
            and service_port["protocol"] == "TCP"
            and all(any(port.get("containerPort") == service_port["targetPort"] and port.get("protocol", "TCP") == "TCP"
                        for container in pod["spec"]["containers"] for port in container.get("ports", [])) for pod in pods)
            and {endpoint["targetRef"]["name"] for endpoint in endpoints} == selected
            and all(endpoint["conditions"]["ready"] is True and endpoint["targetRef"]["kind"] == "Pod"
                    and endpoint["targetRef"]["namespace"] == namespace
                    and endpoint["addresses"] == [expected[endpoint["targetRef"]["name"]]] for endpoint in endpoints))


def validate_fixture(fixture, revision, *, worker_routing=False):
    try:
        service = fixture["service"]
        pods = fixture["pods"]
        endpoint_slice = fixture["endpoint_slice"]
        namespace = service["metadata"]["namespace"]
        names = {pod["metadata"]["name"] for pod in pods}
        intended = set(fixture["intended_pods"])
        if (fixture["revision"] != revision or not fixture["ticket"].strip()
                or service["apiVersion"] != "v1" or service["kind"] != "Service" or service["spec"]["type"] != "ClusterIP"
                or not intended < names or len(intended) < 2 or len(names) != len(pods)
                or any(pod["apiVersion"] != "v1" or pod["kind"] != "Pod" or not ready(pod)
                       or pod["metadata"]["namespace"] != namespace for pod in pods)
                or not validate_routing(pods, intended, service, endpoint_slice, worker_routing)
                or endpoint_slice["apiVersion"] != "discovery.k8s.io/v1" or endpoint_slice["kind"] != "EndpointSlice"
                or endpoint_slice["metadata"]["namespace"] != namespace
                or endpoint_slice["metadata"]["labels"]["kubernetes.io/service-name"] != service["metadata"]["name"]
                or sorted(choice["id"] for choice in fixture["diagnoses"]) != ["port", "readiness", "selector"]):
            raise ValueError("Inconsistent Service troubleshooting snapshot")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Invalid Service troubleshooting snapshot") from error


def progress(db, owner, exercise, *, create=False):
    key = (owner, exercise["id"], exercise["revision"])
    state = db.get(ServiceCaseProgress, key)
    if state is None and create:
        state = ServiceCaseProgress(owner_id=owner, exercise_id=exercise["id"], fixture_revision=exercise["revision"],
                                    inspected=[], hints=[])
        db.add(state)
    return state


def view(fixture, state):
    def evidence(identifier, title, obj):
        return {"id": identifier, "title": title, "content": yaml.safe_dump(obj, sort_keys=False)}
    service = evidence("service", "Service snapshot", fixture["service"])
    pods = evidence("pods", "Ready Pods snapshot", {"apiVersion": "v1", "kind": "List", "items": fixture["pods"]})
    endpoint_slice = evidence("endpointslice", "EndpointSlice snapshot", fixture["endpoint_slice"])
    return {"fixture_revision": fixture["revision"], "ticket": fixture["ticket"],
            "starter_manifest": service["content"], "evidence": [service, pods, endpoint_slice],
            "diagnoses": fixture["diagnoses"], "inspected": list(state.inspected) if state else [],
            "hints": list(state.hints) if state else []}


def check_manifest(manifest, requirements, *, fixture, diagnosis):
    cause = ("The original selector includes the worker among the ready endpoints." if fixture["endpoint_slice"]["endpoints"]
             else "The Service selector mismatch explains the empty endpoints.")
    findings = {"diagnosis": (diagnosis == "selector", "diagnosis",
                             cause if diagnosis == "selector" else
                             "Recheck your diagnosis against the Service, Pod readiness and endpoints in the snapshot.")}
    diagnostic = None
    expected = fixture["service"]
    try:
        doc = yaml.load(manifest, Loader=ManifestLoader)
        if not isinstance(doc, dict) or not isinstance(doc.get("spec"), dict):
            raise ManifestError("Submit one Service document with a spec mapping.")
        spec = doc["spec"]
        original = expected["spec"]
        # Only the selector is being repaired. Kubernetes defaults TCP and ClusterIP.
        identity = (set(doc) == set(expected) and doc["apiVersion"] == "v1" and doc["kind"] == "Service"
                    and doc["metadata"] == expected["metadata"] and spec.get("type", "ClusterIP") == "ClusterIP"
                    and {k: v for k, v in spec.items() if k not in ("type", "selector", "ports")} ==
                    {k: v for k, v in original.items() if k not in ("type", "selector", "ports")})
        findings["service"] = identity, "service", ("The supplied Service identity and configuration are preserved." if identity
                                                   else "Restore the original Service identity, namespace and ClusterIP configuration.")
        ports = spec.get("ports")
        port_ok = False
        if isinstance(ports, list) and len(ports) == 1 and isinstance(ports[0], dict):
            port = {"protocol": "TCP", **ports[0]}
            port_ok = (type(port.get("port")) is int and type(port.get("targetPort")) is int and port == original["ports"][0])
        findings["port"] = port_ok, "port", ("TCP forwarding is preserved." if port_ok else
                                              "Restore the original Service port, protocol and numeric targetPort.")
        selector = spec.get("selector")
        if not isinstance(selector, dict) or not selector or not all(label_key(k) and label_value(v) for k, v in selector.items()):
            findings["selector"] = False, "invalid", "Use a nonempty Service selector mapping of label keys to string values."
        else:
            metadata = doc.get("metadata")
            namespace = metadata.get("namespace") if isinstance(metadata, dict) else None
            matched = selected_pods(selector, fixture["pods"], namespace)
            intended = set(fixture["intended_pods"])
            if not matched:
                findings["selector"] = False, "none", "The selector matches no Pods in the snapshot."
            elif matched - intended:
                findings["selector"] = False, "unintended", "The selector includes an unintended workload: " + ", ".join(sorted(matched - intended)) + "."
            elif matched != intended:
                findings["selector"] = False, "subset", "The selector matches only some intended API Pods and omits " + ", ".join(sorted(intended - matched)) + "."
            else:
                findings["selector"] = True, "", "The selector matches both intended API Pods and excludes the worker."
    except (yaml.YAMLError, ManifestError, ValueError, OverflowError) as error:
        diagnostic = str(error) if isinstance(error, ManifestError) else "Use one valid YAML document for the Service."
        for key in ("service", "port", "selector"):
            findings[key] = False, "document", "The Service YAML could not be checked."
    rows = []
    for req in requirements:
        passed, finding, message = findings[req["id"]]
        rows.append({**req, "passed": passed, "message": message, "finding": finding})
    return rows, diagnostic


def failed_finding(result):
    rows = {row["id"]: row for row in result.snapshot["feedback"]}
    for key in ("service", "port", "selector", "diagnosis"):
        if not rows[key]["passed"]:
            return rows[key]["finding"]
    raise ValueError("Hints require an unmet requirement")


# The action appears with the score. Additional reasoning is shown and recorded
# only when the learner requests the hint for this result.
REVIEW_REPAIRS = {
    "document": ("Service YAML structure", "Reopen the draft and correct the YAML structure."),
    "service": ("Service identity or configuration", "Restore the supplied Service identity and ClusterIP configuration."),
    "port": ("Service TCP forwarding", "Restore the TCP forwarding in the Service draft."),
    "invalid": ("invalid Service selector", "Replace the invalid selector in the draft."),
    "none": ("selector matching no Pods", "Edit the selector to include the intended API Pods."),
    "subset": ("selector missing intended API Pods", "Edit the selector to include the missing API Pod."),
    "unintended": ("selector including the worker", "Edit the selector to exclude the worker."),
    "diagnosis": ("routing diagnosis", "Revisit your diagnosis of the misrouted requests."),
}


def targeted_hint(result):
    finding = failed_finding(result)
    if finding == "diagnosis" and result.exercise_id != ID:
        return "Trace the EndpointSlice target references to the ready Pods, then compare their labels with the original Service selector."
    return HINTS[finding]


def record_hint(db, state, exercise, result_id):
    result = db.scalar(prior_results(state.owner_id, exercise).limit(1))
    if result is None or result.id != result_id or result.score == result.total:
        raise ValueError("Reopen the latest missed check to request a hint.")
    return remember_hint(state, result.id, targeted_hint(result))


def remember_hint(state, result_id, text):
    for hint in state.hints:
        if hint["result_id"] == result_id:
            return hint["text"]
    state.hints = [*state.hints, {"result_id": result_id, "text": text}]
    return text


def prior_results(owner, exercise):
    return select(ExerciseResult).where(ExerciseResult.owner_id == owner, ExerciseResult.exercise_id == exercise["id"],
        ExerciseResult.exercise_revision == exercise["revision"]).order_by(ExerciseResult.draft_revision.desc())


def result_view(db, owner, exercise, state, passed, *, review_outcome=None):
    case = view(exercise["fixture"], state)
    previous = db.scalar(prior_results(owner, exercise).limit(1))
    if not passed:
        outcome = "miss"
    elif review_outcome:
        outcome = review_outcome
    elif previous is None:
        outcome = "first_unassisted"
    elif previous.score == previous.total:
        outcome = "practice_pass"
    else:
        last_pass_revision = db.scalar(prior_results(owner, exercise).where(ExerciseResult.score == ExerciseResult.total)
                                       .with_only_columns(ExerciseResult.draft_revision).limit(1)) or 0
        misses = db.scalars(prior_results(owner, exercise).where(ExerciseResult.draft_revision > last_pass_revision)
                            .with_only_columns(ExerciseResult.id))
        hinted_ids = {hint["result_id"] for hint in case["hints"]}
        hinted_ids.update(hint["used_during_repair"] for hint in case["hints"] if "used_during_repair" in hint)
        outcome = "hinted_repair" if any(result_id in hinted_ids for result_id in misses) else "unassisted_repair"
    return {**case, "diagnosis": state.diagnosis if state else None, "outcome": outcome}
