"""Read-only directory disposition on the approved disposable k3d node."""

import json
import os
from pathlib import Path
import re
import subprocess
from uuid import UUID


ROOT = "/var/lib/rancher/k3s/storage"
NODE = "k3d-cloudforge-cka-server-0"
PROBE = '''
set -eu
root=$1
entry=$2
[ "$(readlink -f "$root")" = "$root" ] && [ -d "$root" ] && [ -x "$root" ] || exit 2
found=$(find "$root" -mindepth 1 -maxdepth 1 -name "$entry" -print) || exit 2
if [ -z "$found" ]; then
  printf 'absent\n'
elif [ "$found" = "$root/$entry" ] && [ ! -L "$found" ] && [ -d "$found" ]; then
  printf 'present\n'
else
  exit 2
fi
'''


class BackingUnavailable(ValueError):
    """An independent directory observation could not be established."""


def _uuid(value):
    try:
        return str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def _docker(*args):
    env = {k: v for k, v in os.environ.items() if k not in {
        "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"
    }}
    try:
        return subprocess.run(["docker", *args], env=env, text=True, capture_output=True,
                              timeout=12, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise BackingUnavailable("Could not read the approved Docker node. Check the local Docker socket and retry.") from exc


def _local_endpoint():
    endpoint = os.environ.get("DOCKER_HOST")
    if not endpoint:
        context = os.environ.get("DOCKER_CONTEXT") or _docker("context", "show")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", context):
            raise BackingUnavailable("Cannot identify the local Docker context.")
        endpoint = _docker("context", "inspect", context, "--format", '{{(index .Endpoints "docker").Host}}')
    if not endpoint.startswith("unix:///") or not Path(endpoint[7:]).is_socket():
        raise BackingUnavailable("The backing check requires a Docker socket on this Mac.")
    return endpoint


def observe_backing(node, cluster_uid, pv_path, *, run_namespace, claim_name, pv_name):
    """Report existence only. The verifier supplies the already-bound claim and PV."""
    if (node != NODE or not _uuid(cluster_uid) or claim_name != "marker-claim"
            or not isinstance(run_namespace, str) or not run_namespace.startswith("cloudforge-cka-")
            or not _uuid(run_namespace.removeprefix("cloudforge-cka-"))
            or not isinstance(pv_name, str) or not pv_name.startswith("pvc-")
            or not _uuid(pv_name.removeprefix("pvc-"))):
        raise BackingUnavailable("The node, claim, or volume identity is outside this storage lab.")
    entry = f"{pv_name}_{run_namespace}_{claim_name}"
    if pv_path != f"{ROOT}/{entry}":
        raise BackingUnavailable("The volume path differs from the reviewed run-specific local backing path.")
    host = _local_endpoint()
    # Extract only the required fields. Never read container environment variables.
    template = '{{json .Id}} {{json .Name}} {{json .State.Running}} {{json (index .Config.Labels "k3d.cluster")}} {{json (index .Config.Labels "k3d.role")}}'
    facts = _docker("--host", host, "inspect", "--type", "container", "--format", template, node)
    try:
        identity, name, running, cluster, role = (json.loads(value) for value in facts.split())
    except (ValueError, TypeError) as exc:
        raise BackingUnavailable("Could not verify the disposable node identity.") from exc
    if (not isinstance(identity, str) or not re.fullmatch("[0-9a-f]{64}", identity)
            or (name, running, cluster, role) != ("/" + NODE, True, "cloudforge-cka", "server")):
        raise BackingUnavailable("The Docker node does not match the approved running k3d server.")
    command = ("--host", host, "exec", identity)
    observed_uid = _docker(*command, "kubectl", "--kubeconfig=/etc/rancher/k3s/k3s.yaml",
                           "get", "namespace", "kube-system", "-o", "jsonpath={.metadata.uid}")
    if observed_uid != cluster_uid:
        raise BackingUnavailable("The backing node belongs to a different cluster identity.")
    status = _docker(*command, "sh", "-c", PROBE, "observe-backing", ROOT, entry)
    if status not in {"present", "absent"}:
        raise BackingUnavailable("Cannot establish whether the run's backing directory exists.")
    return status
