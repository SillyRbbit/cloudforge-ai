"""Post-check teaching from a frozen grader finding and a pinned local source."""
import hashlib
import json
import re
from pathlib import Path

from . import service_case
from .schemas import SourcePassage

SOURCE_FILE = Path(__file__).with_name("sources") / "service-explanations-v1.json"
SOURCE_SHA256 = "13c9c91c15de9b83b166717ca540874ed45bfb3b84c871e82423aecc5325ec2e"
CONNECTION_SOURCE_FILE = SOURCE_FILE.with_name("network-policy-ingress-v1.json")
CONNECTION_SOURCE_SHA256 = "ad5728c415ee14f324d2140fd5e3cdea3711be57145ca1091a6225f8d83c6436"
SOURCE_URL = re.compile(r"https://github\.com/kubernetes/website/blob/[0-9a-f]{40}/content/en/docs/(?:[\w-]+/)*[\w-]+\.md#L[1-9]\d*(?:-L[1-9]\d*)?")
# Only grader-owned finding codes select prose. YAML, snapshot text and feedback
# messages can contain learner input and must never become instructions.
REASONS = {
    ("selector", "none"): "The local check found zero matching Pods in the submitted Service’s namespace. A Service with a selector can route to a Pod only when the Pod satisfies every label in that selector.",
    ("selector", "subset"): "The local check found a match for only part of the intended API workload. Each Pod must satisfy every label in the selector, so one extra label can exclude a ready API Pod.",
    ("selector", "unintended"): "The local check found the worker among the selected Pods. A label shared by an API Pod and a worker can match both, even when only the API should receive traffic.",
    ("selector", "invalid"): "The checker could not compare the submitted selector with the Pods because it was invalid or empty. A Pod must satisfy all the requirements of a valid selector to match.",
    ("diagnosis", "diagnosis"): "The saved diagnosis did not account for the empty EndpointSlice alongside ready API Pods. Service endpoint membership depends on which Pod labels satisfy the Service selector.",
    ("service", "service"): "The local check found a difference in the Service identity or configuration outside the requested selector repair. The ticket requires the original Service and its ClusterIP settings to be preserved.",
    ("port", "port"): "The local check found that the submitted forwarding configuration differs from the ticket. The Service port receives traffic and the target port identifies where the Service sends it on a selected Pod.",
}


def load_passages():
    raw = json.loads(SOURCE_FILE.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.keys() != set(service_case.REQUIREMENTS):
        raise ValueError("Every reviewed Service requirement must have a source passage")
    passages = {key: SourcePassage.model_validate(value) for key, value in raw.items()}
    if len({item.id for item in passages.values()}) != len(passages):
        raise ValueError("Each reviewed passage must have a unique ID")
    for passage in passages.values():
        if (passage.revision != 1 or not SOURCE_URL.fullmatch(passage.url)
                or not all(value.strip() for value in (passage.id, passage.title, passage.passage))):
            raise ValueError("Expected a labeled v1 passage with pinned Kubernetes source lines")
    canonical = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(canonical).hexdigest() != SOURCE_SHA256:
        raise ValueError("The reviewed Service explanation sources changed within revision 1")
    return passages


def load_connection_passage():
    raw = CONNECTION_SOURCE_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CONNECTION_SOURCE_SHA256:
        raise ValueError("The reviewed ingress passage changed within revision 1")
    return SourcePassage.model_validate_json(raw)


def explain(result, failed):
    requirement_id = failed["id"]
    identity = {"result_id": result.id, "exercise_id": result.exercise_id,
                "draft_revision": result.draft_revision, "requirement_id": requirement_id}
    finding = failed.get("finding")
    reason = REASONS.get((requirement_id, finding))
    case = result.snapshot.get("case") or {}
    supported = (result.exercise_id == service_case.ID and result.exercise_revision == result.grader_revision == 1
                 and case.get("fixture_revision") == 1 and result.snapshot.get("diagnostic") is None)
    citation = None
    if supported and reason:
        try:
            citation = load_passages()[requirement_id]
        except (OSError, ValueError):
            # The core check remains usable when the offline source library is unavailable.
            pass
    if citation is None:
        return {**identity, "status": "insufficient_evidence", "citation": None,
                "explanation": "This saved finding and the available approved passages do not support a source-backed explanation.",
                "action": "Reopen the submitted draft and compare it with the saved feedback."}
    return {**identity, "status": "explained", "citation": citation,
            "explanation": reason, "action": service_case.HINTS[finding]}


def record_assistance(db, result, action):
    task = {"id": result.exercise_id, "revision": result.exercise_revision}
    progress = service_case.progress(db, result.owner_id, task, create=True)
    service_case.remember_hint(progress, result.id, action)
    # Keep the cited miss as the source even if the learner consults its
    # explanation during a later repair cycle of the same exercise revision.
    latest = db.scalar(service_case.prior_results(result.owner_id, task).limit(1))
    if latest.id != result.id and latest.score < latest.total:
        progress.hints = [
            {**hint, "used_during_repair": latest.id} if hint["result_id"] == result.id else hint
            for hint in progress.hints
        ]
