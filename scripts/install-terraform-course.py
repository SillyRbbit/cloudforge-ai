"""Publish reviewed Terraform 004 r1 to an explicitly selected private registry."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from terraform_course import install

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry', required=True, type=Path, help='Explicit operator registry; no implicit learner-registry writes.')
    parser.add_argument('--activate', action='store_true', help='Activate only if this edition has no default yet; does not enroll or upgrade learners.')
    args = parser.parse_args()
    try:
        print(json.dumps(install(args.registry, activate=args.activate)))
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        sys.exit(f'Terraform installation failed: {error}')
