"""Compare a submitted inventory Service with the Pods frozen at check time."""
import yaml

from . import result_explanations
from .manifest import DNS_PART, ManifestError, ManifestLoader, label_key, label_value
from .schemas import SelectorAnswer, SelectorLabelComparison, SelectorPodComparison

# Revision 1's reviewed ticket names api-blue and api-green as the intended
# backends. Pin their roles independently of the labels being investigated.
# The saved snapshot must supply every actual Pod, namespace and label below.
INVENTORY_V1_ROLES = {"api-blue": "intended", "api-green": "intended", "worker-blue": "worker"}


def saved_document(content, problem):
    if not isinstance(content, str) or not content.strip():
        raise ManifestError(problem)
    try:
        value = yaml.load(content, Loader=ManifestLoader)
    except (yaml.YAMLError, ValueError, OverflowError):
        raise ManifestError(problem) from None
    if not isinstance(value, dict):
        raise ManifestError(problem)
    return value


def valid_namespace(value):
    return isinstance(value, str) and len(value) <= 63 and DNS_PART.fullmatch(value)


def valid_labels(value):
    return isinstance(value, dict) and all(label_key(k) and label_value(v) for k, v in value.items())


def submitted_selector(snapshot):
    doc = saved_document(snapshot.get("manifest"), "The saved submission needs one readable Service YAML document.")
    if doc.get("apiVersion") != "v1" or doc.get("kind") != "Service":
        raise ManifestError("The saved submission does not identify a v1 Service.")
    metadata = doc.get("metadata")
    if not isinstance(metadata, dict) or not valid_namespace(metadata.get("namespace")):
        raise ManifestError("The submitted Service has no valid metadata.namespace for comparing it with the saved Pods.")
    spec = doc.get("spec")
    selector = spec.get("selector") if isinstance(spec, dict) else None
    if not selector or not valid_labels(selector):
        raise ManifestError("The submitted Service needs a nonempty spec.selector mapping of label keys to text values.")
    return metadata["namespace"], selector


def compare_pods(case, namespace, selector):
    evidence = case.get("evidence")
    if not isinstance(evidence, list):
        raise ManifestError("The saved check is missing its Ready Pods snapshot.")
    sources = [row for row in evidence if isinstance(row, dict) and row.get("id") == "pods"]
    if len(sources) != 1:
        raise ManifestError("The saved check needs one Ready Pods snapshot to compare with the Service.")
    document = saved_document(sources[0].get("content"), "The saved Ready Pods snapshot is missing or unreadable.")
    items = document.get("items")
    if document.get("apiVersion") != "v1" or document.get("kind") != "List" or not isinstance(items, list):
        raise ManifestError("The saved Ready Pods snapshot needs a v1 List of Pod records.")

    rows = {}
    for pod in items:
        if not isinstance(pod, dict) or pod.get("apiVersion") != "v1" or pod.get("kind") != "Pod":
            raise ManifestError("The saved Ready Pods snapshot contains an unreadable Pod record.")
        meta = pod.get("metadata")
        name = meta.get("name") if isinstance(meta, dict) else None
        if not isinstance(name, str) or name not in INVENTORY_V1_ROLES or name in rows:
            raise ManifestError("The saved Pod names do not identify the three distinct workloads in the inventory ticket.")
        pod_namespace = meta.get("namespace")
        if not valid_namespace(pod_namespace):
            raise ManifestError(f"The saved Pod {name} is missing a valid namespace.")
        labels = meta.get("labels")
        if not valid_labels(labels):
            raise ManifestError(f"The saved Pod {name} is missing a readable label mapping.")
        comparisons = [SelectorLabelComparison(key=key, expected=expected, actual=labels.get(key),
                                              matches=labels.get(key) == expected)
                       for key, expected in sorted(selector.items())]
        in_namespace = pod_namespace == namespace
        rows[name] = SelectorPodComparison(name=name, namespace=pod_namespace, role=INVENTORY_V1_ROLES[name],
                                            namespace_matches=in_namespace, labels=comparisons,
                                            matched=in_namespace and all(label.matches for label in comparisons))
    missing = INVENTORY_V1_ROLES.keys() - rows.keys()
    if missing:
        raise ManifestError("The saved Pod snapshot is missing " + ", ".join(sorted(missing)) + ".")
    return [rows[name] for name in INVENTORY_V1_ROLES]


