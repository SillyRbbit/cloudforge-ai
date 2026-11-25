"""Checks shared by both bounded local lab verifiers."""
import time
from uuid import UUID


class Blocked(Exception):
    """Only the reason code is stored or printed. Subprocess output stays private."""
    def __init__(self, code, fields=None, message=None):
        self.fields = fields or {}
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}" if message else code)


def require(condition, code="observation", message=None):
    if not condition:
        raise Blocked(code, message=message)


def uid(obj):
    return str(UUID(obj["metadata"]["uid"]))


def ready(obj):
    return (not obj["metadata"].get("deletionTimestamp") and
            any(c["type"] == "Ready" and c["status"] == "True" for c in obj.get("status", {}).get("conditions", [])))


def contains(actual, desired):
    """Accept API defaults while checking every reviewed field on create/recovery."""
    if isinstance(desired, dict):
        return isinstance(actual, dict) and all(k in actual and contains(actual[k], v) for k, v in desired.items())
    if isinstance(desired, list):
        if not isinstance(actual, list):
            return False
        # Admission adds a service account projection to Pod volumes and mounts.
        # No extra containers, arguments, peers, or policy ports are interchangeable.
        normalized = [item for item in actual if not (
            isinstance(item, dict) and str(item.get("name", "")).startswith("kube-api-access-")
            and ("projected" in item or item.get("mountPath") == "/var/run/secrets/kubernetes.io/serviceaccount"))]
        return len(normalized) == len(desired) and all(contains(a, d) for a, d in zip(normalized, desired))
    return desired == actual


def observe(check, seconds=40):
    deadline = time.monotonic() + seconds
    while True:
        try:
            return check()
        except Blocked as exc:
            if exc.code != "observation" or time.monotonic() >= deadline:
                raise
            time.sleep(2)
