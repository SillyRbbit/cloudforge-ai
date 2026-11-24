"""Shared checks for a Deployment consuming a field from a second YAML resource."""

from contextlib import closing
from dataclasses import dataclass
from itertools import islice

import yaml

from .manifest import ManifestError, ManifestLoader, label_key, label_value, parse_selector, sequence


@dataclass(frozen=True)
class EnvBinding:
    kind: str
    name: str
    key: str
    variable: str
    ref_field: str
    workload: str = "api"


def object_field(parent, key, path):
    value = parent.get(key, {})
    if not isinstance(value, dict):
        raise ManifestError(f"Use a mapping for {path}.")
    return value


def named_entries(parent, field, name, path):
    entries = sequence(parent.get(field, []), path)
    if not all(isinstance(item, dict) for item in entries):
        raise ManifestError(f"Use named entries under {path}.")
    return [item for item in entries if item.get("name") == name]


def resource_pair(text, kind):
    if len(text) > 16384:
        raise ManifestError("Use a manifest of at most 16384 characters.")
    with closing(yaml.load_all(text, Loader=ManifestLoader)) as stream:
        documents = list(islice(stream, 3))
    if len(documents) != 2 or not all(isinstance(doc, dict) for doc in documents):
        raise ManifestError(f"Supply exactly two resource mappings separated by ---, one {kind} and one Deployment.")
    providers = [doc for doc in documents if doc.get("kind") == kind]
    deployments = [doc for doc in documents if doc.get("kind") == "Deployment"]
    if len(providers) != 1 or len(deployments) != 1:
        raise ManifestError(f"Supply one {kind} and one Deployment. Each kind must appear once.")
    return providers[0], deployments[0]


def selector_matches(spec, template):
    metadata = object_field(template, "metadata", "spec.template.metadata")
    labels = object_field(metadata, "labels", "spec.template.metadata.labels")
    if not all(label_key(k) and label_value(v) for k, v in labels.items()):
        raise ManifestError("Use valid string keys and values in the Pod template labels.")
    constraints = parse_selector(spec.get("selector", {}))
    return bool(constraints) and all(
        (rule.allowed is None or labels.get(key) in rule.allowed) and labels.get(key) not in rule.excluded
        for key, rule in constraints.items()
    )


def deployment_findings(provider, deployment, binding):
    provided = object_field(provider, "metadata", f"{binding.kind} metadata")
    deployed = object_field(deployment, "metadata", "Deployment metadata")
    spec = object_field(deployment, "spec", "Deployment spec")
    template = object_field(spec, "template", "Deployment spec.template")
    pod = object_field(template, "spec", "Deployment spec.template.spec")

    problems = []
    if provider.get("apiVersion") != "v1":
        problems.append(f"Use apiVersion v1 on the {binding.kind}.")
    if deployment.get("apiVersion") != "apps/v1" or deployed.get("name") != binding.workload:
        problems.append(f"Use apps/v1 and name the Deployment {binding.workload}.")
    if not selector_matches(spec, template):
        problems.append("Give the Deployment a nonempty selector that matches its Pod template labels.")
    misplaced = [kind for kind, meta in ((binding.kind, provided), ("Deployment", deployed))
                 if meta.get("namespace") != "study"]
    containers = named_entries(pod, "containers", binding.workload, "spec.template.spec.containers")
    entries = named_entries(containers[0], "env", binding.variable, f"the {binding.workload} container's env") if len(containers) == 1 else []
    entry = entries[0] if len(entries) == 1 else None
    if len(containers) != 1:
        environment = False, f"Define exactly one regular container named {binding.workload} under spec.template.spec.containers."
    elif not isinstance(containers[0].get("image"), str) or not containers[0]["image"].strip():
        environment = False, f"Specify the image for the {binding.workload} container."
    elif entry is None:
        environment = False, f"Define {binding.variable} exactly once in the {binding.workload} container's env list."
    else:
        environment = True, f"The named {binding.workload} container has an image and one {binding.variable} environment variable."
    findings = {
        "resources": (not problems, " ".join(problems) or "The resource versions, Deployment name and selector match."),
        "namespace": (not misplaced, f"Set metadata.namespace to study on: {', '.join(misplaced)}."
                      if misplaced else "Both resources explicitly use namespace study."),
        "environment": environment,
    }
    return findings, entry, provided, deployed


def reference_feedback(binding, entry, provided, deployed, has_key):
    variable, field, kind = binding.variable, binding.ref_field, binding.kind
    if entry is None:
        return False, f"Define one {variable} entry on the {binding.workload} container before checking its {kind} reference."
    source = entry.get("valueFrom")
    if "value" in entry and (entry["value"] not in (None, "") or (entry["value"] == "" and source is None)):
        return False, f"{variable} has a hard-coded value. Replace value with valueFrom.{field}."
    if kind == "Secret" and isinstance(source, dict) and source.get("configMapKeyRef") is not None:
        return False, f"Replace configMapKeyRef with secretKeyRef so {variable} reads the supplied Secret."
    if not isinstance(source, dict) or {k for k, v in source.items() if v is not None} != {field}:
        return False, f"Set {variable} with valueFrom.{field} as its only value source."
    ref = source[field]
    if not isinstance(ref, dict) or set(ref) - {"name", "key", "optional"}:
        return False, f"Use {field} with a {kind} name and a key."
    if ref.get("optional") is not None and type(ref["optional"]) is not bool:
        return False, f"The optional field on {field} must be a boolean."
    problems = []
    if ref.get("name") != binding.name or ref.get("name") != provided.get("name"):
        problems.append(f"{field}.name must be {binding.name} and match the supplied {kind} name.")
    if ref.get("key") != binding.key or not has_key:
        problems.append(f"{field}.key must be {binding.key} and that key must exist in the supplied {kind} data.")
    if provided.get("namespace") != deployed.get("namespace"):
        problems.append(f"The reference crosses namespaces. The Pod can only read a {kind} in its own namespace.")
    if problems:
        return False, " ".join(problems)
    return True, f"The {binding.workload} container reads the supplied {kind}'s {binding.key} key through {variable}."


def check_pair(manifest, requirements, kind, evaluate):
    diagnostic = None
    try:
        findings = evaluate(*resource_pair(manifest, kind))
    except ManifestError as exc:
        diagnostic = str(exc)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        diagnostic = f"YAML could not be read{location}. Supply two documents separated by ---."
    except (ValueError, OverflowError):
        diagnostic = "The YAML contains an invalid scalar value."
    feedback = []
    for requirement in requirements:
        passed, message = (False, "Fix the document diagnostic, then check this requirement again.") if diagnostic else findings[requirement["id"]]
        feedback.append({**requirement, "passed": passed, "message": message})
    return feedback, diagnostic
