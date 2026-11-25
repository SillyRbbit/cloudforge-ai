"""Verify both client-only exercises, including the learner's temporary change."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml


def run(*args):
    return subprocess.check_output([kubectl, *args], text=True)


def render(folder, replicas, mode):
    objects = {doc["kind"]: doc for doc in yaml.safe_load_all(run("kustomize", str(folder)))}
    config, deployment = objects["ConfigMap"], objects["Deployment"]
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["name"] == "api" and container["env"][0]["name"] == "REPORT_MODE"
    ref = container["env"][0]["valueFrom"]["configMapKeyRef"]
    assert ref["name"] == config["metadata"]["name"] and config["data"][ref["key"]] == mode
    assert config["metadata"]["name"].startswith("report-settings-")
    assert deployment["spec"]["replicas"] == replicas
    assert deployment["spec"]["selector"]["matchLabels"] == deployment["spec"]["template"]["metadata"]["labels"]
    if folder.name == "reporting":
        assert all(o["metadata"]["namespace"] == "reporting" for o in objects.values())
    return ref["name"]


if __name__ == "__main__":
    kubectl = sys.argv[1] if len(sys.argv) == 2 else "kubectl"
    root = Path(__file__).resolve().parent
    kubeconfig = "--kubeconfig=" + str(root / "training.kubeconfig")
    assert run(kubeconfig, "config", "current-context").strip() == "reporting-practice"
    for name, args in [("reporting", []), ("inventory", ["--context=inventory-practice"])]:
        context = json.loads(run(kubeconfig, *args, "config", "view", "--minify", "-o", "json"))
        assert context["contexts"][0]["context"]["namespace"] == name
    render(root / "base", 1, "summary")
    original = render(root / "reporting", 2, "summary")
    with tempfile.TemporaryDirectory() as directory:
        copy = Path(directory) / "exercise"
        shutil.copytree(root, copy)
        config = copy / "base" / "kustomization.yaml"
        config.write_text(config.read_text().replace("MODE=summary", "MODE=detail"))
        assert render(copy / "reporting", 2, "detail") != original
    print("Verified local kubeconfig selection, base and overlay replicas, and both generated ConfigMap references.")
