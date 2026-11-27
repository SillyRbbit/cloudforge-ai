"""Terraform course operator helpers. No learner application imports this module."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/api'))
from cloudforge.package_store import PackageStore, _read_bundle
from cloudforge.package_validation import validate_bundle

EDITION = ('hashicorp', 'terraform-associate', '004')
DIRECTORY = ROOT / 'packages/certifications/hashicorp/terraform-associate/004'
POLICY = {'hashicorp': ['developer.hashicorp.com', 'docs.hashicorp.com', 'raw.githubusercontent.com']}


def load():
    descriptor, blobs = _read_bundle(DIRECTORY / 'r1')
    manifest, digest = validate_bundle(descriptor, blobs, POLICY)
    if (manifest['vendor_id'], manifest['certification_id'], manifest['exam_version'], manifest['package_revision']) != (*EDITION, 1):
        raise ValueError('Unexpected Terraform release identity.')
    return manifest, blobs, digest


def reviews(digest):
    record = json.loads((DIRECTORY / 'r1-reviews.json').read_text())
    if record['manifest_sha256'] != digest:
        raise ValueError('Terraform release differs from the independently reviewed digest.')
    identities = []
    for role in ('technical', 'editorial'):
        review = record[role]
        if review.get('status') != 'approved' or not review.get('reviewer', '').strip() or not review.get('evidence', '').strip():
            raise ValueError('Both actual independent review approvals are required.')
        identities.append(review['reviewer'])
    if len(set(identities)) != 2:
        raise ValueError('Technical and editorial reviewer identities must differ.')
    return record


def install(path, *, activate=False):
    _, _, digest = load()
    record = reviews(digest)  # Fail before creating or changing the operator registry.
    store = PackageStore(path, POLICY)
    candidate = store.stage(DIRECTORY / 'r1')
    validated = store.validate(candidate)
    if validated['digest'] != digest:
        raise ValueError('Staged package differs from reviewed source.')
    for role in ('technical', 'editorial'):
        value = record[role]
        store.review(candidate, role, value['reviewer'], value['evidence'], digest)
    release = store.publish(candidate)
    current = next((r for r in store.list_active() if tuple(r[k] for k in
                   ('vendor_id', 'certification_id', 'exam_version')) == EDITION), None)
    if activate and current is None:
        try:
            current = store.activate(*EDITION, 1, expected_generation=0)
        except ValueError:
            current = next((r for r in store.list_active() if tuple(r[k] for k in
                           ('vendor_id', 'certification_id', 'exam_version')) == EDITION), None)
            if current is None or current['digest'] != digest:
                raise
    # Never roll an existing later release back or silently replace its default.
    return {'release': release, 'active_revision': current['package_revision'] if current else None,
            'generation': current['generation'] if current else None}
