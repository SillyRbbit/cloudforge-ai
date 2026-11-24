"""Grade a local Secret-to-Deployment reference using a known synthetic value."""

import base64
import binascii

from .deployment_pair import EnvBinding, check_pair, deployment_findings, object_field, reference_feedback


REQUIREMENTS = ("resources", "namespace", "secret", "key", "environment", "reference")
BINDING = EnvBinding("Secret", "app-credentials", "api-token", "APP_TOKEN", "secretKeyRef")
SYNTHETIC = b"cloudforge-demo-only"


def decode_data(value):
    if not isinstance(value, str):
        raise ValueError("Secret.data values must be strings")
    # Kubernetes standard base64 decoding ignores CR and LF, but not other whitespace.
    encoded = value.replace("\r", "").replace("\n", "")
    if len(encoded) % 4 or len(encoded) - len(encoded.rstrip("=")) > 2:
        raise ValueError("Invalid base64 padding")
    return base64.b64decode(encoded, validate=True)


def key_feedback(data, string_data):
    # Decode data before applying stringData, just as the API decodes the wire
    # object before converting it to its internal merged representation.
    try:
        values = {key: decode_data(value) for key, value in data.items()}
    except (ValueError, binascii.Error):
        return False, "Use valid standard base64 text for each Secret.data value. Plain text belongs in stringData."
    if not all(isinstance(value, str) for value in string_data.values()):
        return False, "Use text values in Secret.stringData. Put the supplied synthetic text under api-token."
    if BINDING.key in string_data:
        effective = string_data[BINDING.key].encode("utf-8")
    elif BINDING.key in values:
        effective = values[BINDING.key]
    else:
        return False, "Add the case-sensitive api-token key in Secret.stringData or Secret.data."
    if effective != SYNTHETIC:
        return False, ("Set api-token to the exact supplied synthetic value. stringData takes precedence "
                       "over data for the same key. Check the decoded bytes for extra whitespace.")
    return True, "The effective api-token bytes match the supplied synthetic value."


def evaluate(secret, deployment):
    data = object_field(secret, "data", "Secret data")
    string_data = object_field(secret, "stringData", "Secret stringData")
    findings, entry, provided, deployed = deployment_findings(secret, deployment, BINDING)
    problems = []
    if provided.get("name") != BINDING.name:
        problems.append("Set the Secret metadata.name to app-credentials.")
    if secret.get("type") not in (None, "", "Opaque"):
        problems.append("Use type Opaque or leave the type unset to use the default.")
    findings["secret"] = not problems, " ".join(problems) or "The Opaque Secret is named app-credentials."
    findings["key"] = key_feedback(data, string_data)
    findings["reference"] = reference_feedback(BINDING, entry, provided, deployed,
                                               BINDING.key in data or BINDING.key in string_data)
    return findings


def check_manifest(manifest, requirements):
    return check_pair(manifest, requirements, BINDING.kind, evaluate)
