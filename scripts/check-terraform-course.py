"""Audit the actual Terraform package against the independently captured official outline."""
import argparse
from collections import defaultdict
import hashlib
import json
import re

from terraform_course import DIRECTORY, ROOT, load, reviews

REPORT = ROOT / 'docs/TERRAFORM_COVERAGE.md'
GUIDE = 'https://docs.hashicorp.com/certifications/terraform-associate'
LAB_OBJECTIVES = set('o2d o3a o3b o3c o3d o3e o3f o3g o4b o4c o4d o4e o4f o4g o4h o5a o5b o5c o6a o7b'.split())


def require(value, message):
    if not value:
        raise ValueError(message)


def audit(require_review=False):
    manifest, blobs, digest = load()
    if require_review:
        reviews(digest)
    source_records = json.loads((DIRECTORY / 'r1-sources.json').read_text())
    require(set(source_records) == set(manifest['sources']), 'Source provenance inventory differs from manifest.')
    for key, pin in manifest['sources'].items():
        record = source_records[key]
        raw = (DIRECTORY / record['path']).read_bytes()
        require(raw == blobs[pin['sha256']] and hashlib.sha256(raw).hexdigest() == record['sha256'], f'Altered source capture {key}')
        require(pin['url'] == record['url'] and pin['revision'] == record['revision'], f'Changed source locator {key}')
        require(record['retrieved_utc'].startswith('2026-11-27T') and record['upstream_revision'] is None, f'Unexpected provenance {key}')
        if any(part in pin['url'] for part in ('/language/', '/cli/', '/internals/')) or key == 'intro':
            require('/v1.12.x' in pin['url'] and '\n\nv1.12.x\n' in raw.decode(), f'Wrong Terraform documentation edition {key}')
    outline = blobs[manifest['sources']['outline']['sha256']].decode()
    require('Terraform Associate (004)' in outline and 'Terraform 1.12' in outline, 'Official exam identity/baseline changed.')
    section = outline.split('Exam Objectives\n', 1)[1].split('Renew Your Certification', 1)[0]
    official = dict(re.findall(r'^([1-8][a-h]) (.+)$', section, re.M))
    expected_ids = {f'o{number}{letter}' for number, count in enumerate((3, 4, 7, 8, 4, 4, 3, 4), 1)
                    for letter in 'abcdefgh'[:count]}
    require({'o'+k for k in official} == expected_ids, 'Official objective inventory differs from the audited 37-objective baseline.')
    domains = manifest['curriculum']['domains']
    objectives = {key: text for domain in domains.values() for key, text in domain['objectives'].items()}
    require(set(objectives) == expected_ids and len(domains) == 8, 'Missing or extraneous curriculum objectives.')
    activities = manifest['activities']
    content = {key: json.loads(blobs[a['content_sha256']]) for key, a in activities.items()}
    teaching = defaultdict(list)
    forms = defaultdict(list)
    prompts, explanations = set(), []
    for key, activity in activities.items():
        if activity['kind'] == 'lesson':
            for objective in activity['direct_objective_ids']:
                teaching[objective].append(key)
            if activity['direct_objective_ids']:
                for label in ('Practice:', 'Expected outcome:', 'Cleanup:'):
                    require(label in content[key]['body'], f'Missing learner instruction {label} in {key}')
                require(len(content[key]['worked_example'].split()) >= 65, f'Missing meaningful worked example: {key}')
        else:
            require(activity['kind'] == 'question' and activity['strategy_id'] == 'single-select-v1', f'Unsupported activity {key}')
            host = next((p for p in activity['prerequisite_ids'] if activities[p]['kind'] == 'lesson'), None)
            require(host in manifest['study_path'], f'Unreachable assessment {key}')
            forms[host].append(key)
            normalized = ' '.join(content[key]['prompt'].casefold().split())
            require(normalized not in prompts, f'Duplicate question {key}')
            prompts.add(normalized)
            private = json.loads(blobs[activity['private_grading_sha256']])
            require(len(private['explanation'].split()) >= 20, f'Insufficient feedback {key}')
            explanations.append(private['explanation'])
            require(activity['direct_objective_ids'], f'Unmapped scored decision {key}')
    require(len(prompts) == 78 and len(manifest['study_path']) == 24 and len(teaching) == 37, 'Unexpected reviewed course structure.')
    require(len({v[0] for v in teaching.values()}) == 14, 'Expected fourteen teaching modules.')
    require(set(teaching) == expected_ids and all(len(v) == 1 for v in teaching.values()), 'Teaching must directly cover every objective exactly once.')
    for objective in expected_ids:
        key = 'apply-' + objective
        require(key in activities and activities[key]['direct_objective_ids'] == [objective], f'Missing direct scored question {objective}')
        require(key in forms[teaching[objective][0]], f'Question grouped under wrong lesson {objective}')
    for host, items in forms.items():
        if host.startswith('check-') or host in ('cumulative-check', 'integrated-capstone'):
            require(len(items) == (2 if host.startswith('check-') else 8), f'Wrong form size {host}')
            domains_seen = {activities[q]['direct_objective_ids'][0][1] for q in items}
            target = {str(list(domains).index(host.removeprefix('check-'))+1)} if host.startswith('check-') else set('12345678')
            require(domains_seen == target, f'Wrong domain distribution {host}')
            for q in items:
                objective = activities[q]['direct_objective_ids'][0]
                require(teaching[objective][0] in activities[q]['prerequisite_ids'][1:], f'Missing teaching review link {q}')
    public = '\n'.join(json.dumps(value, ensure_ascii=False) for value in content.values())
    require(all(explanation not in public for explanation in explanations), 'An unreleased explanation is in public content.')
    require(all(word not in public for word in ('correct_option_id', 'private_grading_sha256')), 'Private keys in public content.')

    def link(key, title):
        return f'[{title}](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/{activities[key]["content_sha256"]})'
    lines = ['# Terraform Associate 004 objective coverage', '',
        f'Release 1 manifest SHA-256 `{digest}`. [Official outline]({GUIDE}) captured November 27, 2026: 37 objectives in eight domains; exam baseline Terraform 1.12. HashiCorp did not expose an immutable source revision in these captures. Each retained text snapshot has a retrieval timestamp and exact digest; versioned language pages use the explicit 1.12.x path.', '',
        'Fourteen teaching modules provide instruction, an original worked example, practice, an expected outcome and cleanup. Each official objective has a distinct scored lesson question, with nine additional applied syntax and configuration decisions (46 lesson questions). The eight two-question domain checks are samples; cumulative and capstone forms each sample all eight domains, giving 78 questions overall. These are local reasoning checks, not an official exam simulation, certification award or mastery prediction.', '',
        'The optional terminal exercises produce separate local CLI observations. “Partial CLI exercise” below means selected mechanisms from that objective are exercised, not that the full objective or a real provider has been verified. Other practice uses original supplied situations. No quiz score records terminal execution. See [course and verification guide](TERRAFORM_COURSE.md).', '',
        '| Domain | Objectives with instruction and direct scored practice |', '| --- | --- |']
    for key, domain in domains.items():
        count = len(domain['objectives']); lines.append(f'| {domain["title"]} | {count}/{count} |')
    lines += ['', '## Forms', '', '| Form | Questions |', '| --- | ---: |']
    for host in manifest['study_path']:
        lines.append(f'| {link(host, content[host]["title"])} | {len(forms[host])} |')
    for domain in domains.values():
        lines += ['', f'## {domain["title"]}', '', '| Official ID | Local learning objective | Instruction and worked example | Direct scored question | Additional practice |', '| --- | --- | --- | --- | --- |']
        for objective, title in domain['objectives'].items():
            lesson = teaching[objective][0]
            lines.append(f'| [{objective[1:]}]({GUIDE}#exam-objectives) | {title} | {link(lesson, content[lesson]["title"])} | {link("apply-"+objective, "apply-"+objective)} | '+ ('Partial local CLI exercise' if objective in LAB_OBJECTIVES else 'Supplied scenario / configuration inspection') + ' |')
    return {'manifest_sha256': digest, 'objectives': len(expected_ids), 'teaching_modules': 14, 'forms': len(forms), 'questions': len(prompts)}, '\n'.join(lines)+'\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-report', action='store_true')
    parser.add_argument('--require-reviews', action='store_true')
    args = parser.parse_args()
    result, report = audit(args.require_reviews)
    if args.write_report:
        REPORT.write_text(report)
    elif not REPORT.exists() or REPORT.read_text() != report:
        raise SystemExit('Coverage report is missing or stale; run --write-report and review it.')
    print(json.dumps(result))
