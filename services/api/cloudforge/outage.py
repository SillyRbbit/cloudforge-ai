"""Versioned, local-only investigation checkpoint. No submitted document is executed."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from uuid import uuid4

import yaml
from fastapi import HTTPException
from sqlalchemy import func, select

from . import network_policy, service_case
from .manifest import ManifestError, ManifestLoader
from .models import OutageCheckedResult, OutageReview, OutageRun

CATALOG = Path(__file__).with_name("outage_cases")
RECHECK_CATALOG = Path(__file__).with_name("outage_rechecks")
# Revision-1 assignments predate per-case routing requirements. These values
# preserve the original grader for already saved assignments and submissions.
ORIGINAL_ROUTING = {
    "service_name": "gateway", "policy_name": "api-ingress", "client_name": "reporting-client",
    "service_port": 80, "worker_selector": {"app": "worker"}, "fault_endpoints": ["jobs-east"],
    "excluded_peer_value": "collector",
    "ingress_task": {"target_key": "app", "target_value": "api", "source_key": "role",
                     "source_value": "reporter", "port": 8080},
}
SERVICE_REQUIREMENTS = [{"id": key, "label": key} for key in ("service", "port", "selector")]
SNAPSHOTS = {"service": "Service", "pods": "Pods", "endpointslice": "EndpointSlice", "policy": "NetworkPolicy"}
TOTAL = 3


def routing_requirements(case):
    if case["grader_revision"] == 1:
        return ORIGINAL_ROUTING
    if case["grader_revision"] == 2 and isinstance(case.get("routing"), dict):
        return case["routing"]
    raise ValueError("Unsupported outage grader revision or missing routing requirements")


def validate_route(case):
    pods, service, endpoints = (case[key] for key in ("pods", "service", "endpointslice"))
    names = {pod["metadata"]["name"] for pod in pods}
    ips = {pod["metadata"]["name"]: pod["status"]["podIP"] for pod in pods}
    routing = routing_requirements(case)
    task = network_policy.IngressTask(**routing["ingress_task"])
    intended = service_case.selected_pods({task.target_key: task.target_value}, pods, "study")
    selected = service_case.selected_pods(service["spec"]["selector"], pods, "study")
    workers = service_case.selected_pods(routing["worker_selector"], pods, "study")
    if (len(intended) != 2 or len(workers) != 1 or len(names) != len(pods) or len(set(ips.values())) != len(pods)
            or workers & intended or routing["client_name"] in (workers | intended)
            or service_case.selected_pods({task.source_key: task.source_value}, pods, "study") != {routing["client_name"]}
            or not all(pod["kind"] == "Pod" and pod["metadata"]["namespace"] == "study" and service_case.ready(pod)
                       for pod in pods)
            or any(not any(port.get("containerPort") == task.port and port.get("protocol", "TCP") == "TCP"
                           for container in pod["spec"]["containers"] for port in container.get("ports", []))
                   for pod in pods if pod["metadata"]["name"] in intended)):
        raise ValueError("Inconsistent outage Pod snapshot")
    if (service["kind"] != "Service" or service["apiVersion"] != "v1"
            or service["metadata"] != {"name": routing["service_name"], "namespace": "study"}
            or service["spec"]["type"] != "ClusterIP"
            or service["spec"]["ports"] != [{"port": routing["service_port"], "targetPort": task.port, "protocol": "TCP"}]
            or (selected != intended and selected != set(routing["fault_endpoints"]))):
        raise ValueError("Invalid outage Service identity, selector or forwarding")
    targets = {endpoint["targetRef"]["name"] for endpoint in endpoints["endpoints"]}
    if (endpoints["kind"] != "EndpointSlice" or endpoints["apiVersion"] != "discovery.k8s.io/v1"
            or endpoints["addressType"] != "IPv4" or endpoints["metadata"]["namespace"] != "study"
            or endpoints["metadata"]["labels"]["kubernetes.io/service-name"] != service["metadata"]["name"]
            or endpoints["ports"] != [{"name": "", "protocol": "TCP", "port": task.port}]
            or targets != selected or len(endpoints["endpoints"]) != len(targets)
            or any(ep["conditions"]["ready"] is not True or ep["targetRef"]["kind"] != "Pod"
                   or ep["targetRef"]["namespace"] != "study" or ep["addresses"] != [ips[ep["targetRef"]["name"]]]
                   for ep in endpoints["endpoints"])):
        raise ValueError("Outage EndpointSlice disagrees with the selected, ready Pods")
    return selected == intended


def validate_case(case):
    """Prove the supplied snapshots agree and exactly one resource is faulty."""
    service_ok = validate_route(case)
    actual = "policy" if service_ok else "service"
    expected_answer = {"diagnosis": actual, "observation": "ingress" if service_ok else "endpoints",
                       "snapshot": "policy" if service_ok else "endpointslice"}
    if (case["review"]["status"] != "approved" or not case["review"]["reviewed_by"]
            or case["objectives"] != ["troubleshooting-05", "networking-02"]
            or case["answer"] != expected_answer or not all(case[key].strip() for key in ("title", "ticket", "instructions"))
            or actual not in {item["id"] for item in case["diagnoses"]}
            or expected_answer["observation"] not in {item["id"] for item in case["observations"]}):
        raise ValueError("Outage fixture has invalid provenance or evidence references")
    # In the policy incident only the allowed group differs; the observation names that peer.
    routing = routing_requirements(case)
    baseline = network_policy.IngressTask(**routing["ingress_task"])
    if service_ok:
        if baseline.source_value == routing["excluded_peer_value"]:
            raise ValueError("The policy incident must exclude the reporting client")
        baseline = network_policy.IngressTask(**{**routing["ingress_task"], "source_value": routing["excluded_peer_value"]})
    policy = case["policy"]
    if (policy["metadata"] != {"name": routing["policy_name"], "namespace": "study"} or policy["spec"].get("egress")
            or not all(network_policy.evaluate(policy, baseline).values())):
        raise ValueError("Outage ingress does not support the ticket's single fault")


def load_cases(directory=CATALOG):
    active = {}
    seen = set()
    for entry in json.loads((directory / "index.json").read_text())["revisions"]:
        filename = entry["file"]
        match = re.fullmatch(r"(outage-\d+)-v([1-9]\d*)\.json", filename)
        if not match or filename in seen:
            raise ValueError("Invalid or duplicate outage fixture filename")
        seen.add(filename)
        data = (directory / filename).read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError(f"Outage fixture digest mismatch for {filename}")
        c = json.loads(data)
        if (c["id"], c["revision"]) != (match[1], int(match[2])):
            raise ValueError(f"Outage fixture revision mismatch for {filename}")
        validate_case(c)
        if c["id"] not in active or active[c["id"]]["revision"] < c["revision"]:
            active[c["id"]] = c
    if len(active) != 2 or {c["answer"]["diagnosis"] for c in active.values()} != {"service", "policy"}:
        raise ValueError("Publish one active case for each outage cause")
    first, second = active.values()
    for key in ("ticket", "title", "instructions", "diagnoses", "observations"):
        if first[key] != second[key]:
            raise ValueError(f"Outage variants must share {key}")
    return active


def owned_run(db, owner, run_id):
    run = db.get(OutageRun, run_id)
    if run is None or run.owner_id != owner:
        raise HTTPException(404, "Checkpoint run not found.")
    return run


def standalone_run():
    return ~select(OutageReview.id).where(OutageReview.run_id == OutageRun.id).exists()


def history(db, owner):
    latest_result = (select(OutageCheckedResult.id).where(OutageCheckedResult.run_id == OutageRun.id)
                     .order_by(OutageCheckedResult.draft_revision.desc()).limit(1).scalar_subquery())
    rows = db.execute(select(OutageRun.id, OutageRun.case_id, OutageRun.case_revision, OutageRun.status,
                             latest_result.label("latest_result_id")).where(OutageRun.owner_id == owner, standalone_run())
                      .order_by(OutageRun.sequence.desc())).mappings()
    return {"runs": list(rows)}


def start(db, owner, cases, after_run_id):
    runs = history(db, owner)["runs"]
    if runs:
        last = runs[0]
        if after_run_id is None or after_run_id != last["id"]:
            if after_run_id and not any(r["id"] == after_run_id for r in runs):
                raise HTTPException(404, "Previous checkpoint run not found.")
            return owned_run(db, owner, last["id"])
        if last["status"] != "completed":
            raise HTTPException(409, "Finish the current checkpoint before starting the next one.")
    elif after_run_id:
        raise HTTPException(404, "Previous checkpoint run not found.")
    if not cases:
        raise HTTPException(404, "The checkpoint is unavailable in this installation.")
    exposures = Counter(r["case_id"] for r in runs)
    case_id = min(cases, key=lambda key: (exposures[key], key))
    return assign(db, owner, cases[case_id])


def assign(db, owner, c):
    # Both ordinary and delayed assignments share a single owner-locked sequence.
    sequence = db.scalar(select(func.max(OutageRun.sequence)).where(OutageRun.owner_id == owner)) or 0
    run = OutageRun(id=str(uuid4()), owner_id=owner, sequence=sequence + 1, case_id=c["id"],
                    case_revision=c["revision"], status="active", content=c, inspected=[], hints=[],
                    draft={"revision": 0, "diagnosis": None, "observation": None, "resource": None, "manifest": ""})
    db.add(run)
    db.flush()
    return run


def result_query(run):
    return select(OutageCheckedResult).where(OutageCheckedResult.run_id == run.id)


def evidence(run):
    c = run.content
    objects = {**c, "pods": {"kind": "List", "apiVersion": "v1", "items": c["pods"]}}
    return {"case_id": run.case_id, "case_revision": run.case_revision, "grader_revision": c["grader_revision"],
            "title": c["title"], "ticket": c["ticket"], "diagnoses": c["diagnoses"], "observations": c["observations"],
            "inspected": run.inspected, "hints": run.hints, "draft": run.draft,
            "snapshots": [{"id": key, "label": label + " snapshot", "content": yaml.safe_dump(objects[key], sort_keys=False)}
                          for key, label in SNAPSHOTS.items()]}


def workspace(db, run, review=None):
    record = evidence(run)
    if review:
        record["review_id"] = review.id
    scores = db.execute(select(OutageCheckedResult.id, OutageCheckedResult.score, OutageCheckedResult.outcome)
                        .where(OutageCheckedResult.run_id == run.id).order_by(OutageCheckedResult.draft_revision.desc()))
    return {**record, "id": run.id, "status": run.status, "instructions": run.content["instructions"],
            "starters": {s["id"]: s["content"] for s in record["snapshots"] if s["id"] in ("service", "policy")},
            "results": [{"id": r.id, "score": r.score, "total": TOTAL, "outcome": r.outcome} for r in scores]}


def editable(run):
    if run.status != "active":
        raise HTTPException(409, "This checkpoint is complete. Open its saved result.")


def edit(run, updates):
    run.draft = {**run.draft, **updates, "revision": run.draft["revision"] + 1}


def inspect_snapshot(run, snapshot_id):
    editable(run)
    if snapshot_id not in SNAPSHOTS:
        raise HTTPException(422, "Choose one of the supplied snapshots.")
    if snapshot_id not in run.inspected:
        run.inspected = [*run.inspected, snapshot_id]
        edit(run, {})


def save(run, payload):
    editable(run)
    if payload.revision != run.draft["revision"]:
        raise HTTPException(409, "This checkpoint draft changed. Reopen it before saving.")
    for field, options in (("diagnosis", "diagnoses"), ("observation", "observations")):
        value = getattr(payload, field)
        if value is not None and value not in {row["id"] for row in run.content[options]}:
            raise HTTPException(422, "Choose a supplied diagnosis or observation.")
    if payload.model_dump() != run.draft:
        edit(run, payload.model_dump())


def repair(case, draft):
    target = case["answer"]["diagnosis"]
    if draft["resource"] != target:
        return False, "The edited resource does not control this fault.", "Trace the failed connection and select the responsible resource."
    task = network_policy.IngressTask(**routing_requirements(case)["ingress_task"])
    if target == "service":
        intended = service_case.selected_pods({task.target_key: task.target_value}, case["pods"], "study")
        fixture = {"service": case["service"], "pods": case["pods"], "intended_pods": sorted(intended),
                   "endpoint_slice": case["endpointslice"]}
        rows, _ = service_case.check_manifest(draft["manifest"], SERVICE_REQUIREMENTS, fixture=fixture, diagnosis="selector")
        failed = next((r for r in rows if not r["passed"]), None)
        if failed:
            finding = failed["finding"]
            action = ("Replace the Service selector with labels shared by both API Pods and absent from other workloads." if finding == "unintended"
                      else service_case.REVIEW_REPAIRS[finding][1])
            return False, failed["message"], action
    else:
        try:
            doc = yaml.load(draft["manifest"], Loader=ManifestLoader)
            checks = network_policy.evaluate(doc, task)
            name = doc.get("metadata", {}).get("name")
            if name != case["policy"]["metadata"]["name"]:
                checks["resource"] = False
            # Keep the original identity and prohibit any egress modifications.
            if doc["spec"].get("egress"):
                checks["direction"] = False
            wording = network_policy.messages(task)
            failure = next((wording[key][1] for key, ok in checks.items() if not ok), None)
        except (ManifestError, yaml.YAMLError, ValueError, OverflowError, KeyError):
            failure = "Check the YAML structure and submit one valid NetworkPolicy."
        if failure:
            return False, failure, failure
    return True, "The repaired manifest meets the ticket requirements.", None


def grade(run):
    c, draft = run.content, run.draft
    answer = c["answer"]
    diagnosis = draft["diagnosis"] == answer["diagnosis"]
    choice = draft["observation"] == answer["observation"]
    inspected = answer["snapshot"] in run.inspected
    passed, message, repair_action = repair(c, draft)
    findings = [
        {"id": "diagnosis", "passed": diagnosis,
         "message": "Your diagnosis explains this incident." if diagnosis else "Your diagnosis does not explain this incident."},
        {"id": "evidence", "passed": choice and inspected,
         "message": ("The inspected evidence supports this observation." if choice and inspected else
                     "Inspect the snapshot that substantiates this observation." if choice else
                     "The selected observation does not establish the cause in this incident.")},
        {"id": "repair", "passed": passed, "message": message}]
    if not diagnosis:
        action = "Compare the ready endpoint targets with the intended API Pods before choosing a cause."
    elif not (choice and inspected):
        action = "Inspect the supporting snapshot and select an observation it demonstrates."
    elif not passed:
        action = repair_action
    else:
        action = None
    return findings, action


def check(db, run, revision, review, *, checked_at):
    replay = db.scalar(result_query(run).where(OutageCheckedResult.draft_revision == revision))
    if replay:
        return replay.snapshot, False
    editable(run)
    if revision != run.draft["revision"]:
        raise HTTPException(409, "The saved draft changed. Reopen it before checking.")
    feedback, recommendation = grade(run)
    score = sum(item["passed"] for item in feedback)
    outcome = "miss"
    if score == TOTAL:
        other_cases = select(OutageRun.id).where(OutageRun.owner_id == run.owner_id,
                                                 OutageRun.case_id == run.case_id, OutageRun.id != run.id)
        if not review:
            other_cases = other_cases.where(OutageRun.sequence < run.sequence)
        previous_case = db.scalar(other_cases.limit(1))
        prior_miss = db.scalar(result_query(run).with_only_columns(OutageCheckedResult.id).limit(1))
        if review and previous_case:
            outcome = "practice_pass"
        elif run.hints:
            outcome = "hinted_repair"
        elif prior_miss:
            outcome = "unassisted_repair"
        elif previous_case:
            outcome = "practice_pass"
        else:
            outcome = "first_unassisted"
        run.status = "completed"
    result_id = str(uuid4())
    view = {**evidence(run), "run_id": run.id, "id": result_id, "label": "manifest checked", "score": score,
            "total": TOTAL, "outcome": outcome, "feedback": feedback, "recommendation": recommendation}
    if review:
        view["review_id"] = review.id
    db.add(OutageCheckedResult(id=result_id, run_id=run.id, draft_revision=revision, score=score, outcome=outcome,
                               snapshot={**view, "checked_at": checked_at}))
    return view, True


def hint(db, run, result_id):
    editable(run)
    result = db.scalar(result_query(run).order_by(OutageCheckedResult.draft_revision.desc()).limit(1))
    if result is None or result.id != result_id or result.outcome != "miss":
        raise HTTPException(409, "Open the latest missed check to request its hint.")
    if any(h["result_id"] == result_id for h in run.hints):
        return
    missed = next(row["id"] for row in result.snapshot["feedback"] if not row["passed"])
    if missed == "diagnosis":
        text = "A ready endpoint can still target the wrong workload. Trace each targetRef to its Pod before inspecting the ingress peer."
    elif missed == "evidence":
        text = "Look for a targetRef or a peer label that demonstrates the failure you diagnosed. Select the observation that matches your snapshot."
    elif run.content["answer"]["diagnosis"] == "service":
        text = "Compare the selector labels shared by both API Pods with the labels of the worker and reporting client."
    else:
        text = "Trace the policy from its destination selector to its ingress peer, checking the namespace scope and destination port."
    run.hints = [*run.hints, {"result_id": result_id, "text": text}]
    edit(run, {})
