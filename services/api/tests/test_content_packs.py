"""Publication safety, direct coverage, and immutable attempt/plan upgrades."""

from copy import deepcopy
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import cloudforge.catalog as catalog
import cloudforge.content_registry as registry
import cloudforge.main as main
from cloudforge.content import snapshot_questions as legacy_questions
from cloudforge.database import write_session
from cloudforge.models import Attempt, StudyPlan
from conftest import ORIGIN
from test_api import clone_client, private_snapshot
from test_curriculum_plan import begin, create_plan


@pytest.fixture
def raw_packs():
    return registry.load_published()[0]


def write_candidate(tmp_path, pack):
    path = tmp_path / f"candidate-{pack['revision']}.json"
    path.write_bytes(registry.canonical_bytes(pack))
    return path


def test_published_packs_are_pinned_and_runtime_immutable(raw_packs):
    first, second, third, fourth = raw_packs
    assert (len(fourth["lessons"]), len(fourth["questions"])) == (24, 120)
    assert fourth["lessons"][0]["id"] == "cka-cluster-preflight"
    assert all(row["coverage"] == "lesson_and_practice" for row in outcomes(fourth).values())
    assert (len(first['lessons']), len(first['questions'])) == (6, 30)
    assert (len(second['lessons']), len(second['questions'])) == (7, 35)
    assert (len(third['lessons']), len(third['questions'])) == (8, 40)
    assert third['lessons'][:7] == second['lessons']
    assert third['questions'][:35] == second['questions']
    lesson = third['lessons'][-1]
    assert lesson['id'] == 'cka-application-configuration' and lesson['revision'] == 1
    for number, question in enumerate(third['questions'][-5:], start=1):
        assert question['id'] == f"{lesson['id']}-q{number:02}"
        assert question['lesson_id'] == lesson['id'] and question['revision'] == 1
        assert question['objective_ids'] == lesson['objective_ids'] == ['workloads-02']
    assert second['lessons'][:6] == first['lessons']
    assert second['questions'][:30] == first['questions']
    assert second['source_sha256'] == registry.load_curriculum()['source_sha256']
    assert len({item['id'] for item in second['questions']}) == 35
    assert all(item['revision'] == 1 for item in second['questions'])
    with pytest.raises(TypeError):
        catalog.get_pack(1)['lessons'][0]['title'] = 'changed'
    with pytest.raises(TypeError):
        catalog.get_pack(2)['questions'][0]['options'][0] = 'changed'


@pytest.mark.parametrize("invalid", ["missing_outcome", "missing_cleanup", "floating_source", "gap"])
def test_course_content_contract_rejects_incomplete_candidate(raw_packs, invalid):
    candidate = deepcopy(raw_packs[3])
    first = candidate["lessons"][0]
    if invalid in {"missing_outcome", "missing_cleanup"}:
        heading = "Learning outcome" if invalid == "missing_outcome" else "Cleanup"
        first["sections"] = [section for section in first["sections"] if section["heading"] != heading]
    elif invalid == "floating_source":
        first["sources"][0]["url"] = "https://kubernetes.io/docs/"
    else:
        first["supporting_objective_ids"] = first["objective_ids"]
        first["objective_ids"] = []
    with pytest.raises(ValueError, match="Course lessons|Course lesson sources|teach and assess"):
        registry.validate_pack(candidate, registry.load_curriculum(), raw_packs[:3])


@pytest.mark.parametrize('mutation', [
    'unknown_reference', 'unmapped', 'duplicate_item', 'invalid_key', 'missing_item',
    'unreviewed', 'unsafe_source', 'cycle', 'missing_mapping_note', 'invalid_source_commit',
])
def test_invalid_candidates_are_rejected_without_publication(raw_packs, tmp_path, mutation):
    pack = deepcopy(raw_packs[0])
    if mutation == 'unknown_reference':
        pack['questions'][0]['supporting_objective_ids'] = ['missing-99']
    elif mutation == 'unmapped':
        pack['questions'][0]['objective_ids'] = []
        pack['questions'][0]['supporting_objective_ids'] = []
    elif mutation == 'duplicate_item':
        pack['questions'][1]['id'] = pack['questions'][0]['id']
    elif mutation == 'invalid_key':
        pack['questions'][0]['answer'] = 4
    elif mutation == 'missing_item':
        pack['questions'].pop()
    elif mutation == 'unreviewed':
        pack['publication_review']['status'] = 'pending'
    elif mutation == 'unsafe_source':
        pack['lessons'][0]['sources'][0]['url'] = 'http://127.0.0.1/private'
    elif mutation == 'cycle':
        pack['lessons'][0]['prerequisite_ids'] = [pack['lessons'][0]['id']]
    elif mutation == 'missing_mapping_note':
        pack['lessons'][0]['mapping_note'] = ''
    elif mutation == 'invalid_source_commit':
        pack['source_commit'] = '0' * 40
    directory = tmp_path / 'published'
    with pytest.raises(ValueError):
        registry.publish_pack(write_candidate(tmp_path, pack), directory)
    assert not (directory / 'index.json').exists()
    assert not list(directory.glob('cka-starter-v*.json'))


