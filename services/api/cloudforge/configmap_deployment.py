"""Check a ConfigMap and its referenced environment variable locally."""

from .deployment_pair import EnvBinding, check_pair, deployment_findings, object_field, reference_feedback
from .manifest import ManifestError


REQUIREMENTS = ("resources", "namespace", "configmap", "key", "environment", "reference")
BINDING = EnvBinding("ConfigMap", "app-settings", "LOG_LEVEL", "APP_LOG_LEVEL", "configMapKeyRef")


def evaluate(config, deployment):
    data = object_field(config, "data", "ConfigMap data")
    binary_data = object_field(config, "binaryData", "ConfigMap binaryData")
    if data.keys() & binary_data.keys():
        raise ManifestError("ConfigMap data and binaryData must not declare the same key. Keep LOG_LEVEL in data.")
    if any(not isinstance(value, str) for name, value in data.items() if name != "LOG_LEVEL"):
        raise ManifestError("Use only text values in ConfigMap data.")
    findings, entry, cm_meta, dp_meta = deployment_findings(config, deployment, BINDING)
    correct_name = cm_meta.get("name") == "app-settings"
    if "LOG_LEVEL" not in data:
        key = False, "Add the case-sensitive key LOG_LEVEL under ConfigMap data."
    elif data["LOG_LEVEL"] != "info":
        key = False, "Set data.LOG_LEVEL to the text info."
    else:
        key = True, "The supplied ConfigMap defines LOG_LEVEL with the value info."

    findings["configmap"] = correct_name, "The ConfigMap is named app-settings." if correct_name else "Set the ConfigMap metadata.name to app-settings."
    findings["key"] = key
    findings["reference"] = reference_feedback(BINDING, entry, cm_meta, dp_meta, BINDING.key in data)
    return findings


def check_manifest(manifest, requirements):
    return check_pair(manifest, requirements, BINDING.kind, evaluate)
