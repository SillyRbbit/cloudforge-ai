"""Grade the relationship between a submitted ConfigMap and a Deployment locally."""

from contextlib import closing
from itertools import islice

import yaml

from .manifest import ManifestError, ManifestLoader, label_key, label_value, parse_selector, sequence


REQUIREMENTS = ("resources", "namespace", "configmap", "key", "environment", "reference")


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


def resource_pair(text):
    if len(text) > 16384:
        raise ManifestError("Use a manifest of at most 16384 characters.")
    with closing(yaml.load_all(text, Loader=ManifestLoader)) as stream:
        documents = list(islice(stream, 3))
    if len(documents) != 2 or not all(isinstance(doc, dict) for doc in documents):
        raise ManifestError("Supply exactly two resource mappings separated by ---, one ConfigMap and one Deployment.")
    configs = [doc for doc in documents if doc.get("kind") == "ConfigMap"]
    deployments = [doc for doc in documents if doc.get("kind") == "Deployment"]
    if len(configs) != 1 or len(deployments) != 1:
        raise ManifestError("Supply one ConfigMap and one Deployment. Each kind must appear once.")
    return configs[0], deployments[0]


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


def reference_feedback(entry, config_meta, deploy_meta, data):
    if entry is None:
        return False, "Define one APP_LOG_LEVEL entry on the api container before checking its ConfigMap reference."
    source = entry.get("valueFrom")
    if "value" in entry and (entry["value"] not in (None, "") or (entry["value"] == "" and source is None)):
        return False, "APP_LOG_LEVEL has a hard-coded value. Replace value with valueFrom.configMapKeyRef."
    if not isinstance(source, dict) or {k for k, v in source.items() if v is not None} != {"configMapKeyRef"}:
        return False, "Set APP_LOG_LEVEL with valueFrom.configMapKeyRef as its only value source."
    ref = source["configMapKeyRef"]
    if not isinstance(ref, dict) or set(ref) - {"name", "key", "optional"}:
        return False, "Use configMapKeyRef with a ConfigMap name and a key."
    if ref.get("optional") is not None and type(ref["optional"]) is not bool:
        return False, "The optional field on configMapKeyRef must be a boolean."
    problems = []
    if ref.get("name") != "app-settings" or ref.get("name") != config_meta.get("name"):
        problems.append("configMapKeyRef.name must be app-settings and match the supplied ConfigMap name.")
    if ref.get("key") != "LOG_LEVEL" or "LOG_LEVEL" not in data:
        problems.append("configMapKeyRef.key must be LOG_LEVEL and that key must exist in the supplied ConfigMap data.")
    if config_meta.get("namespace") != deploy_meta.get("namespace"):
        problems.append("The reference crosses namespaces. The Pod can only read a ConfigMap in its own namespace.")
    if problems:
        return False, " ".join(problems)
    return True, "The api container reads the supplied ConfigMap's LOG_LEVEL key through APP_LOG_LEVEL."


def evaluate(config, deployment):
    cm_meta = object_field(config, "metadata", "ConfigMap metadata")
    dp_meta = object_field(deployment, "metadata", "Deployment metadata")
    data = object_field(config, "data", "ConfigMap data")
    binary_data = object_field(config, "binaryData", "ConfigMap binaryData")
    if data.keys() & binary_data.keys():
        raise ManifestError("ConfigMap data and binaryData must not declare the same key. Keep LOG_LEVEL in data.")
    if any(not isinstance(value, str) for name, value in data.items() if name != "LOG_LEVEL"):
        raise ManifestError("Use only text values in ConfigMap data.")
    spec = object_field(deployment, "spec", "Deployment spec")
    template = object_field(spec, "template", "Deployment spec.template")
    pod = object_field(template, "spec", "Deployment spec.template.spec")

    resource_problems = []
    if config.get("apiVersion") != "v1":
        resource_problems.append("Use apiVersion v1 on the ConfigMap.")
    if deployment.get("apiVersion") != "apps/v1" or dp_meta.get("name") != "api":
        resource_problems.append("Use apps/v1 and name the Deployment api.")
    if not selector_matches(spec, template):
        resource_problems.append("Give the Deployment a nonempty selector that matches its Pod template labels.")

    misplaced = [kind for kind, meta in (("ConfigMap", cm_meta), ("Deployment", dp_meta))
                 if meta.get("namespace") != "study"]
    containers = named_entries(pod, "containers", "api", "spec.template.spec.containers")
    entries = named_entries(containers[0], "env", "APP_LOG_LEVEL", "the api container's env") if len(containers) == 1 else []
    entry = entries[0] if len(entries) == 1 else None
    if len(containers) != 1:
        environment = False, "Define exactly one regular container named api under spec.template.spec.containers."
    elif not isinstance(containers[0].get("image"), str) or not containers[0]["image"].strip():
        environment = False, "Specify the image for the api container."
    elif entry is None:
        environment = False, "Define APP_LOG_LEVEL exactly once in the api container's env list."
    else:
        environment = True, "The named api container has an image and one APP_LOG_LEVEL environment variable."

    correct_name = cm_meta.get("name") == "app-settings"
    if "LOG_LEVEL" not in data:
        key = False, "Add the case-sensitive key LOG_LEVEL under ConfigMap data."
    elif data["LOG_LEVEL"] != "info":
        key = False, "Set data.LOG_LEVEL to the text info."
    else:
        key = True, "The supplied ConfigMap defines LOG_LEVEL with the value info."

    return {
        "resources": (not resource_problems, " ".join(resource_problems) or "The resource versions, Deployment name and selector match."),
        "namespace": (not misplaced, f"Set metadata.namespace to study on: {', '.join(misplaced)}."
                      if misplaced else "Both resources explicitly use namespace study."),
        "configmap": (correct_name, "The ConfigMap is named app-settings." if correct_name else "Set the ConfigMap metadata.name to app-settings."),
        "key": key,
        "environment": environment,
        "reference": reference_feedback(entry, cm_meta, dp_meta, data),
    }


def check_manifest(manifest, requirements):
    diagnostic = None
    try:
        findings = evaluate(*resource_pair(manifest))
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