@pytest.mark.parametrize('links', [
    'cka-configmap-deployment',
    ['cka-missing-exercise'],
    ['cka-secret-deployment', 'cka-secret-deployment'],
])
def test_publication_checks_lesson_exercise_links_before_writing(raw_packs, tmp_path, links):
    directory = tmp_path / 'published'
    for prior in raw_packs[:2]:
        registry.publish_pack(write_candidate(tmp_path, prior), directory)
    index_before = (directory / 'index.json').read_bytes()
    candidate = deepcopy(raw_packs[2])
    candidate['lessons'][-1]['exercise_ids'] = links
    with pytest.raises(ValueError, match='must link distinct exercises available'):
        registry.publish_pack(write_candidate(tmp_path, candidate), directory)
    assert (directory / 'index.json').read_bytes() == index_before
    assert not (directory / 'cka-starter-v3.json').exists()


def test_application_configuration_and_deployments_link_same_exercises(client):
    lesson_id = 'cka-application-configuration'
    configuration = client.get(f'/v1/lessons/{lesson_id}').raise_for_status().json()
    deployments = client.get('/v1/lessons/cka-deployments').raise_for_status().json()
    assert {row['id'] for row in configuration['exercises']} == {
        'cka-configmap-deployment', 'cka-secret-deployment',
    }
    assert configuration['exercises'] == deployments['exercises']
    objective = next(row for domain in client.get('/v1/objectives').json()['domains']
                     for row in domain['objectives'] if row['id'] == 'workloads-02')
    assert objective['lesson_ids'] == objective['practice_lesson_ids'] == [lesson_id]
    assert objective['exercises'] == configuration['exercises']
    assert (objective['lesson_count'], objective['question_count'], objective['exercise_count']) == (1, 5, 2)


def test_duplicate_curriculum_ids_are_rejected():
    curriculum = registry.load_curriculum()
    duplicate_domain = deepcopy(curriculum)
    duplicate_domain['domains'][1]['id'] = duplicate_domain['domains'][0]['id']
    with pytest.raises(ValueError, match='domain IDs'):
        registry.validate_curriculum(duplicate_domain)
    duplicate_objective = deepcopy(curriculum)
    duplicate_objective['domains'][1]['objectives'][0]['id'] = duplicate_objective['domains'][0]['objectives'][0]['id']
    with pytest.raises(ValueError, match='objective IDs'):
        registry.validate_curriculum(duplicate_objective)


def test_asset_revision_drift_removal_and_rollback_are_rejected(raw_packs):
    curriculum = registry.load_curriculum()
    raw_packs = raw_packs[:2]
    candidate = deepcopy(raw_packs[1])
    candidate['revision'] = 3
    changed = deepcopy(candidate)
    changed['questions'][0]['explanation'] += ' Changed.'
    with pytest.raises(ValueError, match='cannot change'):
        registry.validate_pack(changed, curriculum, raw_packs)
    changed_lesson = deepcopy(candidate)
    changed_lesson['lessons'][0]['title'] += ' Changed'
    with pytest.raises(ValueError, match='cannot change'):
        registry.validate_pack(changed_lesson, curriculum, raw_packs)
    removed = deepcopy(candidate)
    removed['lessons'].pop()
    removed['questions'] = removed['questions'][:30]
    with pytest.raises(ValueError, match='cannot be removed'):
        registry.validate_pack(removed, curriculum, raw_packs)
    prerequisite = deepcopy(candidate)
    prerequisite['lessons'][-1]['revision'] = 2
    prerequisite['lessons'][-1]['prerequisite_ids'] = ['cka-troubleshooting']
    with pytest.raises(ValueError, match='prerequisites cannot change'):
        registry.validate_pack(prerequisite, curriculum, raw_packs)
    changed['questions'][0]['revision'] = 2
    registry.validate_pack(changed, curriculum, raw_packs)
    rollback = deepcopy(candidate)
    rollback['revision'] = 4
    with pytest.raises(ValueError, match='backwards'):
        registry.validate_pack(rollback, curriculum, [*raw_packs, changed])


