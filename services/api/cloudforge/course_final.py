"""Private, frozen CKA final forms with two local, connected manifest checks."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import secrets
import uuid

from . import network_policy, secret_deployment
from .deployment_pair import EnvBinding, resource_pair
from .manifest import ManifestError
import yaml

BANK = Path(__file__).with_name("course_finals") / "cka-final-v1.json"
BANK_DIGEST = "e1c88acb730b74a1c8a252e48e964c896b0b2a45c9e4e4f254208326727c46c0"
SOURCE_PREFIX = "https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/"
CASES = {
    "harbor": ("ledger", "harbor-pass", "ledger-token", "LEDGER_TOKEN", "auditor", 8443),
    "summit": ("relay", "transit-key", "relay-token", "RELAY_TOKEN", "dispatcher", 9443),
}


def load_bank(pack, curriculum):
    raw = BANK.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BANK_DIGEST:
        raise ValueError("The published course final bank changed within revision 1")
    bank = json.loads(raw)
    if bank["revision"] != 1 or set(bank["forms"]) != set(CASES):
        raise ValueError("Unknown course final form or revision")
    domains = {objective["id"]: domain["id"] for domain in curriculum["domains"] for objective in domain["objectives"]}
    prompts = {item["prompt"].strip().casefold() for item in pack["questions"]}
    ids = set()
    for form, items in bank["forms"].items():
        counts = Counter()
        for item in items:
            prompt = item["prompt"].strip().casefold()
            options = item["options"]
            if (not prompt or prompt in prompts or item["id"] in ids or not item["id"].startswith(form + "-")
                    or item["revision"] != 1 or not item["explanation"].strip()
                    or len(options) != 4 or any(not option.strip() for option in options) or len(set(options)) != 4
                    or type(item["answer"]) is not int or not 0 <= item["answer"] < len(options)
                    or not item["source_url"].startswith(SOURCE_PREFIX)):
                raise ValueError("Invalid or overlapping final question")
            prompts.add(prompt)
            ids.add(item["id"])
            counts[domains[item["objective_id"]]] += 1
        if counts != {domain["id"]: 2 for domain in curriculum["domains"]}:
            raise ValueError("Each final must assess two original questions per domain")
    return bank


def assignment(bank, pack, history):
    seen = {attempt.snapshot["form_id"] for attempt in history}
    ordered = list(bank["forms"])
    form = next((key for key in ordered if key not in seen), ordered[len(history) % len(ordered)])
    questions = []
    for item in bank["forms"][form]:
        options = [{"id": str(uuid.uuid4()), "text": text} for text in item["options"]]
        correct = options[item["answer"]]["id"]
        secrets.SystemRandom().shuffle(options)
        questions.append({**{field: item[field] for field in ("prompt", "explanation", "objective_id", "source_url")},
                          "item_id": item["id"], "item_revision": item["revision"], "id": str(uuid.uuid4()),
                          "options": options, "correct_option_id": correct})
    work, secret, key, variable, source, port = CASES[form]
    tasks = [
        {"id": "deployment", "title": "Configure the application", "objective_id": "workloads-02",
         "instructions": f"In namespace study, supply an Opaque Secret named {secret} and an apps/v1 Deployment named "
                         f"{work} in two YAML documents. Use only cloudforge-demo-only as {key} because draft and "
                         f"submitted YAML are saved to your account. In the {work} container, specify an image and read "
                         f"{variable} from this Secret key. Set app={work} on the Pod template and make the Deployment "
                         "selector match the template."},
        {"id": "policy", "title": "Restrict ingress to the application", "objective_id": "networking-02",
         "instructions": f"Write a named networking.k8s.io/v1 NetworkPolicy in study for exactly the Pods labeled "
                         f"app={work}. Allow only study Pods labeled role={source} on TCP {port}. Isolate ingress "
                         "and leave egress unchanged."},
    ]
    return {"form_id": form, "form_revision": bank["revision"], "grader_revision": 1, "fresh": form not in seen,
            "course_pack_revision": pack["revision"], "curriculum_revision": pack["curriculum_revision"],
            "pass_score": 8, "tasks": tasks, "questions": questions,
            "binding": dict(workload=work, name=secret, key=key, variable=variable),
            "ingress": dict(target_key="app", target_value=work, source_key="role", source_value=source, port=port)}


def summary(attempt):
    snap = attempt.snapshot
    outcome = attempt.result or {}
    return {"id": attempt.id, "status": "submitted" if attempt.result is not None else "in_progress",
            "form_id": snap["form_id"], "form_revision": snap["form_revision"], "fresh": snap["fresh"],
            "score": outcome.get("score"), "total": len(snap["questions"]),
            "capstone_passed": outcome.get("capstone_passed"), "passed": outcome.get("passed")}


def view(attempt):
    snap = attempt.snapshot
    outcome = attempt.result or {}
    return {**summary(attempt), "revision": attempt.revision, "course_pack_revision": snap["course_pack_revision"],
            "curriculum_revision": snap["curriculum_revision"], "pass_score": snap["pass_score"],
            "questions": [{**{k: row[k] for k in ("id", "prompt", "objective_id", "options")},
                           "selected_option_id": attempt.responses.get(row["id"])} for row in snap["questions"]],
            "tasks": [{**row, "manifest": attempt.manifests.get(row["id"], "")} for row in snap["tasks"]],
            "review": outcome.get("review"), "findings": outcome.get("findings"),
            "revisit_objective_ids": outcome.get("revisit_objective_ids", [])}


def save_draft(attempt, changes):
    options = {q["id"]: {o["id"] for o in q["options"]} for q in attempt.snapshot["questions"]}
    if any(k not in options or (v is not None and v not in options[k]) for k, v in changes.responses.items()):
        raise ValueError("Select an answer belonging to this form and question.")
    if not set(changes.manifests) <= {t["id"] for t in attempt.snapshot["tasks"]}:
        raise ValueError("Choose a capstone task assigned to this attempt.")
    responses = {**attempt.responses, **changes.responses}
    manifests = {**attempt.manifests, **changes.manifests}
    if (responses, manifests) != (attempt.responses, attempt.manifests):
        attempt.responses, attempt.manifests = responses, manifests
        attempt.revision += 1


DEPLOYMENT_REQUIREMENTS = [
    {"id": identifier, "label": label} for identifier, label in zip(secret_deployment.REQUIREMENTS,
    ("Resource types and Deployment identity", "Both namespaces", "Secret identity and type", "Synthetic key value",
     "Application container and variable", "Reference to the supplied Secret"), strict=True)]
POLICY_REQUIREMENTS = [
    {"id": identifier, "label": label} for identifier, label in zip(network_policy.REQUIREMENTS,
    ("Policy identity and namespace", "Destination selection", "Ingress isolation", "Allowed source Pods",
     "Allowed protocol and port"), strict=True)]


def capstone(snap, manifests):
    if snap["grader_revision"] != 1:
        raise ValueError("Unsupported course capstone grader revision")
    binding = EnvBinding(kind="Secret", ref_field="secretKeyRef", **snap["binding"])
    target = network_policy.IngressTask(**snap["ingress"])
    workload = manifests.get("deployment", "")
    rows, diagnostic = secret_deployment.check_manifest(workload, DEPLOYMENT_REQUIREMENTS, binding=binding)
    findings = [{**row, "task_id": "deployment", "message": diagnostic or row["message"]} for row in rows]
    linked = False
    try:
        _, deployment = resource_pair(workload, "Secret")
        labels = deployment["spec"]["template"]["metadata"]["labels"]
        linked = isinstance(labels, dict) and labels.get(target.target_key) == target.target_value
    except (ManifestError, KeyError, TypeError, yaml.YAMLError, ValueError, OverflowError):
        pass
    findings.append({"task_id": "deployment", "id": "policy-target", "label": "Application Pod label",
                     "passed": linked, "message": "The Pod template has the intended destination label." if linked else
                     f"Set {target.target_key}={target.target_value} on the application Pod template."})
    rows, diagnostic = network_policy.check_manifest(manifests.get("policy", ""), POLICY_REQUIREMENTS, target)
    findings.extend({**row, "task_id": "policy", "message": diagnostic or row["message"]} for row in rows)
    return findings


def grade(attempt):
    snap = attempt.snapshot
    review = [{**{key: q[key] for key in ("id", "objective_id", "explanation", "source_url", "correct_option_id")},
               "correct": attempt.responses.get(q["id"]) == q["correct_option_id"]} for q in snap["questions"]]
    score = sum(row["correct"] for row in review)
    findings = capstone(snap, attempt.manifests)
    practical = all(row["passed"] for row in findings)
    objectives = {task["id"]: task["objective_id"] for task in snap["tasks"]}
    revisit = {q["objective_id"] for q in review if not q["correct"]}
    revisit.update(objectives[row["task_id"]] for row in findings if not row["passed"])
    attempt.result = {"score": score, "capstone_passed": practical, "passed": score >= snap["pass_score"] and practical,
                      "review": review, "findings": findings, "revisit_objective_ids": sorted(revisit)}
    attempt.revision += 1
