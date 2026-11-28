"""Build only the unpublished Terraform 004 r1 bundle from original authoring data."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/api'))
from cloudforge.package_validation import validate_bundle
from terraform_course_content import CAPSTONE_PACKET, DOMAINS, EXTRA, LESSONS, QUESTIONS

EDITION = ROOT / 'packages/certifications/hashicorp/terraform-associate/004'
POLICY = {'hashicorp': ['developer.hashicorp.com', 'docs.hashicorp.com', 'raw.githubusercontent.com']}


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()


def build():
    blobs = {}

    def put(value):
        payload = value if isinstance(value, bytes) else encode(value)
        digest = hashlib.sha256(payload).hexdigest()
        blobs[digest] = payload
        return digest

    records = json.loads((EDITION / 'r1-sources.json').read_text())
    sources = {}
    for key, record in records.items():
        payload = (EDITION / record['path']).read_bytes()
        assert put(payload) == record['sha256'], f'Altered source: {key}'
        sources[key] = {field: record[field] for field in ('url', 'revision', 'sha256')}
    activities, path = {}, []
    teaching = {obj: l for l in LESSONS for obj in l['objectives']}
    previous = []

    def activity(kind, content, objectives, refs, prerequisites, note, private=None):
        value = dict(kind=kind, revision=1, content_sha256=put(content), source_ids=refs,
                     direct_objective_ids=objectives, supporting_objective_ids=[],
                     prerequisite_ids=prerequisites, mapping_note=note)
        if private:
            value.update(private_grading_sha256=put(private), strategy_id='single-select-v1', validator_id='answer-key-v1')
        return value

    def add_question(key, q, host):
        objective = q['objective']
        instruction = teaching[objective]
        shift = int(hashlib.sha256(key.encode()).hexdigest()[:2], 16) % 4
        # Stable opaque option IDs and varied correct positions; runtime also shuffles.
        order = list(range(4)); order = order[shift:] + order[:shift]
        options = [dict(id=f'choice-{i+1}', text=q['choices'][index]) for i, index in enumerate(order)]
        correct_id = options[order.index(0)]['id']
        public = dict(prompt=q['prompt'], options=options)
        private = dict(correct_option_id=correct_id, explanation=q['explanation'])
        prerequisites = [host] + ([] if host == instruction['id'] else [instruction['id']])
        activities[key] = activity('question', public, [objective], instruction['sources'], prerequisites,
            f'Directly assesses {objective[1:]} through one original scenario decision; server-scored reasoning, not live execution.', private)

    for domain, (title, objectives) in DOMAINS.items():
        units = [l for l in LESSONS if l['objectives'][0] in objectives]
        for unit in units:
            key = unit['id']
            public = {field: unit[field] for field in ('title', 'learning_outcome', 'worked_example')}
            public['body'] = unit['body'] + '\n\nPractice: ' + unit['practice'] + '\n\nExpected outcome: ' + unit['expected'] + '\n\nCleanup: ' + unit['cleanup']
            activities[key] = activity('lesson', public, unit['objectives'], unit['sources'], previous,
                'Original instruction and worked example for the directly listed official objectives; reading completion is self-reported.')
            path.append(key); previous = [key]
            for q in QUESTIONS:
                if q['objective'] in unit['objectives']:
                    add_question(q.get('id', 'apply-' + q['objective']), q, key)
        host = 'check-' + domain
        public = dict(title=title + ' · Domain check',
            body='Two original decisions sample this domain. Revisit the linked teaching modules after a miss. These questions supplement the direct lesson questions; they are not a complete domain mastery test. Select Start practice explicitly when ready. The server sets a ten-minute deadline for this form.',
            learning_outcome='Explain a decision from a supplied situation while preserving the difference between reasoning and executed evidence.',
            worked_example='Before answering, identify the artifact or operation described, name the relevant Terraform boundary, and reject any conclusion that requires an observation not supplied. The check has its own questions; this example provides a method, not an answer key.')
        refs = list(dict.fromkeys(s for unit in units for s in unit['sources']))
        activities[host] = activity('lesson', public, [], refs, previous, 'Hosts sampled domain decisions; the linked teaching lessons carry direct instructional coverage.')
        activities[host]['supporting_objective_ids'] = list(objectives)
        path.append(host); previous = [host]
        for index, q in enumerate(EXTRA[host], 1):
            add_question(f'{host}-{index:02d}', q, host)

    for host, title in [('cumulative-check', 'Cumulative practice · Review a Terraform change'),
                        ('integrated-capstone', 'Integrated capstone · Review Cedar release C17')]:
        body = CAPSTONE_PACKET if host == 'integrated-capstone' else (
            'Eight original decisions sample all eight domains. This is local knowledge practice with a ten-minute server deadline, not an official exam simulation or readiness prediction. Read each supplied situation, choose one answer and submit deliberately. Repeating the same form uses familiar material.')
        public = dict(title=title, body=body,
            learning_outcome='Connect configuration, workflow, ownership and collaboration decisions without overstating the evidence.',
            worked_example='A hypothetical reviewer sees a configuration diff but no apply result. The reviewer first distinguishes intended behavior from observations, then asks which additional evidence would justify a release claim. Use that method on each criterion; feedback and correct answers are withheld until the form closes.')
        activities[host] = activity('lesson', public, [], ['outline'], previous, 'Hosts eight separately scored reasoning criteria, one from each domain.')
        activities[host]['supporting_objective_ids'] = list(teaching)
        path.append(host); previous = [host]
        for index, q in enumerate(EXTRA[host], 1):
            add_question(f'{host}-{index:02d}', q, host)

    manifest = dict(purpose='release-candidate', vendor_id='hashicorp', certification_id='terraform-associate',
        exam_version='004', package_revision=1, title='Terraform Associate (004) · Local course',
        attribution='Original CloudForge teaching, fictional scenarios and assessments. HashiCorp official sources are retained as dated, digest-bound review captures. Independent study aid; no affiliation, official exam questions, vendor credential or cloud execution claim. Exam baseline: Terraform 1.12. Local CLI verification is reported separately.',
        sources=sources, curriculum=dict(revision='004-r1', source_ids=['outline'],
            domains={key: dict(title=title, objectives=objectives) for key, (title, objectives) in DOMAINS.items()}),
        activities=activities, study_path=path)
    envelope = dict(descriptor_version=1, manifest=manifest, review_refs={})
    _, digest = validate_bundle(encode(envelope), blobs, POLICY)
    return envelope, blobs, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Compare generated bytes with the checked-in candidate without writing.')
    args = parser.parse_args()
    envelope, blobs, digest = build()
    destination = EDITION / 'r1'
    expected = {'descriptor.json': encode(envelope), **{f'blobs/{k}': v for k, v in blobs.items()}}
    if args.check:
        actual = {str(p.relative_to(destination)): p.read_bytes() for p in destination.rglob('*') if p.is_file()}
        if actual != expected:
            raise SystemExit('Terraform candidate differs from authoring data/source captures. Regenerate and re-review before release.')
    else:
        review = EDITION / 'r1-reviews.json'
        if review.exists() and json.loads(review.read_text())['manifest_sha256'] != digest:
            raise SystemExit('A reviewed r1 is immutable. Remove only an unpublished draft review deliberately, or author a new release.')
        (destination / 'blobs').mkdir(parents=True, exist_ok=True)
        for path, payload in expected.items():
            (destination / path).write_bytes(payload)
        for old in (destination / 'blobs').iterdir():
            if f'blobs/{old.name}' not in expected:
                old.unlink()  # This builder owns only the unpublished r1 candidate's generated blobs.
    print(json.dumps(dict(manifest_sha256=digest, lessons=len(envelope['manifest']['study_path']),
                          questions=sum(a['kind']=='question' for a in envelope['manifest']['activities'].values()), blobs=len(blobs))))


if __name__ == '__main__':
    main()
