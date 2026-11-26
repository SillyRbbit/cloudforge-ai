"""Read a local operator's target pins when the verifier is launched from a fresh shell."""

import json
import os
from pathlib import Path
import stat


TARGET_ENV = {
    "context": "LAB_CONTEXT",
    "api_endpoint": "LAB_API_ENDPOINT",
    "cluster_uid": "LAB_CLUSTER_UID",
    "witness_namespace": "LAB_WITNESS_NAMESPACE",
    "kubeconfig": "KUBECONFIG",
    "sqlite_database": "CLOUDFORGE_DATABASE_URL",
}


STORAGE_ENV = {"storage_class": "LAB_STORAGE_CLASS", "storage_class_uid": "LAB_STORAGE_CLASS_UID"}


def read_operator_profile(root):
    path = root / ".data" / "live-lab-operator.json"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ValueError("Cannot open the private operator profile. Use a regular local file.") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("The operator profile must be a regular file owned by you with mode 0600.")
        with os.fdopen(fd, "rb", closefd=False) as profile:
            contents = profile.read(8193)
    finally:
        os.close(fd)
    if len(contents) > 8192:
        raise ValueError("The operator profile exceeds 8 KiB.")
    try:
        target = json.loads(contents)
    except (ValueError, UnicodeError):
        raise ValueError("The local operator profile must contain valid JSON.") from None
    if not isinstance(target, dict) or set(target) not in (set(TARGET_ENV), set(TARGET_ENV) | set(STORAGE_ENV)):
        raise ValueError("The operator profile must contain the six fields listed in the lab runbook and, optionally, both storage class pins.")
    if any(not isinstance(value, str) or not value or not value.isprintable() for value in target.values()):
        raise ValueError("The operator profile requires nonempty, printable string values.")
    for field in ("kubeconfig", "sqlite_database"):
        location = Path(target[field])
        if not location.is_absolute() or not location.is_file():
            raise ValueError(f"The profile field {field} must name an existing file by its absolute path.")
    if os.pathsep in target["kubeconfig"] or "?" in target["sqlite_database"]:
        raise ValueError("Specify one kubeconfig file and one SQLite filename with no query string.")
    target["sqlite_database"] = "sqlite:///" + target["sqlite_database"]
    return {setting: target[field] for field, setting in (TARGET_ENV | STORAGE_ENV).items() if field in target}


def load_operator_profile(root):
    # Explicit terminal or test settings always stand alone, even if incomplete.
    if any(key in os.environ for key in (*TARGET_ENV.values(), *STORAGE_ENV.values(), "LAB_APPROVED_RUN")):
        return
    settings = read_operator_profile(root)
    if settings:
        os.environ.update(settings)


def verify_practical_grant(root):
    """A terminal override can select a run database but cannot authorize another cluster."""
    from cka_lab_common import Blocked
    try:
        settings = read_operator_profile(root)
    except ValueError as exc:
        raise Blocked("prerequisites", message=str(exc)) from exc
    if not settings or not set(STORAGE_ENV.values()) <= settings.keys():
        raise Blocked("prerequisites", message="The timed practical needs the private operator profile with both approved StorageClass pins.")
    for field, name in (TARGET_ENV | STORAGE_ENV).items():
        if field != "sqlite_database" and os.environ.get(name) != settings[name]:
            raise Blocked("identity", message=f"The terminal {field} differs from the timed practical’s approved operator profile.")
