#!/bin/bash
set -euo pipefail

# The Mac runner does not depend on the developer account's Docker or kubeconfig.
[[ $(uname -sm) == 'Darwin arm64' ]] || { echo 'Expected an Apple Silicon macOS runner.' >&2; exit 1; }
python_dir=/Library/Frameworks/Python.framework/Versions/3.12/bin
"$python_dir/python3" -I -c 'import platform, sys; sys.exit(0 if sys.version_info[:2] == (3, 12) and platform.machine() == "arm64" else "Expected native Python 3.12")'
"$python_dir/python3" -VV
version=v1.35.11
sha256=2eb5ac1342e3f5e18b95536e40691940995a9923e72c031b763ff3acbd7107b9
tool_dir=$(mktemp -d "${RUNNER_TEMP:?}/cloudforge-kubectl.XXXXXX")
curl --fail --location --silent --show-error --retry 2 --max-time 90 \
  "https://dl.k8s.io/release/$version/bin/darwin/arm64/kubectl" -o "$tool_dir/kubectl"
printf '%s  %s\n' "$sha256" "$tool_dir/kubectl" | shasum -a 256 -c
chmod 700 "$tool_dir/kubectl"
printf '%s\n' "$python_dir" "$tool_dir" >> "${GITHUB_PATH:?}"