def test_publication_is_append_only_detects_drift_and_recovers_identical_orphan(raw_packs, tmp_path, monkeypatch):
    directory = tmp_path / 'published'
    first_path = write_candidate(tmp_path, raw_packs[0])
    second_path = write_candidate(tmp_path, raw_packs[1])
    assert registry.publish_pack(first_path, directory) == 1
    before_index = (directory / 'index.json').read_bytes()
    replace = registry.os.replace
    def interrupt_index(source, destination):
        if Path(destination).name == 'index.json':
            raise OSError('injected index registration interruption')
        return replace(source, destination)
    monkeypatch.setattr(registry.os, 'replace', interrupt_index)
    with pytest.raises(OSError, match='interruption'):
        registry.publish_pack(second_path, directory)
    assert (directory / 'index.json').read_bytes() == before_index
    assert (directory / 'cka-starter-v2.json').read_bytes() == registry.canonical_bytes(raw_packs[1])
    assert registry.load_published(directory)[1] == 1
    monkeypatch.setattr(registry.os, 'replace', replace)
    assert registry.publish_pack(second_path, directory) == 2
    assert registry.load_published(directory)[1] == 2
    with pytest.raises(ValueError):
        registry.publish_pack(first_path, directory)
    published_first = directory / 'cka-starter-v1.json'
    published_first.write_bytes(published_first.read_bytes() + b' ')
    with pytest.raises(ValueError, match='digest changed'):
        registry.load_published(directory)


def test_publication_refuses_different_orphan_bytes(raw_packs, tmp_path):
    directory = tmp_path / 'published'
    registry.publish_pack(write_candidate(tmp_path, raw_packs[0]), directory)
    (directory / 'cka-starter-v2.json').write_text('unrelated file')
    with pytest.raises(ValueError, match='refusing overwrite'):
        registry.publish_pack(write_candidate(tmp_path, raw_packs[1]), directory)
    assert (directory / 'cka-starter-v2.json').read_text() == 'unrelated file'
    assert registry.load_published(directory)[1] == 1


def outcomes(pack):
    return {objective['id']: objective for domain in catalog.objective_projection(pack)['domains'] for objective in domain['objectives']}


def test_full_official_map_direct_support_and_all_coverage_states(raw_packs, client):
    projection = client.get('/v1/objectives').json()
    assert projection['source_url'] == registry.load_curriculum()['source_url']
    assert projection['pack_revision'] == 4 and projection['curriculum_revision'] == 'v1.37'
    assert sum(domain['weight_percent'] for domain in projection['domains']) == 100
    first, second = outcomes(raw_packs[0]), outcomes(raw_packs[1])
    assert len(first) == len(second) == 27
    assert first['networking-02']['coverage'] == 'gap'
    assert second['networking-02']['coverage'] == 'lesson_and_practice'
    assert second['networking-02']['lesson_count'] == 1
    assert second['networking-02']['question_count'] == 5
    assert second['networking-02']['practice_lesson_ids'] == ['cka-network-policy']
    assert second['networking-04']['coverage'] == 'gap'
    rbac = second['cluster-01']
    assert rbac['lesson_ids'] == ['cka-rbac']
    assert rbac['supporting_lesson_ids'] == ['cka-contexts']
    assert rbac['question_count'] == 6 and rbac['supporting_question_count'] == 4
    assert rbac['practice_lesson_ids'] == ['cka-contexts', 'cka-rbac']
    practice_only = deepcopy(raw_packs[1])
    practice_only['lessons'][-1]['objective_ids'] = []
    practice_only['lessons'][-1]['supporting_objective_ids'] = ['networking-02']
    objective = outcomes(practice_only)['networking-02']
    assert objective['coverage'] == 'practice_only' and objective['lesson_ids'] == []
    assert objective['practice_lesson_ids'] == ['cka-network-policy']
    lesson_only = deepcopy(raw_packs[1])
    for question in lesson_only['questions'][-5:]:
        question['objective_ids'] = []
        question['supporting_objective_ids'] = ['networking-02']
    objective = outcomes(lesson_only)['networking-02']
    assert objective['coverage'] == 'lesson_only' and objective['question_count'] == 0
    assert objective['supporting_question_count'] == 5 and objective['practice_lesson_ids'] == []
    # Completing a supporting lesson never marks the official objective studied.
    studied = catalog.objective_projection(raw_packs[1], {'cka-contexts'}, set())
    assert studied['domains'][0]['objectives'][0]['status'] == 'not_started'


