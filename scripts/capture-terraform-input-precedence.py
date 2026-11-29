"""Print only the teaching excerpts from four independent local Terraform plans."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
from tempfile import TemporaryDirectory

FIXTURE = Path(__file__).resolve().parents[1] / "labs/terraform-local/lifecycle/main.tf"
ADDRESS = "terraform_data.release"
COMMANDS = {
    "automatic": "terraform plan",
    "explicitFile": "terraform plan -var-file=release.tfvars",
    "valueLast": "terraform plan -var-file=release.tfvars -var='label=blue'",
    "fileLast": "terraform plan -var='label=blue' -var-file=release.tfvars",
}


def capture():
    with TemporaryDirectory(prefix="cloudforge-label-plans-") as temp:
        root = Path(temp)
        plugins = root / "empty-plugins"
        plugins.mkdir()
        config = root / "empty.tfrc"
        config.touch()
        env = {
            "PATH": os.environ["PATH"],
            "TF_CLI_CONFIG_FILE": str(config),
            "CHECKPOINT_DISABLE": "1",
            "TF_VAR_label": "blue",
        }

        def run(directory, *args):
            return subprocess.check_output(["terraform", *args], cwd=directory, env=env, text=True)

        version = json.loads(run(root, "version", "-json"))["terraform_version"]
        plans = {}
        for case, command in COMMANDS.items():
            directory = root / case
            directory.mkdir()
            shutil.copyfile(FIXTURE, directory / "main.tf")
            (directory / "terraform.tfvars").write_text('label = "green"\n')
            (directory / "release.tfvars").write_text('label = "gold"\n')
            run(directory, "init", "-input=false", "-get=false", f"-plugin-dir={plugins}")
            run(directory, *shlex.split(command)[1:], "-input=false", "-out=review.tfplan")
            plan = json.loads(run(directory, "show", "-json", "review.tfplan"))
            resource, = plan["resource_changes"]
            if resource["address"] != ADDRESS or resource["change"]["actions"] != ["create"]:
                raise ValueError(f"Unexpected resource or action in {case}")
            plans[case] = {"command": command, "input": resource["change"]["after"]["input"]}

    return {"terraformVersion": version, "address": ADDRESS, "plans": plans}


if __name__ == "__main__":
    print(json.dumps(capture(), indent=2))
