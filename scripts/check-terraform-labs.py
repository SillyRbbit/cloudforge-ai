"""Repository checks of fixed local fixtures, not a CloudForge learner execution verifier.

Copies reviewed built-in-only exercises into fresh task-owned directories. Never
accepts user Terraform configurations, backend settings or provider credentials.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'labs/terraform-local'


def run(binary, output):
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    config = output / 'terraform.rc'
    config.write_text('disable_checkpoint = true\nprovider_installation {\n  filesystem_mirror { path = "' + str(output / 'empty-mirror') + '" }\n}\n')
    (output / 'empty-mirror').mkdir()
    env = {key: os.environ[key] for key in ('PATH', 'TMPDIR', 'SYSTEMROOT') if key in os.environ}
    env.update(TF_CLI_CONFIG_FILE=str(config), TF_IN_AUTOMATION='1', TF_INPUT='0', CHECKPOINT_DISABLE='1')
    calls = []

    def command(directory, *args, expected=(0,)):
        result = subprocess.run([binary, *args], cwd=directory, env=env, text=True,
                                capture_output=True, timeout=90)
        record = dict(directory=str(directory), args=list(args), exit_code=result.returncode,
                      stdout=result.stdout, stderr=result.stderr)
        calls.append(record)
        (output / 'commands.json').write_text(json.dumps(calls, indent=2) + '\n')
        if result.returncode not in expected:
            raise AssertionError(f'{args[0]} returned {result.returncode}; see {output / "commands.json"}')
        return result

    version = json.loads(command(output, 'version', '-json').stdout)
    observations = []
    try:
        for name in ('lifecycle', 'modules-and-values', 'sensitive-display'):
            directory = Path(tempfile.mkdtemp(prefix=name+'-', dir=output))
            shutil.copytree(FIXTURES / name, directory, dirs_exist_ok=True)
            command(directory, 'fmt', '-check', '-recursive')
            command(directory, 'init', '-no-color')
            command(directory, 'validate', '-no-color')
            if name == 'modules-and-values':
                rejected = command(directory, 'plan', '-no-color', '-var=release={name="cedar",replicas=0}', expected=(1,))
                assert 'integer replica count from one through three' in rejected.stderr
            command(directory, 'plan', '-no-color', '-out=review.tfplan')
            planned = json.loads(command(directory, 'show', '-json', 'review.tfplan').stdout)
            changes = planned['resource_changes']
            assert len(changes) == 1 and changes[0]['change']['actions'] == ['create']
            assert changes[0]['type'] == 'terraform_data' and changes[0]['provider_name'] == 'terraform.io/builtin/terraform'
            command(directory, 'apply', '-no-color', 'review.tfplan')
            command(directory, 'plan', '-no-color', '-detailed-exitcode')  # zero means no changes
            values = json.loads(command(directory, 'output', '-json').stdout)
            address = command(directory, 'state', 'list').stdout.strip()
            command(directory, 'state', 'show', '-no-color', address)
            if name == 'lifecycle':
                assert values['label']['value'] == 'blue'
                command(directory, 'plan', '-no-color', '-var=label=green', '-out=update.tfplan')
                update = json.loads(command(directory, 'show', '-json', 'update.tfplan').stdout)
                assert update['resource_changes'][0]['change']['actions'] == ['update']
                command(directory, 'apply', '-no-color', 'update.tfplan')
                command(directory, 'plan', '-no-color', '-var=label=green', '-var=generation=2', '-out=replace.tfplan')
                replacement = json.loads(command(directory, 'show', '-json', 'replace.tfplan').stdout)
                assert replacement['resource_changes'][0]['change']['actions'] == ['delete', 'create']
                # Deliberately inspect, but do not apply, the replacement proposal.
            elif name == 'modules-and-values':
                assert values['display_name']['value'] == 'CEDAR' and values['replicas']['value'] == 2
                assert address == 'module.label.terraform_data.label'
            else:
                human = command(directory, 'output', '-no-color').stdout
                assert '<sensitive>' in human and 'demo-only-cedar' not in human
                assert values['demo_token']['value'] == 'demo-only-cedar'
                assert 'demo-only-cedar' in (directory / 'terraform.tfstate').read_text()
            command(directory, 'plan', '-destroy', '-no-color', '-out=cleanup.tfplan')
            cleanup = json.loads(command(directory, 'show', '-json', 'cleanup.tfplan').stdout)
            assert cleanup['resource_changes'][0]['change']['actions'] == ['delete']
            command(directory, 'apply', '-no-color', 'cleanup.tfplan')
            assert not command(directory, 'state', 'list').stdout.strip()
            observations.append(dict(fixture=name, result='passed', cleanup='empty local state confirmed',
                                     evidence='actual built-in local CLI operations; no external provider or cloud'))
    finally:
        # Keep isolated files/logs for review even on failure; never touch a learner workspace.
        summary = dict(terraform_version=version['terraform_version'], platform=version['platform'],
                       binary_sha256=hashlib.sha256(Path(binary).read_bytes()).hexdigest(),
                       observations=observations, scope='repository fixture verification only',
                       commands=len(calls), retained_directory=str(output))
        (output / 'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--terraform', default='terraform')
    parser.add_argument('--output', required=True, type=Path, help='New private artifact directory; must not exist.')
    args = parser.parse_args()
    binary = shutil.which(args.terraform)
    if not binary:
        parser.error('Terraform executable not found; no lab has run.')
    print(json.dumps(run(str(Path(binary).resolve()), args.output.resolve()), indent=2))
