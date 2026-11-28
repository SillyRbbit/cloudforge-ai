"""Actual reviewed Terraform package in disposable registries and learner databases."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import uuid

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))
import terraform_course
from cloudforge.database import write_session
from cloudforge.main import HASHER, create_app
from cloudforge.models import Attempt, User
from cloudforge.package_store import PackageStore
from conftest import ORIGIN, anonymous_client


@pytest.fixture
def course(tmp_path, monkeypatch):
    registry = tmp_path / 'terraform-packages.sqlite3'
    installed = terraform_course.install(registry, activate=True)
    monkeypatch.setenv('CLOUDFORGE_PACKAGE_REGISTRY', str(registry))
    manifest, blobs, digest = terraform_course.load()
    return registry, installed, manifest, blobs, digest


def enroll(client):
    card = next(c for c in client.get('/v1/certifications').raise_for_status().json()['courses']
                if c['certification_id'] == 'terraform-associate')
    fields = ('vendor_id', 'certification_id', 'exam_version', 'package_revision', 'generation')
    response = client.post('/v1/enrollments', json={key: card[key] for key in fields}).raise_for_status().json()
    return '/v1/enrollments/' + response['enrollment_id'], card


def start(client, base, lesson, key=None):
    return client.post(base+'/attempts', json={'lesson_id': lesson},
                       headers={'Idempotency-Key': key or str(uuid.uuid4())}).raise_for_status().json()


def stable(form):
    return {key: value for key, value in form.items() if key != 'server_now'}


def correct_assigned_option(item, manifest, blobs):
    definition = manifest['activities'][item['item_id']]
    key = json.loads(blobs[definition['private_grading_sha256']])
    public = json.loads(blobs[definition['content_sha256']])
    text = next(option['text'] for option in public['options'] if option['id'] == key['correct_option_id'])
    # The server freezes newly assigned option IDs and display order per attempt.
    return next(option['id'] for option in item['options'] if option['text'] == text)


def test_installer_requires_review_and_activation_is_explicit_and_repeatable(tmp_path):
    registry = tmp_path / 'packages.sqlite3'
    published = terraform_course.install(registry)
    assert published['active_revision'] is None and published['generation'] is None
    assert PackageStore(registry, terraform_course.POLICY).list_active() == []
    activated = terraform_course.install(registry, activate=True)
    repeated = terraform_course.install(registry, activate=True)
    assert activated == repeated
    assert activated['active_revision'] == 1 and activated['generation'] == 1
    assert activated['release']['digest'] == terraform_course.load()[2]


def test_missing_or_stale_reviews_fail_before_registry_creation(tmp_path, monkeypatch):
    actual = terraform_course.DIRECTORY
    shadow = tmp_path / 'review-shadow'; shadow.mkdir()
    _, _, digest = terraform_course.load()
    frozen = terraform_course.load()
    monkeypatch.setattr(terraform_course, 'load', lambda: frozen)
    monkeypatch.setattr(terraform_course, 'DIRECTORY', shadow)
    registry = tmp_path / 'must-not-exist.sqlite3'
    with pytest.raises(FileNotFoundError):
        terraform_course.install(registry, activate=True)
    assert not registry.exists()
    record = json.loads((actual/'r1-reviews.json').read_text())
    record['manifest_sha256'] = '0'*64
    (shadow/'r1-reviews.json').write_text(json.dumps(record))
    with pytest.raises(ValueError, match='reviewed digest'):
        terraform_course.install(registry, activate=True)
    assert not registry.exists()
    record['manifest_sha256'] = digest
    record['editorial']['status'] = 'changes_requested'
    (shadow/'r1-reviews.json').write_text(json.dumps(record))
    with pytest.raises(ValueError, match='review approvals'):
        terraform_course.install(registry, activate=True)
    assert not registry.exists()


def test_exact_source_capture_and_generated_coverage():
    for script, args in [('build-terraform-course.py', ['--check']),
                         ('check-terraform-course.py', ['--require-reviews'])]:
        subprocess.run([sys.executable, str(ROOT/'scripts'/script), *args], cwd=ROOT, check=True, capture_output=True)


def test_all_78_questions_are_reachable_private_and_server_scored(client, course):
    registry, installed, manifest, blobs, digest = course
    base, card = enroll(client)
    assert card['question_count'] == 78 and card['lesson_count'] == 24
    progress = client.get(base+'/progress').raise_for_status().json()
    assert progress['study_path'] == manifest['study_path']
    public = [progress, card]
    assigned, scores = set(), []
    for lesson in manifest['study_path']:
        public.append(client.get(base+'/lessons/'+lesson).raise_for_status().json())
        form = start(client, base, lesson)
        assert form['score'] is None and form['review'] is None and form['status'] == 'in_progress'
        public.append(copy.deepcopy(form))
        endpoint = base+'/attempts/'+form['id']
        for item in form['questions']:
            assigned.add(item['item_id'])
            form = client.put(endpoint+'/responses/'+item['id'], json={
                'option_id': correct_assigned_option(item, manifest, blobs), 'revision': form['revision']}).raise_for_status().json()
        closed = client.post(endpoint+'/submit', json={'revision': form['revision']}).raise_for_status().json()
        assert closed['status'] == 'submitted' and closed['score'] == closed['total']
        assert all(item['correct'] for item in closed['review'])
        assert stable(client.get(endpoint).json()) == stable(closed)
        scores.append(closed['total'])
    expected = {key for key, a in manifest['activities'].items() if a['kind'] == 'question'}
    assert assigned == expected and sum(scores) == 78
    projection = json.dumps(public, ensure_ascii=False)
    for key in ('correct_option_id', 'private_grading_sha256', 'option_explanations'):
        assert key not in projection
    for key in expected:
        private_hash = manifest['activities'][key]['private_grading_sha256']
        private = json.loads(blobs[private_hash])
        assert private_hash not in projection and private['explanation'] not in projection


def test_resume_duplicate_acceptance_restart_and_account_isolation(app, client, course, tmp_path):
    base, _ = enroll(client)
    form = start(client, base, 'integrated-capstone', 'one-capstone')
    assert start(client, base, 'integrated-capstone', 'one-capstone')['id'] == form['id']
    endpoint = base+'/attempts/'+form['id']
    item = form['questions'][0]
    saved = client.put(endpoint+'/responses/'+item['id'], json={
        'option_id': item['options'][0]['id'], 'revision': form['revision']}).raise_for_status().json()
    assert saved['deadline_at'] == form['deadline_at']
    planned = client.put(base+'/study-plan', json={'lesson_id':'iac-foundations','scheduled_date':'2027-01-01','revision':0}).raise_for_status().json()
    # Recreate the API with the same disposable database, keeping the real session cookie.
    restarted = create_app(str(app.state.engine.url), {ORIGIN})
    with TestClient(restarted) as resumed:
        resumed.cookies.update(client.cookies)
        assert stable(resumed.get(endpoint).raise_for_status().json()) == stable(saved)
        assert resumed.get(base+'/study-plan').json() == planned
    restarted.state.engine.dispose()
    with write_session(app.state.engine) as db:
        db.add(User(id='terraform-other-owner', owner_slot=2, email='other@terraform.test',
                    display_name='Other', password_hash=HASHER.hash('another-local-test-password')))
    with anonymous_client(app) as foreign:
        login = foreign.post('/v1/auth/login', json={'email':'other@terraform.test','password':'another-local-test-password'}).raise_for_status().json()
        foreign.headers['X-CSRF-Token'] = login['csrf_token']
        assert foreign.get(endpoint).status_code == 404
        assert foreign.get(base+'/progress').status_code == 404
        assert foreign.post(base+'/attempts', json={'lesson_id':'iac-foundations'}, headers={'Idempotency-Key':'foreign'}).status_code == 404
        assert foreign.put(endpoint+'/responses/'+item['id'], json={'option_id':item['options'][0]['id'], 'revision':saved['revision']}).status_code == 404
    with TestClient(app) as anonymous:
        assert anonymous.get(endpoint).status_code == 401
    assert stable(client.get(endpoint).json()) == stable(saved)


def test_miss_correction_retry_and_expiry_preserve_original_grade(app, client, course):
    _, _, manifest, blobs, _ = course
    base, _ = enroll(client)
    first = start(client, base, 'check-workflow')
    endpoint = base+'/attempts/'+first['id']
    # No answers yields a real scored miss; client-supplied score fields cannot make a pass.
    bad = client.post(endpoint+'/submit', json={'revision':0, 'score':2, 'total':2})
    assert bad.status_code == 422
    closed = client.post(endpoint+'/submit', json={'revision':0}).raise_for_status().json()
    assert closed['score'] == 0 and closed['total'] == 2
    retry = start(client, base, 'check-workflow')
    assert retry['id'] != first['id']
    retry_url = base+'/attempts/'+retry['id']
    q = retry['questions'][0]
    saved = client.put(retry_url+'/responses/'+q['id'], json={'option_id':correct_assigned_option(q, manifest, blobs), 'revision':0}).raise_for_status().json()
    with write_session(app.state.engine) as db:
        row = db.get(Attempt, retry['id']); row.deadline_at = row.started_at - 1
    expired = client.get(retry_url).raise_for_status().json()
    assert expired['status'] == 'expired' and expired['score'] == 1
    late = client.put(retry_url+'/responses/'+q['id'], json={'option_id':q['options'][0]['id'], 'revision':saved['revision']})
    assert late.status_code == 409
    assert stable(client.get(endpoint).json()) == stable(closed)