def test_pack_upgrade_keeps_attempts_reviews_and_old_plan_until_explicit_regeneration(app, client):
    url = app.state.engine.url.render_as_string(hide_password=False)
    first_app = main.create_app(url, {ORIGIN}, pack_revision=1)
    second_app = main.create_app(url, {ORIGIN}, pack_revision=2)
    client = clone_client(second_app, client)
    first = clone_client(first_app, client)
    assert first.get('/v1/progress').json()['total_lessons'] == 6
    plan = create_plan(first, 60)
    assert len(plan['entries']) == 6
    attempt = begin(first, 'cka-service-selectors')
    assert attempt['pack_revision'] == 1
    item_ids = [question['item_id'] for question in attempt['questions']]
    assert all(item_ids) and all(question['item_revision'] == 1 for question in attempt['questions'])
    assert 'correct_option_id' not in json.dumps(attempt)
    with Session(app.state.engine) as db:
        row = db.get(Attempt, attempt['id'])
        frozen_before = deepcopy(row.snapshot)
        deadline_before = row.deadline_at
    # Resume the existing pack-1 active attempt through the upgraded app.
    assert client.get('/v1/progress').json()['total_lessons'] == 7
    resumed = begin(client, 'cka-service-selectors')
    assert resumed['id'] == attempt['id'] and resumed['pack_revision'] == 1
    with Session(app.state.engine) as db:
        row = db.get(Attempt, attempt['id'])
        assert row.snapshot == frozen_before and row.deadline_at == deadline_before
    result = first.post(f"/v1/attempts/{attempt['id']}/submit", json={}).json()
    reviewed = first.post('/v1/study-plan/reviews', json={'attempt_id':attempt['id'], 'scheduled_date':'2026-12-20', 'revision':1}).json()['plan']
    edited = first.patch(f"/v1/study-plan/entries/{reviewed['entries'][-1]['id']}", json={'revision':2,'completed':True}).json()['plan']
    with Session(app.state.engine) as db:
        stored_entries = deepcopy(db.scalar(select(StudyPlan)).entries)
    old_plan = client.get('/v1/study-plan').json()['plan']
    assert old_plan['entries'] == edited['entries'] and old_plan['revision'] == 3
    assert any('New lessons are available' in warning for warning in old_plan['warnings'])
    with Session(app.state.engine) as db:
        assert db.scalar(select(StudyPlan)).entries == stored_entries
    old_result = client.get(f"/v1/attempts/{attempt['id']}").json()
    for key in ('questions','review','score','deadline_at','pack_revision'):
        assert old_result[key] == result[key]
    fresh = begin(client, 'cka-service-selectors')
    assert fresh['pack_revision'] == 2
    assert [question['item_id'] for question in fresh['questions']] == item_ids
    assert [question['id'] for question in fresh['questions']] != [question['id'] for question in attempt['questions']]
    regenerated = create_plan(client, 60, revision=3)
    assert len(regenerated['entries']) == 8
    assert regenerated['entries'][-1] == edited['entries'][-1]
    first_app.state.engine.dispose()
    second_app.state.engine.dispose()


def test_prepack_snapshot_stays_unmodified_and_reports_legacy_identity(app, client):
    attempt = begin(client, 'cka-service-selectors')
    original = legacy_questions()
    with write_session(app.state.engine) as db:
        db.get(Attempt, attempt['id']).snapshot = deepcopy(original)
    result = client.get(f"/v1/attempts/{attempt['id']}").json()
    assert result['pack_id'] is None and result['pack_revision'] is None
    assert result['curriculum_revision'] is None
    assert all(question['item_id'] is None and question['item_revision'] is None for question in result['questions'])
    with Session(app.state.engine) as db:
        assert db.get(Attempt, attempt['id']).snapshot == original


def test_historical_titles_do_not_follow_future_latest_title(app, client, monkeypatch):
    attempt = begin(client, 'cka-service-selectors')
    client.post(f"/v1/attempts/{attempt['id']}/submit", json={})
    expected = attempt['lesson_title']
    latest = dict(catalog.LESSON_BY_ID)
    latest['cka-service-selectors'] = {**latest['cka-service-selectors'], 'title':'A future title', 'revision':2}
    monkeypatch.setattr(main, 'LESSON_BY_ID', latest)
    assert client.get(f"/v1/attempts/{attempt['id']}").json()['lesson_title'] == expected
    assert client.get('/v1/practice-history').json()['attempts'][0]['lesson_title'] == expected
    # A pre-pack snapshot uses the immutable lesson/revision lookup as well.
    with write_session(app.state.engine) as db:
        db.get(Attempt, attempt['id']).snapshot = legacy_questions()
    assert client.get(f"/v1/attempts/{attempt['id']}").json()['lesson_title'] == expected