def why_excluded(pod, namespace):
    if not pod.namespace_matches:
        return f"{pod.name} is in namespace {pod.namespace}, while the submitted Service selects Pods in {namespace}."
    label = next(label for label in pod.labels if not label.matches)
    if label.actual is None:
        return f'{pod.name} has no {label.key} label, and the selector requires {label.key}="{label.expected}".'
    return f'{pod.name} has {label.key}="{label.actual}", while the selector requires {label.key}="{label.expected}".'


def answer(result, failed, question):
    identity = {"result_id": result.id, "question": question}
    case = result.snapshot.get("case")
    try:
        if (result.exercise_revision != 1 or result.grader_revision != 1
                or not isinstance(case, dict) or case.get("fixture_revision") != 1):
            raise ManifestError("This question needs the original inventory Service exercise, grader and Pod snapshot at revision 1.")
        namespace, selector = submitted_selector(result.snapshot)
        rows = compare_pods(case, namespace, selector)
        matches = [pod for pod in rows if pod.matched]
        missed = [pod for pod in rows if pod.role == "intended" and not pod.matched]
        worker = next(pod for pod in rows if pod.role == "worker")
        # The comparison explains a saved finding; contradictory evidence must
        # never replace its original grade, even when a new answer seems plausible.
        if not matches:
            finding = "none"
        elif worker.matched:
            finding = "unintended"
        elif missed:
            finding = "subset"
        else:
            finding = ""
        if not finding or finding != failed.get("finding") or result.snapshot.get("diagnostic"):
            raise ManifestError("The saved selector finding and Pod comparison disagree. The evidence cannot explain this check.")
        try:
            citation = result_explanations.load_passages()["selector"]
        except (OSError, ValueError):
            raise ManifestError("The pinned Kubernetes label-selector passage is unavailable for this check.") from None
    except ManifestError as error:
        return SelectorAnswer(**identity, status="insufficient_evidence", explanation=str(error),
                              service_namespace=None, pods=[], citation=None, suggested_takeaway=None)

    if question == "matched":
        summary = (f"The submitted Service matched {len(matches)} of {len(rows)} Pods in the saved snapshot. "
                   "A Pod must share the Service namespace and satisfy every selector label.")
        relevant = rows
    elif question == "missed":
        if len(missed) == 1:
            summary = why_excluded(missed[0], namespace)
        elif missed:
            names = ", ".join(pod.name for pod in missed)
            summary = f"The submitted Service missed {names}. Compare the namespace and selector labels for each Pod."
        else:
            summary = "Both intended API Pods matched the submitted selector in the Service namespace."
        relevant = missed or [pod for pod in rows if pod.role == "intended"]
    else:
        if not worker.matched:
            summary = why_excluded(worker, namespace)
        elif len(worker.labels) == 1:
            label = worker.labels[0]
            summary = f'In namespace {namespace}, {worker.name} matched the submitted selector {label.key}="{label.expected}".'
        else:
            summary = f"The worker {worker.name} was included because its namespace and every selector label matched."
        relevant = [worker]
    # A takeaway includes an observation from the frozen sheet even when the
    # question's summary only describes the overall count.
    witness = worker if worker.matched else missed[0]
    if question == "worker":
        witness = worker
    elif question == "missed":
        witness = missed[0] if missed else relevant[0]
    if witness.matched:
        label = witness.labels[0]
        qualifier = " and all other selector labels" if len(witness.labels) > 1 else ""
        takeaway = f'In {namespace}, {witness.name} matched {label.key}="{label.expected}"{qualifier}.'
    elif witness.namespace_matches:
        label = next(label for label in witness.labels if not label.matches)
        observed = f'the value "{label.actual}"' if label.actual is not None else "no such label"
        takeaway = f'My selector required {label.key}="{label.expected}", but {witness.name} in {namespace} had {observed}.'
    else:
        takeaway = why_excluded(witness, namespace)
    return SelectorAnswer(**identity, status="explained", explanation=summary, service_namespace=namespace,
                          pods=relevant, citation=citation, suggested_takeaway=takeaway)
