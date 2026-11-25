"""Predict the effects of a reviewed, offline Kustomize overlay."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

import yaml
from sqlalchemy import select

from .models import OverlayRun, OverlayResult

FIXTURE = Path(__file__).resolve().parents[3] / "labs/cka-local"
REVISION = 1
GENERATOR = "base/kustomization.yaml"
PINS = {
    GENERATOR: "33c483f7975999409ef82621ce556416a8f624c461a9084287c5306e612c496c",
    "base/deployment.yaml": "061350262d0aeab429f9a64d0e234ee94e59d929c20be37729d4f9cc6fed90cf",
    "reporting/kustomization.yaml": "30d55656e33e089e3c5e0e766a520f61ba682413912452b865723146d388752f",
}
FIELDS = {"summary": ("replicas", "config_map", "key"), "detail": ("name_changes", "reference_changes")}


class OverlayError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, None


def fixture_error():
    return OverlayError(503, "overlay_fixture_unavailable", "The reviewed reporting fixture is unavailable. Your saved work is intact.")


def verify_inputs(inputs, revision):
    if revision != REVISION or len(inputs) != len(PINS):
        raise fixture_error()
    actual = {item["path"]: hashlib.sha256(item["content"].encode()).hexdigest() for item in inputs}
    if actual != PINS:
        raise fixture_error()


def freeze_inputs():
    try:
        inputs = [{"path": path, "content": (FIXTURE / path).read_bytes().decode()} for path in PINS]
    except (OSError, UnicodeError) as exc:
        raise fixture_error() from exc
    verify_inputs(inputs, REVISION)
    return inputs


def for_variant(inputs, variant):
    if variant == "summary":
        return inputs
    return [dict(item, content=item["content"].replace("MODE=summary", "MODE=detail"))
            if item["path"] == GENERATOR else item for item in inputs]


def tool():
    configured = os.environ.get("CLOUDFORGE_KUBECTL")
    path = (configured if configured is not None else
            shutil.which("kubectl") or "/Applications/Docker.app/Contents/Resources/bin/kubectl")
    if not os.path.isabs(path) or not os.path.isfile(path) or not os.access(path, os.X_OK):
        raise OverlayError(503, "overlay_tool_unavailable",
                           "The local kubectl client is unavailable. Your prediction is saved. Reopen it after the client is available.")
    return path


def rendered_fields(output):
    resources = {item["kind"]: item for item in yaml.safe_load_all(output)}
    deployment, config = resources["Deployment"], resources["ConfigMap"]
    container = next(c for c in deployment["spec"]["template"]["spec"]["containers"] if c["name"] == "api")
    ref = next(v for v in container["env"] if v["name"] == "REPORT_MODE")["valueFrom"]["configMapKeyRef"]
    if ref["name"] != config["metadata"]["name"] or deployment["metadata"]["namespace"] != config["metadata"]["namespace"]:
        raise ValueError("Unresolved generated ConfigMap")
    return {"namespace": config["metadata"]["namespace"], "replicas": deployment["spec"]["replicas"],
            "config_map": config["metadata"]["name"], "reference_name": ref["name"], "key": ref["key"],
            "value": config["data"][ref["key"]], "manifest_yaml": output}


def render(inputs, revision, variant):
    verify_inputs(inputs, revision)
    binary = tool()
    try:
        with tempfile.TemporaryDirectory(prefix="cloudforge-overlay-") as directory:
            home = Path(directory)
            # Neither CLI invocation needs the owner's kubeconfig, plugins, credentials, or working tree.
            env = {"HOME": directory, "KUBECONFIG": os.devnull, "PATH": os.defpath, "LC_ALL": "C"}
            def cli(*argv):
                return subprocess.run([binary, *argv], cwd=home, env=env, stdin=subprocess.DEVNULL,
                                      capture_output=True, text=True, timeout=5, check=True).stdout

            versions = json.loads(cli("version", "--client", "-o", "json"))
            evidence = {"kubectl_version": versions["clientVersion"]["gitVersion"],
                        "kustomize_version": versions["kustomizeVersion"], "detail": None}
            for mode in ("summary", "detail") if variant == "detail" else ("summary",):
                for item in for_variant(inputs, mode):
                    path = home / item["path"]
                    path.parent.mkdir(exist_ok=True)
                    path.write_text(item["content"])
                evidence[mode] = rendered_fields(cli("kustomize", "reporting"))
            return evidence
    except (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError, StopIteration, yaml.YAMLError) as exc:
        raise OverlayError(503, "overlay_render_failed",
                           "The local client could not verify this render. Your saved prediction is available to try again.") from exc


def detail_unlocked(db, owner, revision):
    return db.scalar(select(OverlayResult.id).join(OverlayRun)
                     .where(OverlayRun.owner_id == owner, OverlayRun.variant == "summary",
                            OverlayRun.fixture_revision == revision, OverlayResult.snapshot["passed"].as_boolean())
                     .limit(1)) is not None


def get_run(db, owner, run_id):
    row = db.scalar(select(OverlayRun).where(OverlayRun.owner_id == owner, OverlayRun.id == run_id))
    if row is None:
        raise OverlayError(404, "overlay_not_found", "This overlay exercise could not be found.")
    return row


def start(db, owner, variant, lessons):
    existing = db.scalar(select(OverlayRun).where(OverlayRun.owner_id == owner, OverlayRun.variant == variant,
                                                 OverlayRun.fixture_revision == REVISION))
    if existing is not None:
        return existing
    if "cluster-06" not in lessons.get("cka-package-components", {}).get("objective_ids", []):
        raise OverlayError(404, "overlay_not_available", "This exercise requires the cluster packaging lesson.")
    if variant == "detail" and not detail_unlocked(db, owner, REVISION):
        raise OverlayError(409, "overlay_followup_locked", "Complete the reporting prediction to open the fresh detail task.")
    row = OverlayRun(id=str(uuid.uuid4()), owner_id=owner, variant=variant, fixture_revision=REVISION,
                     inputs=freeze_inputs(), revision=0, prediction={})
    db.add(row)
    return row


def history(db, row):
    return list(db.scalars(select(OverlayResult).where(OverlayResult.run_id == row.id)
                           .order_by(OverlayResult.draft_revision)))


def view(db, row):
    return {"id": row.id, "variant": row.variant, "fixture_revision": row.fixture_revision,
            "revision": row.revision, "prediction": row.prediction, "inputs": for_variant(row.inputs, row.variant),
            "results": [dict(r.snapshot, id=r.id, hint=r.hint) for r in history(db, row)],
            "detail_unlocked": detail_unlocked(db, row.owner_id, row.fixture_revision)}


def assert_revision(row, revision):
    if revision != row.revision:
        raise OverlayError(409, "overlay_changed", "Your prediction changed. Reopen the saved exercise before continuing.")


def save_draft(db, row, payload):
    assert_revision(row, payload.revision)
    # The draft is a replacement, allowing the learner to clear an answer.
    prediction = payload.prediction.model_dump(exclude_none=True)
    if set(prediction) - set(FIELDS[row.variant]):
        raise OverlayError(422, "invalid_overlay_prediction", "Choose answers for the assigned task.")
    if prediction == row.prediction and not db.scalar(select(OverlayResult.id).where(
            OverlayResult.run_id == row.id, OverlayResult.draft_revision == row.revision)):
        return
    row.prediction = prediction
    row.revision += 1


def ready(row, revision):
    assert_revision(row, revision)
    if any(row.prediction.get(key) is None or row.prediction[key] == "" for key in FIELDS[row.variant]):
        raise OverlayError(422, "incomplete_overlay_prediction", "Complete each prediction before checking the local render.")


def findings(prediction, evidence):
    summary, detail = evidence["summary"], evidence["detail"]
    if detail is None:
        generated = summary["config_map"].startswith("report-settings-")
        return [
            ("replicas", prediction["replicas"] == summary["replicas"],
             f"The rendered report-api Deployment has spec.replicas = {summary['replicas']}.",
             "Compare the base Deployment with the replicas entry for report-api in reporting/kustomization.yaml."),
            ("config_map", prediction["config_map"] == ("generated" if generated else "literal"),
             f"The api container's REPORT_MODE references {summary['reference_name']}, the rendered ConfigMap name.",
             "Trace REPORT_MODE.valueFrom.configMapKeyRef.name to metadata.name on the generated ConfigMap."),
            ("key", prediction["key"] == summary["key"],
             f"REPORT_MODE selects key {summary['key']} on {summary['config_map']}.",
             "Follow REPORT_MODE.valueFrom.configMapKeyRef.key and find that exact, case-sensitive key in ConfigMap.data."),
        ]
    return [
        ("name_changes", prediction["name_changes"] == (summary["config_map"] != detail["config_map"]),
         f"The summary ConfigMap is {summary['config_map']} and the detail ConfigMap is {detail['config_map']}.",
         "Compare ConfigMap.metadata.name across the two renders after changing the generator literal."),
        ("reference_changes", prediction["reference_changes"] == (summary["reference_name"] != detail["reference_name"]),
         f"REPORT_MODE references {summary['reference_name']} for summary and {detail['reference_name']} for detail.",
         "Read configMapKeyRef.name for the api container in each Deployment and compare it with that render's ConfigMap name."),
    ]


def pass_outcome(earlier):
    if not earlier:
        return "first_unassisted"
    for previous in reversed(earlier):
        if previous.snapshot["passed"]:
            return "repeat"
        if previous.hint is not None:
            return "hinted_retry"
    return "retry"


def record(db, row, evidence, earlier):
    failed = next((finding for finding in findings(row.prediction, evidence) if not finding[1]), None)
    passed = failed is None
    if failed:
        outcome, observation = "miss", failed[2]
    else:
        outcome = pass_outcome(earlier)
        actual = evidence["summary"]
        observation = (f"The overlay renders {actual['replicas']} replicas and REPORT_MODE reads {actual['config_map']}, key {actual['key']}."
                       if row.variant == "summary" else
                       f"Both names change together: REPORT_MODE points to {evidence['detail']['config_map']} in the detail render.")
    db.add(OverlayResult(id=str(uuid.uuid4()), run_id=row.id, draft_revision=row.revision, hint=None,
                         snapshot={"draft_revision": row.revision, "fixture_revision": row.fixture_revision,
                                   "prediction": row.prediction.copy(), "passed": passed, "outcome": outcome,
                                   "label": "local render verified", "observation": observation, "evidence": evidence,
                                   "available_hint": failed[3] if failed else None}))


def give_hint(db, row, result_id):
    latest = db.scalar(select(OverlayResult).where(OverlayResult.run_id == row.id)
                       .order_by(OverlayResult.draft_revision.desc()).limit(1))
    if latest is None or latest.id != result_id or latest.snapshot["passed"]:
        raise OverlayError(409, "overlay_hint_unavailable", "Choose the latest missed check to request its hint.")
    if latest.hint is None:
        latest.hint = latest.snapshot["available_hint"]
