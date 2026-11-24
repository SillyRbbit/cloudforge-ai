#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ ! -d .venv ]; then python3 -m venv .venv; fi
if ! .venv/bin/python -m pip --version >/dev/null 2>&1; then .venv/bin/python -m ensurepip; fi
.venv/bin/python -m pip install -r requirements.lock
npm ci
printf '\nSetup complete. Start CloudForge AI with: npm run dev\n'
