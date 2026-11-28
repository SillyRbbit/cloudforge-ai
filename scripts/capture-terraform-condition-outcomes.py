"""Print the teaching excerpts from six independent local plans."""

import json
import os
from pathlib import Path
import subprocess
import tempfile


RULE = "var.replicas >= 1 && var.replicas <= 3"
VARIABLE = 'variable "replicas" {\n  type = number\n}'
RESOURCE = 'resource "terraform_data" "release" {\n  input = var.replicas\n}'
VERSION = 'terraform {\n  required_version = ">= 1.6.0, < 1.13.0"\n}'
VALIDATION = '''variable "replicas" {
  type = number
  validation {
    condition     = RULE
    error_message = "Use one through three replicas."
  }
}'''.replace("RULE", RULE)
PRECONDITION = '''resource "terraform_data" "release" {
  input = var.replicas
  lifecycle {
    precondition {
      condition     = RULE
      error_message = "This release requires one through three replicas."
    }
  }
}'''.replace("RULE", RULE)
CHECK = '''check "replica_advice" {
  assert {
    condition     = RULE
    error_message = "Review the replica budget."
  }
}'''.replace("RULE", RULE)

CASES = {
    "validation": ([VALIDATION, RESOURCE], VALIDATION, "Error: Invalid value for variable"),
    "precondition": ([VARIABLE, PRECONDITION], PRECONDITION, "Error: Resource precondition failed"),
    "check": ([VARIABLE, RESOURCE, CHECK], CHECK, "Warning: Check block assertion failed"),
}


def capture(root):
    config = root / "terraform.rc"
    config.touch()
    plugins = root / "plugins"
    plugins.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(root), "TF_CLI_CONFIG_FILE": str(config),
           "CHECKPOINT_DISABLE": "1", "TF_IN_AUTOMATION": "1"}

    def terraform(directory, *args, expected=0):
        result = subprocess.run(["terraform", *args], cwd=directory, env=env,
                                capture_output=True, text=True)
        if result.returncode != expected:
            raise RuntimeError(f"{directory.name}: terraform {args} exited {result.returncode}"
                               f"\n{result.stdout}\n{result.stderr}")
        return result

    version = json.loads(terraform(root, "version", "-json").stdout)["terraform_version"]
    evidence = {"terraformVersion": version}
    for name, (blocks, excerpt, heading) in CASES.items():
        for replicas in (2, 4):
            directory = root / f"{name}-{replicas}"
            directory.mkdir()
            (directory / "main.tf").write_text("\n\n".join([VERSION, *blocks]) + "\n")
            terraform(directory, "init", "-input=false", "-no-color", "-get=false", f"-plugin-dir={plugins}")
            expected_exit = 1 if replicas == 4 and name in ("validation", "precondition") else 0
            plan = terraform(directory, "plan", "-input=false", "-no-color", f"-var=replicas={replicas}",
                             "-out=review.tfplan", expected=expected_exit)
            lines = [line.strip() for line in (plan.stdout + "\n" + plan.stderr).splitlines()]
            diagnostics = [line for line in lines if line.startswith(("Error:", "Warning:"))]
            if diagnostics != ([heading] if replicas == 4 else []):
                raise ValueError(f"{directory.name}: unexpected diagnostics {diagnostics}")
            if replicas == 4:
                message = next(line.split('"')[1] for line in excerpt.splitlines() if "error_message" in line)
                if message not in lines:
                    raise ValueError(f"{directory.name}: missing diagnostic message {message}")
                evidence[name] = {"hcl": excerpt, "diagnostic": diagnostics[0], "message": message,
                                  "exitStatus": plan.returncode}
            if plan.returncode == 0:
                saved = json.loads(terraform(directory, "show", "-json", "review.tfplan").stdout)
                resource, = saved["resource_changes"]
                change = resource["change"]
                projection = {"address": resource["address"], "actions": change["actions"],
                              "input": change["after"]["input"]}
                if projection != {"address": "terraform_data.release", "actions": ["create"], "input": replicas}:
                    raise ValueError(f"{directory.name}: unexpected plan {projection}")
                if replicas == 4:
                    evidence[name]["planned"] = projection
    return evidence


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="terraform-conditions-") as temporary:
        captured = capture(Path(temporary))
    print(json.dumps(captured, indent=2))
