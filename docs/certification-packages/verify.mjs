// Offline contract examples. No registry writes, network, execution or publication.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const Ajv2020 = require('@redocly/ajv/dist/2020').default;
const json = path => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const checkShape = new Ajv2020({ strict: true }).compile(json('../../services/api/cloudforge/package_schemas/descriptor-v1.schema.json'));
const cka = json('./fixtures/cka.json');
const synthetic = json('./fixtures/design-cert.json');

// This table stands in for the trusted capability registry in these two examples.
const capabilities = new Map([
  ['single-select-v1', 'answer-key-v1'],
  ['ordered-response-v1', 'order-key-v1'],
]);

function checkReferences(envelope) {
  assert.ok(checkShape(envelope), JSON.stringify(checkShape.errors));
  const { sources, curriculum, activities } = envelope.manifest;
  const objectives = new Set();
  const checkSources = ids => ids.forEach(id => assert.ok(Object.hasOwn(sources, id), 'unknown source'));
  checkSources(curriculum.source_ids);
  for (const domain of Object.values(curriculum.domains)) {
    const range = domain.weight_percent_range;
    if (range) {
      assert.equal(domain.weight_percent, undefined, 'conflicting weights');
      assert.ok(range.min <= range.max, 'reversed weight range');
    }
    for (const objective of Object.keys(domain.objectives)) {
      assert.ok(!objectives.has(objective), 'duplicate objective within curriculum');
      objectives.add(objective);
    }
  }
  const visited = new Set();
  const visiting = new Set();
  function visit(id) {
    if (visited.has(id)) return;
    assert.ok(Object.hasOwn(activities, id), 'unknown local activity');
    assert.ok(!visiting.has(id), 'activity cycle');
    visiting.add(id);
    const activity = activities[id];
    checkSources(activity.source_ids);
    const mapping = [...activity.direct_objective_ids, ...activity.supporting_objective_ids];
    assert.ok(mapping.length && mapping.every(key => objectives.has(key)), 'invalid objective mapping');
    assert.equal(new Set(mapping).size, mapping.length, 'overlapping direct and supporting mappings');
    if (activity.kind !== 'lesson') {
      assert.equal(capabilities.get(activity.strategy_id), activity.validator_id, 'unavailable capability');
      assert.ok(!activity.adapter_id, 'unavailable adapter');
    }
    for (const target of [...activity.prerequisite_ids, ...(activity.component_ids ?? [])]) visit(target);
    visiting.delete(id);
    visited.add(id);
  }
  Object.keys(activities).forEach(visit);
}

function activityIdentity(manifest, localId) {
  return [manifest.vendor_id, manifest.certification_id, manifest.exam_version,
    manifest.package_revision, localId, manifest.activities[localId].revision];
}

for (const fixture of [cka, synthetic]) {
  assert.equal(fixture.manifest.purpose, 'design-fixture');
  assert.deepEqual(fixture.review_refs, {});
  checkReferences(fixture);
}
const nextExam = structuredClone(cka);
nextExam.manifest.exam_version = 'example-next';
checkReferences(nextExam);
const packages = [cka, synthetic, nextExam].map(envelope => envelope.manifest);
const keys = packages.map(manifest => JSON.stringify(activityIdentity(manifest, 'intro')));
assert.equal(new Set(keys).size, 3);

const invalid = [
  ['private grading field on lesson', x => { x.activities.intro.private_grading_sha256 = '0'.repeat(64); }],
  ['inline answer key', x => { x.activities.check.answer = 'fixture-only'; }],
  ['missing private grader reference', x => { delete x.activities.check.private_grading_sha256; }],
  ['invalid content digest', x => { x.activities.intro.content_sha256 = 'short'; }],
  ['unresolved source', x => { x.curriculum.source_ids = ['missing']; }],
  ['cross-package prerequisite', x => { x.activities.check.prerequisite_ids = ['other/intro']; }],
  ['missing local prerequisite', x => { x.activities.check.prerequisite_ids = ['absent']; }],
  ['cyclic prerequisites', x => { x.activities.intro.prerequisite_ids = ['check']; }],
  ['missing objective', x => { x.activities.check.direct_objective_ids = ['absent']; }],
  ['duplicate objective', x => { x.curriculum.domains.second = x.curriculum.domains.sample; }],
  ['overlapping mappings', x => { x.activities.check.supporting_objective_ids = ['objective-01']; }],
  ['reversed weight range', x => { x.curriculum.domains.sample.weight_percent_range = {min: 90, max: 20}; }],
  ['two weight representations', x => { x.curriculum.domains.sample.weight_percent = 15; }],
  ['unavailable strategy', x => { x.activities.check.strategy_id = 'missing'; }],
  ['unavailable execution adapter', x => { x.activities.check.adapter_id = 'unavailable'; }],
  ['unrecognized data', x => { x.auto_publish = true; }],
];
for (const [name, change] of invalid) {
  const broken = structuredClone(synthetic);
  change(broken.manifest);
  assert.throws(() => checkReferences(broken), assert.AssertionError, `Expected rejection for ${name}`);
}
console.log(`Passed: 2 design fixtures, 3 distinct scoped identities, ${invalid.length} rejected invalid descriptors.`);
