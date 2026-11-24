"""Grade a local Secret-to-Deployment reference using a known synthetic value."""

import base64
import binascii
from functools import partial

from .deployment_pair import EnvBinding, check_pair, deployment_findings, object_field, reference_feedback


REQUIREMENTS = ("resources", "namespace", "secret", "key", "environment", "reference")
BINDING = EnvBinding("Secret", "app-credentials", "api-token", "APP_TOKEN", "secretKeyRef")
TRANSFER_BINDING = EnvBinding("Secret", "worker-credentials", "queue-token", "QUEUE_TOKEN", "secretKeyRef", "worker")
FOLLOWUP_BINDING = EnvBinding("Secret", "report-access", "export-token", "EXPORT_TOKEN", "secretKeyRef", "reporter")
SYNTHETIC = b"cloudforge-demo-only"


def decode_data(value):
    if not isinstance(value, str):
        raise ValueError("Secret.data values must be strings")
    # Kubernetes standard base64 decoding ignores CR and LF, but not other whitespace.
    encoded = value.replace("\r", "").replace("\n", "")
    if len(encoded) % 4 or len(encoded) - len(encoded.rstrip("=")) > 2:
        raise ValueError("Invalid base64 padding")
    return base64.b64decode(encoded, validate=True)


def key_feedback(data, string_data, key_name):
    # Decode data before applying stringData, just as the API decodes the wire
    # object before converting it to its internal merged representation.
    try:
        values = {key: decode_data(value) for key, value in data.items()}
    except (ValueError, binascii.Error):
        return False, "Use valid standard base64 text for each Secret.data value. Plain text belongs in stringData."
    if not all(isinstance(value, str) for value in string_data.values()):
        return False, f"Use text values in Secret.stringData. Put the supplied synthetic text under {key_name}."
    if key_name in string_data:
        effective = string_data[key_name].encode("utf-8")
    elif key_name in values:
        effective = values[key_name]
    else:
        return False, f"Add the case-sensitive {key_name} key in Secret.stringData or Secret.data."
    if effective != SYNTHETIC:
        return False, (f"Set {key_name} to the exact supplied synthetic value. stringData takes precedence "
                       "over data for the same key. Check the decoded bytes for extra whitespace.")
    return True, f"The effective {key_name} bytes match the supplied synthetic value."


def evaluate(secret, deployment, binding):
    data = object_field(secret, "data", "Secret data")
    string_data = object_field(secret, "stringData", "Secret stringData")
    findings, entry, provided, deployed = deployment_findings(secret, deployment, binding)
    problems = []
    if provided.get("name") != binding.name:
        problems.append(f"Set the Secret metadata.name to {binding.name}.")
    if secret.get("type") not in (None, "", "Opaque"):
        problems.append("Use type Opaque or leave the type unset to use the default.")
    findings["secret"] = not problems, " ".join(problems) or f"The Opaque Secret is named {binding.name}."
    findings["key"] = key_feedback(data, string_data, binding.key)
    findings["reference"] = reference_feedback(binding, entry, provided, deployed,
                                               binding.key in data or binding.key in string_data)
    return findings


def check_manifest(manifest, requirements, *, binding=BINDING):
    return check_pair(manifest, requirements, binding.kind, partial(evaluate, binding=binding))


check_transfer = partial(check_manifest, binding=TRANSFER_BINDING)
check_followup = partial(check_manifest, binding=FOLLOWUP_BINDING)
