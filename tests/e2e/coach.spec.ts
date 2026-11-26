import { devices, type Page } from '@playwright/test';
import type { StudyPlan } from '../../apps/web/lib/types';
import { mkdir } from 'node:fs/promises';
import { test, expect } from './coach-fixture';
import { preflightWithoutCluster, seedPracticalObservations, seedStorageObservations, type PracticalRequirement } from './live-lab-operator';

const original = 'cka-secret-deployment';
const variation = 'cka-secret-deployment-transfer';
const lesson = 'cka-application-configuration';
const networkLesson = 'cka-network-policy';
const networkExercise = 'cka-network-policy-ingress';
const serviceCase = 'cka-service-selector-repair';
const caseSession = '/coach?scope=troubleshooting-05';
const dashboardSession = '/coach?scope=dashboard';
const networkSession = '/coach?scope=networking-02';

const validPolicy = `apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: api-ingress, namespace: study}
spec:
  podSelector: {matchLabels: {app: api}}
  policyTypes: [Ingress]
  ingress:
    - from: [{podSelector: {matchLabels: {role: client}}}]
      ports: [{protocol: TCP, port: 8080}]
`;
const delayedPolicy = validPolicy
  .replace('name: api-ingress', 'name: metrics-ingress')
  .replace('app: api', 'component: metrics')
  .replace('role: client', 'caller: collector')
  .replace('port: 8080', 'port: 9090');
const broadPolicy = validPolicy.replace('podSelector: {matchLabels: {role: client}}', 'podSelector: {}');

function manifest(app: 'api' | 'worker' | 'reporter') {
  const [name, key, variable] = {
    api: ['app-credentials', 'api-token', 'APP_TOKEN'],
    worker: ['worker-credentials', 'queue-token', 'QUEUE_TOKEN'],
    reporter: ['report-access', 'export-token', 'EXPORT_TOKEN'],
  }[app];
  return `apiVersion: v1
kind: Secret
metadata: {name: ${name}, namespace: study}
stringData: {${key}: cloudforge-demo-only}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: ${app}, namespace: study}
spec:
  selector: {matchLabels: {app: ${app}}}
  template:
    metadata: {labels: {app: ${app}}}
    spec:
      containers:
      - name: ${app}
        image: example.invalid/coach:v1
        env:
        - name: ${variable}
          valueFrom: {secretKeyRef: {name: ${name}, key: ${key}}}
`;
}

async function setupOwner(page: Page, url: string) {
  await page.goto(url);
  await page.getByLabel('Display name', { exact: true }).fill('Coach learner');
  await page.getByLabel('Email', { exact: true }).fill('coach@cloudforge.test');
  await page.getByLabel('Password', { exact: true }).fill('Local-coach-fixture-only!');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await expect(page.getByTestId('dashboard-coach')).toBeEnabled();
}

function account(page: Page, url: string) {
  async function read(path: string) {
    const response = await page.request.get(url + '/api/v1' + path);
    expect(response.ok(), path).toBe(true);
    return response.json();
  }
  async function save(method: 'post' | 'put' | 'patch', path: string, data: object, extra: Record<string, string> = {}) {
    const session = await read('/auth/session');
    const response = await page.request[method](url + '/api/v1' + path, {
      headers: { Origin: url, 'X-CSRF-Token': session.csrf_token, ...extra }, data,
    });
    expect(response.ok(), path + ' ' + await response.text()).toBe(true);
    return response.json();
  }
  return { read, save };
}

async function submitPerfectQuiz(page: Page, url: string, lessonId: string, answers: string[]) {
  const { save } = account(page, url);
  let quiz = await save('post', '/attempts', { lesson_id: lessonId }, { 'Idempotency-Key': crypto.randomUUID() });
  for (const [i, item] of quiz.questions.entries()) {
    const option = item.options.find((o: {text: string}) => o.text === answers[i]);
    quiz = await save('put', `/attempts/${quiz.id}/responses/${item.id}`, { option_id: option.id, revision: quiz.revision });
  }
  const result = await save('post', '/attempts/' + quiz.id + '/submit', {});
  expect(result.score).toBe(5);
  return result;
}

async function passNetworkQuiz(page: Page, url: string) {
  return submitPerfectQuiz(page, url, networkLesson, [
    'Enforcement still needs a compatible network implementation and verification',
    'Their ingress',
    'Matching Pods in the policy namespace',
    'Their permitted traffic is combined, allowing A or B when other required controls permit',
    'The connection remains blocked by the source egress restriction',
  ]);
}

async function saveNetworkMiss(page: Page, url: string) {
  const { read, save } = account(page, url);
  const path = '/exercises/' + networkExercise;
  const { draft: current } = await read(path);
  const draft = await save('put', path + '/draft', { exercise_revision: 1, revision: current?.revision ?? 0, manifest: broadPolicy });
  const miss = await save('post', path + '/check', { exercise_revision: 1, draft_revision: draft.revision });
  expect(miss).toMatchObject({ label: 'manifest checked', score: 4, total: 5 });
  expect(miss.feedback.filter((finding: {passed: boolean}) => !finding.passed)).toMatchObject([{ id: 'sources' }]);
  const edited = broadPolicy + '# My saved edit since the failed check.\n';
  await save('put', path + '/draft', { exercise_revision: 1, revision: draft.revision, manifest: edited });
  return { miss, edited };
}

async function saveServiceCheck(page: Page, url: string, diagnosis: 'port' | 'selector', tier: 'api' | 'worker') {
  const { read, save } = account(page, url);
  const path = '/exercises/' + serviceCase;
  const { draft, case: incident } = await read(path);
  const yaml = incident.starter_manifest.replace('tier: backend', 'tier: ' + tier);
  const saved = await save('put', path + '/draft', {
    manifest: yaml, diagnosis, exercise_revision: 1, revision: draft?.revision ?? 0,
  });
  const result = await save('post', path + '/check', { exercise_revision: 1, draft_revision: saved.revision });
  expect(result).toMatchObject({ exercise_id: serviceCase, manifest: yaml,
    score: diagnosis === 'selector' && tier === 'api' ? 4 : 3, total: 4, case: { diagnosis } });
  return { draft: saved, result };
}

async function openMapCoach(page: Page, scope: 'workloads-02' | 'networking-02' | 'troubleshooting-05') {
  await page.getByRole('button', { name: 'Objective map', exact: true }).click();
  await page.getByTestId('objective-coach-' + scope).click();
}

async function seedDisagreement(page: Page, url: string) {
  const { read, save } = account(page, url);
  const answers = [
    'A ConfigMap for the log level and a Secret for the token',
    'name APP_LOG_LEVEL with configMapKeyRef name app-settings and key LOG_LEVEL',
    'Provision the intended Secret and key in study',
    'Move the APP_TOKEN env entry from metrics to api',
    'Change secretKeyRef.key to api-token',
  ];
  const quiz = await submitPerfectQuiz(page, url, lesson, answers);
  const date = new Date().toISOString().slice(0, 10);
  const { plan } = await save('put', '/study-plan', { weekly_minutes: 90, start_date: date, revision: null });
  await save('post', '/study-plan/reviews', { scheduled_date: date, revision: plan.revision, attempt_id: quiz.id });
  const path = '/exercises/' + original;
  const wrong = manifest('api').replace('key: api-token', 'key: API_TOKEN');
  const draft = await save('put', path + '/draft', { exercise_revision: 1, revision: 0, manifest: wrong });
  const checked = await save('post', path + '/check', { exercise_revision: 1, draft_revision: draft.revision });
  expect(checked.score).toBe(5);
  const edited = wrong + '# my subsequent edit before coaching\n';
  await save('put', path + '/draft', { exercise_revision: 1, revision: draft.revision, manifest: edited });
  return { edited, checked, plan: await read('/study-plan'), history: await read('/practice-history') };
}

async function checkYAML(page: Page, id: string, yaml: string, score = 6, total = 6) {
  await page.getByRole('textbox', { name: 'YAML manifest', exact: true }).fill(yaml);
  const checked = page.waitForResponse(r => r.url().endsWith('/exercises/' + id + '/check') && r.request().method() === 'POST');
  await page.getByRole('button', { name: 'Check manifest', exact: true }).click();
  const response = await checked;
  expect(response.ok()).toBe(true);
  const result = await response.json();
  expect(result).toMatchObject({ score, total, manifest: yaml, label: 'manifest checked' });
  await expect(page.getByTestId('exercise-result')).toBeVisible();
  return result;
}

async function seedRepairedOwner(page: Page, url: string) {
  const before = await seedDisagreement(page, url);
  const { read, save } = account(page, url);
  const { session } = await save('post', '/coach/start', {});
  await save('post', '/coach/session', { session_id: session.id, revision: session.revision, command: 'hint' });

  async function savePassingManifest(id: string, yaml: string) {
    const path = '/exercises/' + id;
    const { draft } = await read(path);
    const next = await save('put', path + '/draft', {
      exercise_revision: 1, revision: draft?.revision ?? 0, manifest: yaml,
    });
    const checked = await save('post', path + '/check', { exercise_revision: 1, draft_revision: next.revision });
    expect(checked.score).toBe(6);
    return checked;
  }
  const repaired = await savePassingManifest(original, manifest('api'));
  const immediate = await savePassingManifest(variation, manifest('worker'));
  return { before, repaired, immediate };
}

function daysAfter(date: string, days: number) {
  const next = new Date(date + 'T12:00:00Z');
  next.setUTCDate(next.getUTCDate() + days);
  return next.toISOString().slice(0, 10);
}

// All lesson and quiz-review entries retain their original state. The extra
// review dates affect only the remaining minutes and weekly budget warnings.
function expectPlanWithReservations(actual: StudyPlan, original: StudyPlan, dates: string[]) {
  const weeks = new Map<number, number>();
  function count(date: string, minutes: number) {
    const week = Math.floor((Date.parse(date) - Date.parse(original.start_date)) / (7 * 86_400_000));
    weeks.set(week, (weeks.get(week) ?? 0) + minutes);
  }
  for (const entry of original.entries) {
    if (!entry.skipped && !entry.completed) count(entry.scheduled_date, entry.estimated_minutes);
  }
  for (const date of dates) count(date, 15);
  const warnings = original.warnings.filter(text => !text.startsWith('Week starting '));
  for (const [week, minutes] of weeks) {
    if (minutes > original.weekly_minutes) {
      const start = daysAfter(original.start_date, week * 7);
      warnings.push(`Week starting ${start} has ${minutes} minutes of remaining work, above your ${original.weekly_minutes}-minute budget.`);
    }
  }
  expect({ ...actual, warnings: [...actual.warnings].sort() }).toEqual({
    ...original, remaining_minutes: original.remaining_minutes + 15 * dates.length, warnings: warnings.sort(),
  });
}

async function signInSavedOwner(page: Page) {
  await page.getByLabel('Email', { exact: true }).fill('coach@cloudforge.test');
  await page.getByLabel('Password', { exact: true }).fill('Local-coach-fixture-only!');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
}

async function signInAfterTimeAdvance(page: Page, url: string) {
  await page.goto(url);
  await signInSavedOwner(page);
  await expect(page.getByTestId('dashboard-coach')).toBeEnabled();
}

async function seedReviewQueue(page: Page, url: string, offsets: Array<number | 'skip'>) {
  const { read, save } = account(page, url);
  const before = await seedDisagreement(page, url);
  const path = '/exercises/' + original;
  async function check(yaml: string) {
    const workspace = await read(path);
    const draft = await save('put', path + '/draft', { exercise_revision: 1, revision: workspace.draft.revision, manifest: yaml });
    return save('post', path + '/check', { exercise_revision: 1, draft_revision: draft.revision });
  }
  const reviews: Array<{ id: string; exercise_id: string; scheduled_date: string | null }> = [];
  for (const [index, offset] of offsets.entries()) {
    if (index > 0) {
      expect((await check(manifest('api').replace('key: api-token', 'key: old-key') + '# repair ' + index)).score).toBe(5);
    }
    const { session } = await save('post', '/coach/start', {});
    expect(session.action).toBe('repair');
    await save('post', '/coach/session', { session_id: session.id, revision: session.revision, command: 'hint' });
    const repaired = await check(manifest('api') + '# repaired ' + index);
    expect(repaired.score).toBe(6);
    const route = '/coach/followups/' + repaired.id;
    const offer = await read(route);
    const choice = offset === 'skip'
      ? { command: 'skip' }
      : { command: 'accept', scheduled_date: daysAfter(offer.suggested_date, offset - 3) };
    reviews.push(await save('post', route, { ...choice, revision: offer.revision }));
  }
  return { before, reviews, originalWorkspace: await read(path) };
}

async function seedPolicyRepair(page: Page, url: string, hinted: boolean) {
  const { save, read } = account(page, url);
  const { miss } = await saveNetworkMiss(page, url);
  const { session } = await save('post', '/coach/start', { scope: 'networking-02' });
  expect(session).toMatchObject({ action: 'repair', target_id: networkExercise });
  if (hinted) {
    await save('post', '/coach/session', { session_id: session.id, revision: session.revision, command: 'hint' });
  }
  const path = '/exercises/' + networkExercise;
  const { draft } = await read(path);
  const saved = await save('put', path + '/draft', { revision: draft.revision, exercise_revision: 1, manifest: validPolicy });
  const repair = await save('post', path + '/check', { draft_revision: saved.revision, exercise_revision: 1 });
  expect(repair).toMatchObject({ score: 5, total: 5, label: 'manifest checked' });
  const offer = await read('/coach/followups/' + repair.id);
  expect(offer).toMatchObject({ id: repair.id, status: 'offered', objective_id: 'networking-02' });
  expect(offer.reason).toMatch(/source|peer/i);
  expect(offer.reason).toMatch(hinted ? /with (?:a |the )?coach hint|after .*hint/i : /without .*hint|no .*hint/i);
  return { miss, repair, offer };
}

async function acceptVisibleOffer(page: Page, review: { id: string; suggested_date: string }, date = review.suggested_date) {
  const offer = page.getByTestId('followup-offer');
  await expect(offer).toHaveCount(1);
  await offer.getByTestId('followup-date').fill(date);
  const accepted = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith('/followups/' + review.id));
  await offer.getByTestId('followup-accept').click();
  expect((await accepted).ok()).toBe(true);
  await expect(offer).toHaveCount(0);
}

async function capture(page: Page, name: string) {
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await mkdir('work', { recursive: true });
  await page.screenshot({ path: `work/coach-${name}.png`, animations: 'disabled' });
}

const checkpointPath = '/checkpoints/outage';

async function checkOutage(page: Page, runUrl: string, outcome: string, dimensions: boolean[], reviewId?: string) {
  const checking = page.waitForResponse(r => r.url() === runUrl + '/check' && r.request().method() === 'POST');
  await page.getByTestId('checkpoint-check').click();
  const response = await checking;
  expect(response.ok(), await response.text()).toBe(true);
  const result = await response.json();
  expect(result).toMatchObject({ outcome, label: 'manifest checked', total: 3,
    score: dimensions.filter(Boolean).length, case_revision: 1, grader_revision: reviewId ? 2 : 1 });
  for (const [index, id] of ['diagnosis', 'evidence', 'repair'].entries()) {
    expect(result.feedback.find((f: {id: string}) => f.id === id)?.passed, id).toBe(dimensions[index]);
    await expect(page.getByTestId('checkpoint-feedback-' + id)).toBeVisible();
  }
  await expect(page.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', outcome);
  const route = reviewId ? '#coach-review/' + reviewId : '#checkpoint/' + result.run_id;
  await expect(page).toHaveURL(new RegExp(route + '/result/' + result.id + '$'));
  return result;
}

async function chooseOutage(page: Page, resource: 'service' | 'policy', wrongDiagnosis = false) {
  const id = resource === 'service' ? 'endpointslice' : 'policy';
  await page.getByTestId('checkpoint-inspect-' + id).click();
  await expect(page.getByTestId('checkpoint-snapshot-' + id)).toBeVisible();
  await page.getByTestId('checkpoint-diagnosis').selectOption(wrongDiagnosis ? 'service' : resource);
  await page.getByTestId('checkpoint-observation').selectOption(resource === 'policy' && !wrongDiagnosis ? 'ingress' : 'endpoints');
  await page.getByTestId('checkpoint-resource').selectOption(resource);
}

function checkpointRepair(starter: string, resource: 'service' | 'policy', alternate: boolean) {
  const repaired = resource === 'service'
    ? starter.replace('app: worker', alternate ? 'unit: http' : 'app: api')
    : starter.replace(/matchLabels:\n( +)role: collector/, alternate
      ? 'matchExpressions:\n$1- {key: role, operator: In, values: [reporter]}' : 'matchLabels:\n$1role: reporter');
  expect(repaired).not.toEqual(starter);
  return repaired;
}

function delayedOutageRepair(starter: string, resource: 'service' | 'policy', alternate: boolean) {
  const valid = resource === 'service'
    ? starter.replace('component: ledger-v1', alternate ? 'plane: request' : 'component: ledger-api')
    : starter.replace('client: exports', 'client: reports');
  expect(valid).not.toBe(starter);
  return valid;
}

async function seedOutageRepair(page: Page, url: string, resource: 'service' | 'policy', previousRun: string | null, hinted: boolean) {
  const { save } = account(page, url);
  const run = await save('post', checkpointPath + '/start', { after_run_id: previousRun });
  const path = checkpointPath + '/' + run.id;
  const snapshot = resource === 'service' ? 'endpointslice' : 'policy';
  const inspected = await save('post', path + '/inspect', { snapshot_id: snapshot });
  const draft = await save('put', path + '/draft', {
    ...inspected.draft, resource, manifest: run.starters[resource], diagnosis: resource,
    observation: resource === 'service' ? 'endpoints' : 'ingress',
  });
  const miss = await save('post', path + '/check', { draft_revision: draft.draft.revision });
  expect(miss).toMatchObject({ score: 2, outcome: 'miss' });
  const workspace = hinted ? await save('post', path + '/hint', { result_id: miss.id }) : draft;
  const fixed = await save('put', path + '/draft', {
    ...workspace.draft, manifest: checkpointRepair(run.starters[resource], resource, false),
  });
  const repair = await save('post', path + '/check', { draft_revision: fixed.draft.revision });
  expect(repair).toMatchObject({ score: 3, run_id: run.id, outcome: hinted ? 'hinted_repair' : 'unassisted_repair' });
  return { run, miss, repair };
}

// The terminal observation writer is restricted to this test's disposable database.
async function gradedPractical(page: Page, app: {url: string; databasePath: string},
  misses: PracticalRequirement[], previous?: string, assisted = false) {
  const { read, save } = account(page, app.url);
  const runs = '/live-lab/runs';
  const attempt = await save('post', runs, { lab_type: 'practical', previous_run_id: previous });
  seedPracticalObservations(app.databasePath, attempt.id, ['preflight', 'setup']);
  if (assisted) await save('post', runs + '/' + attempt.id + '/hint', {});
  seedPracticalObservations(app.databasePath, attempt.id, ['submit', 'cleanup'], misses);
  const saved = await read(runs + '/' + attempt.id);
  const result = saved.practical.result;
  expect(result.score).toBe(3 - misses.length);
  const hash = '#live-practical/' + attempt.id + '/' + result.event_id;
  return { id: attempt.id, result, hash, url: app.url + '/' + hash };
}

const practicalCoach = (page: Page) => page.getByRole('region', { name: 'Practical coaching' });

async function coachFromResult(page: Page, url: string) {
  await page.goto(url);
  await page.getByRole('button', { name: 'Coach me from my live practical', exact: true }).click();
  await expect(page).toHaveURL(url + '/coach');
  await expect(practicalCoach(page)).toBeVisible();
}

for (const device of ['desktop', 'mobile'] as const) {
  test.describe(`${device} coaching`, () => {
    test.use(device === 'mobile'
      ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('linked storage practice keeps Harbor’s grade while the learner verifies readback, cleans up and chooses a timed retry', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      test.setTimeout(90_000);
      const { url, databasePath } = coachApp;
      await setupOwner(page, url);
      const { read, save } = account(page, url);
      const runs = '/live-lab/runs';
      const harbor = await gradedPractical(page, coachApp, ['volume'], undefined, true);
      const source = await read(runs + '/' + harbor.id);
      const path = runs + '/' + harbor.id + '/results/' + harbor.result.event_id + '/storage-practice';
      const bookmark = harbor.url + '/storage-practice';
      await coachFromResult(page, harbor.url);
      const card = practicalCoach(page);
      const start = card.getByRole('button', { name: 'Practice this storage miss, then retry', exact: true });
      await expect(card).toContainText(/emptyDir/);
      await expect(card).toContainText(/hint requested/i);
      await start.click();
      await expect(page).toHaveURL(bookmark);
      const practice = page.getByRole('region', { name: 'Linked storage practice', exact: true });
      expect((await read(runs + '?lab_type=storage-03')).runs).toHaveLength(0);
      expect(await read(path)).toMatchObject({ state: 'available', storage_run_id: null,
        source: { run_id: harbor.id, event_id: harbor.result.event_id, score: 2, assisted: true } });
      await practice.getByRole('button', { name: 'Link and start storage practice', exact: true }).click();
      await expect(page).toHaveURL(/#storage-lab\/[a-f0-9-]+$/);
      const runUrl = page.url(), storageId = runUrl.split('/').at(-1)!;
      const linked = await read(path);
      expect(linked).toMatchObject({ state: 'resume', storage_run_id: storageId, replacement_event_id: null });
      expect(await save('post', path, { expected_storage_run_id: null })).toEqual(linked);
      expect((await read(runs + '?lab_type=storage-03')).runs).toHaveLength(1);

      seedStorageObservations(databasePath, storageId, ['preflight', 'write', 'missing_backing']);
      await coachApp.restartApp();
      await page.reload();
      await expect(page).toHaveURL(runUrl);
      await expect(page.getByLabel('Current lab step')).toContainText(storageId + ' replace');
      const returnToSource = page.getByRole('link', { name: 'Return to linked storage practice', exact: true });
      await expect(returnToSource).toHaveAttribute('href', harbor.hash + '/storage-practice');
      await expect(page.getByRole('link', { name: 'Open source practical result', exact: true })).toHaveAttribute('href', harbor.hash);
      await returnToSource.click();
      await expect(page).toHaveURL(bookmark);
      await practice.getByText('Resume linked storage practice', { exact: true }).click();
      await expect(page).toHaveURL(runUrl);

      seedStorageObservations(databasePath, storageId, ['replace']);
      await returnToSource.click();
      const pending = await read(path);
      expect(pending).toMatchObject({ state: 'cleanup', storage_run_id: storageId, cleanup_event_id: null });
      await practice.getByText('Finish storage cleanup', { exact: true }).click();
      await expect(page).toHaveURL(runUrl);
      await expect(page.getByLabel('Current lab step')).toContainText(storageId + ' cleanup');
      seedStorageObservations(databasePath, storageId, ['cleanup']);
      await coachApp.restartApp();
      await page.goto(bookmark);
      await page.getByRole('button', { name: 'Sign out', exact: true }).click();
      await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
      await page.goto(bookmark);
      await signInSavedOwner(page);
      await expect(practice).toBeVisible();
      await expect(page).toHaveURL(bookmark);
      const completed = await read(path);
      const storage = await read(runs + '/' + storageId);
      expect(storage.status).toBe('passed');
      const replacement = storage.events.find((e: {stage: string; status: string}) => e.stage === 'replace' && e.status === 'verified');
      const cleanup = storage.events.at(-1);
      expect(completed).toMatchObject({ state: 'complete', replacement_event_id: replacement.id,
        cleanup_event_id: cleanup.id, storage_run_id: storageId, resolving_result: null });
      expect(cleanup.fields).toMatchObject({ owned_objects_remaining: 0, backing_disposition: 'removed' });
      const markerUrl = runUrl + '/' + replacement.id;
      await practice.getByRole('link', { name: 'Review verified marker readback' }).click();
      await expect(page).toHaveURL(markerUrl);
      await expect(page.getByRole('article', { name: 'Saved lab record' })).toContainText(replacement.fields.marker);
      await returnToSource.click();
      await practice.getByRole('link', { name: 'Review cleanup evidence' }).click();
      await expect(page).toHaveURL(runUrl + '/' + cleanup.id);
      await expect(page.getByRole('article', { name: 'Saved lab record' })).toContainText('removed');
      await returnToSource.click();
      expect(await read(runs + '/' + harbor.id)).toEqual(source);
      expect((await read(runs + '?lab_type=practical')).runs).toHaveLength(1);

      await practice.getByRole('button', { name: 'View timed practical attempts' }).click();
      await expect(page).toHaveURL(url + '/#live-practical');
      expect((await read(runs + '?lab_type=practical')).runs).toHaveLength(1);
      await page.getByRole('button', { name: 'Start another practical' }).click();
      await expect(page).toHaveURL(/#live-practical\/[a-f0-9-]+$/);
      const retryUrl = page.url(), retryId = retryUrl.split('/').at(-1)!;
      const retry = await read(runs + '/' + retryId);
      expect(retry.practical).toMatchObject({ variant: 'orchard', result: null, assisted: false, deadline_at: null });
      seedPracticalObservations(databasePath, retryId, ['preflight', 'setup', 'submit', 'cleanup']);
      const outcome = (await read(runs + '/' + retryId)).practical.result;
      expect(outcome).toMatchObject({ outcome: 'retry_pass', score: 3 });
      await coachApp.restartApp();
      await page.goto(bookmark);
      const resolved = await read(path);
      expect(resolved).toMatchObject({ state: 'resolved', storage_run_id: storageId,
        replacement_event_id: replacement.id, resolving_result: { run_id: retryId, event_id: outcome.event_id } });
      const resolvingHash = '#live-practical/' + retryId + '/' + outcome.event_id;
      await practice.locator('a[href="' + resolvingHash + '"]').first().click();
      await expect(page).toHaveURL(retryUrl + '/' + outcome.event_id);
      await expect(page.getByRole('region', { name: 'Practical assessment result' })).toContainText('Retry pass');
      await page.goto(bookmark);
      await practice.locator('a[href="' + harbor.hash + '"]').first().click();
      await expect(page.getByRole('region', { name: 'Practical assessment result' })).toContainText('2 / 3');
      expect(await read(runs + '/' + harbor.id)).toEqual(source);
      expect(await read(runs + '/' + storageId)).toEqual(storage);
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    });

    test('linked storage practice reuses unfinished work and rechecks a stale proposal before creating a link', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      test.setTimeout(90_000);
      const { url, databasePath } = coachApp;
      await setupOwner(page, url);
      const { read, save } = account(page, url);
      const runs = '/live-lab/runs';
      const harbor = await gradedPractical(page, coachApp, ['volume']);
      const active = await save('post', runs, { lab_type: 'storage-03' });
      seedStorageObservations(databasePath, active.id, ['preflight', 'write']);
      const initial = await read(runs + '/' + active.id);
      const { offer } = await seedPolicyRepair(page, url, true);
      const due = await save('post', '/coach/followups/' + offer.id, {
        command: 'accept', scheduled_date: daysAfter(offer.suggested_date, -3), revision: offer.revision,
      });
      const { session } = await save('post', '/coach/start', { scope: 'dashboard' });
      expect(session).toMatchObject({ action: 'followup', target_id: due.id });
      const priorSession = await read(dashboardSession);
      const priorReview = await read('/coach/followups/' + due.id);
      await coachFromResult(page, harbor.url);
      const card = practicalCoach(page);
      const action = card.getByRole('button', { name: 'Practice this storage miss, then retry' });
      await action.click();
      const practice = page.getByRole('region', { name: 'Linked storage practice', exact: true });
      const link = practice.getByRole('button', { name: 'Link and resume storage practice' });
      await link.click();
      await practice.getByRole('button', { name: 'Keep my current work' }).click();
      const path = runs + '/' + harbor.id + '/results/' + harbor.result.event_id + '/storage-practice';
      expect(await read(path)).toMatchObject({ state: 'available', storage_run_id: null });
      await link.click();
      await practice.getByRole('button', { name: 'Switch activity', exact: true }).click();
      await expect(page).toHaveURL(url + '/#storage-lab/' + active.id);
      expect((await read(runs + '/' + active.id)).events).toEqual(initial.events);
      expect(await read(dashboardSession)).toEqual(priorSession);
      expect(await read('/coach/followups/' + due.id)).toEqual(priorReview);
      expect((await read(runs + '?lab_type=storage-03')).runs.map((r: {id: string}) => r.id)).toEqual([active.id]);

      // An unlinked newer miss has its own exact source even if the learner already practiced the older miss.
      seedStorageObservations(databasePath, active.id, ['replace', 'cleanup']);
      const orchard = await gradedPractical(page, coachApp, ['volume'], harbor.id);
      await coachFromResult(page, orchard.url);
      await action.click();
      const accept = practice.getByRole('button', { name: 'Link and start storage practice', exact: true });
      await expect(accept).toBeVisible();
      // One tab still shows the old coach choice, another its unaccepted practice proposal.
      const coachTab = await page.context().newPage();
      await coachTab.goto(orchard.url + '/coach');
      const oldChoice = practicalCoach(coachTab).getByRole('button', { name: 'Practice this storage miss, then retry' });
      await expect(oldChoice).toBeVisible();
      const repeat = await gradedPractical(page, coachApp, [], orchard.id);
      await oldChoice.click();
      await expect(coachTab).toHaveURL(orchard.url + '/coach');
      await expect(practicalCoach(coachTab).locator('a[href="' + repeat.hash + '"]').first()).toBeVisible();
      await coachTab.close();
      await accept.click();
      await expect(page).toHaveURL(orchard.url + '/storage-practice');
      await expect(practice.getByRole('link', { name: 'Open resolving timed result' })).toHaveAttribute('href', repeat.hash);
      expect(await read(runs + '/' + orchard.id + '/results/' + orchard.result.event_id + '/storage-practice')).toMatchObject({
        state: 'resolved', storage_run_id: null, resolving_result: { event_id: repeat.result.event_id, outcome: 'repeat_pass' },
      });
      expect((await read(runs + '?lab_type=storage-03')).runs).toHaveLength(1);
    });

    test('live practical coaching prioritizes multiple misses and requires a switch while the oldest review stays due', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      test.setTimeout(80_000);
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const { offer } = await seedPolicyRepair(page, coachApp.url, true);
      const due = await save('post', '/coach/followups/' + offer.id, {
        command: 'accept', scheduled_date: daysAfter(offer.suggested_date, -3), revision: offer.revision,
      });
      const { session } = await save('post', '/coach/start', { scope: 'dashboard' });
      expect(session).toMatchObject({ action: 'followup', target_id: due.id });
      const initialReview = await read('/coach/followups/' + due.id);
      const initialSession = await read(dashboardSession);
      const first = await gradedPractical(page, coachApp, ['volume', 'policy', 'service']);
      await coachFromResult(page, first.url);
      const card = practicalCoach(page);
      const decision = await read('/live-lab/runs/' + first.id + '/coach');
      expect(decision).toMatchObject({ state: 'recommended', requirement: 'service', activity: 'service-lab' });
      await expect(card).toContainText(decision.reason);
      const service = card.getByRole('button', { name: 'Open guided Service repair lab' });
      await service.click();
      await expect(page).toHaveURL(first.url + '/coach');
      await card.getByRole('button', { name: 'Keep my current work' }).click();
      expect(await read(dashboardSession)).toEqual(initialSession);
      const unfinishedCoach = card.getByRole('link', { name: 'Resume coach session · dashboard' });
      await expect(unfinishedCoach).toHaveAttribute('href', '?coach=' + session.id + '#coach');
      await unfinishedCoach.click();
      await expect(page).toHaveURL(coachApp.url + '/?coach=' + session.id + '#coach');
      await expect(page.getByRole('button', { name: 'Open due review' })).toBeVisible();
      await page.goto(first.url + '/coach');
      await service.click();
      await card.getByRole('button', { name: 'Switch activity', exact: true }).click();
      await expect(page).toHaveURL(coachApp.url + '/#live-lab');
      expect((await read('/live-lab/runs')).runs).toHaveLength(0);
      expect(await read(dashboardSession)).toEqual(initialSession);

      const retry = await gradedPractical(page, coachApp, ['policy'], first.id);
      await coachApp.restartApp();
      await page.goto(first.url + '/coach');
      const updated = await read('/live-lab/runs/' + first.id + '/coach');
      expect(updated).toMatchObject({ requirement: 'policy', activity: 'network-policy',
        evidence: { event_id: retry.result.event_id } });
      await expect(card).toContainText(updated.reason);
      await expect(card.locator('a[href="' + retry.hash + '"]').first()).toBeVisible();
      const exercise = await read('/exercises/' + networkExercise);
      await card.getByRole('button', { name: 'Open NetworkPolicy exercise' }).click();
      await card.getByRole('button', { name: 'Switch activity', exact: true }).click();
      await expect(page).toHaveURL(new RegExp('#exercise/' + networkExercise + '$'));
      expect(await read('/exercises/' + networkExercise)).toEqual(exercise);
      expect(await read('/coach/followups/' + due.id)).toEqual(initialReview);
      expect(await read(dashboardSession)).toEqual(initialSession);
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      await expect(page.getByRole('button', { name: 'Open due review' })).toBeVisible();
    });

    test('Plan for later keeps the chosen date, exact outage evidence and activity across restart and a newer miss', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      test.setTimeout(90_000);
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const primary = await seedOutageRepair(page, coachApp.url, 'service', null, false);
      const other = await seedOutageRepair(page, coachApp.url, 'policy', primary.run.id, false);
      const reviews = '/coach/followups/';
      const first = await read(reviews + primary.repair.id), second = await read(reviews + other.repair.id);
      const today = first.suggested_date, reserved = daysAfter(today, 1);
      for (const [review, date] of [[first, today], [second, reserved]] as const) {
        await save('post', reviews + review.id, { command: 'accept', scheduled_date: date, revision: review.revision });
      }
      await coachApp.restart(3);
      await signInAfterTimeAdvance(page, coachApp.url);
      const run = await save('post', reviews + first.id + '/checkpoint', {});
      const resource = run.case_id === 'outage-03' ? 'service' : 'policy';
      const runPath = checkpointPath + '/' + run.id;
      const inspected = await save('post', runPath + '/inspect', { snapshot_id: resource === 'service' ? 'endpointslice' : 'policy' });
      const fixed = await save('put', runPath + '/draft', {
        ...inspected.draft, diagnosis: resource, resource,
        observation: resource === 'service' ? 'endpoints' : 'ingress',
        manifest: delayedOutageRepair(run.starters[resource], resource, false),
      });
      const fresh = await save('post', runPath + '/check', { draft_revision: fixed.draft.revision });
      expect(fresh).toMatchObject({ review_id: first.id, outcome: 'first_unassisted', score: 3 });
      // Anchor this seven-day week at today. Only its first two dates are occupied:
      // one manually scheduled lesson and tomorrow's already accepted outage review.
      const { plan } = await save('put', '/study-plan', { start_date: daysAfter(today, -98), weekly_minutes: 90, revision: null });
      const unchangedPlan = await save('patch', '/study-plan/entries/' + plan.entries[0].id, {
        revision: plan.revision, scheduled_date: today, skipped: false,
      });
      await page.reload();
      await page.getByTestId('dashboard-coach').click();
      await expect(page.getByTestId('coach-objective')).toHaveAttribute('data-objective', 'workloads-02');
      const session = (await read(dashboardSession)).session;
      expect(session.evidence[0].result_id).toBe(fresh.id);
      const propose = page.getByTestId('coach-plan-later'), accept = page.getByTestId('coach-block-accept');
      await propose.click();
      const date = page.getByTestId('coach-block-date');
      await expect(date).toHaveValue(daysAfter(today, 2));
      await expect(page.getByTestId('coach-block-date-reason')).toContainText(/minute/i);
      await page.getByTestId('coach-block-skip').click();
      expect((await read('/coach/blocks')).blocks).toEqual([]);
      await propose.click();
      const chosen = daysAfter(today, 3);
      await date.selectOption(chosen);
      const accepting = page.waitForResponse(r => r.url().endsWith('/coach/blocks') && r.request().method() === 'POST');
      await accept.click();
      const accepted = await accepting;
      expect(accepted.ok()).toBe(true);
      const block = await accepted.json();
      expect(block).toMatchObject({ scheduled_date: chosen, activity: {
        objective_id: 'workloads-02', action: 'diagnostic', target_id: lesson, reason: session.reason,
      } });
      expect(block.activity.evidence[0].result_id).toBe(fresh.id);
      const replay = await save('post', '/coach/blocks', accepted.request().postDataJSON());
      expect(replay.id).toBe(block.id);
      expect((await read('/coach/blocks')).blocks.map((item: { id: string }) => item.id)).toEqual([block.id]);

      const savedReason = page.getByTestId('coach-block-reason'), launch = page.getByTestId('coach-block-action');
      const back = page.getByTestId('coach-block-return'), switchActivity = page.getByTestId('coach-block-switch');
      await expect(page).toHaveURL(new RegExp('#coach-block/' + block.id + '$'));
      const bookmark = page.url();
      await expect(savedReason).toHaveText(session.reason);
      await launch.click();
      await expect(page).toHaveURL(new RegExp('#practice/' + lesson + '$'));
      const begin = page.waitForResponse(r => r.url().endsWith('/coach/blocks/' + block.id + '/attempt') && r.request().method() === 'POST');
      await page.getByRole('button', {name: 'Start practice', exact: true}).click();
      const attempt = await (await begin).json();
      const question = attempt.questions[0], option = question.options[0];
      const saving = page.waitForResponse(r => r.url().endsWith('/responses/' + question.id) && r.request().method() === 'PUT');
      await page.getByRole('radio', {name: option.text, exact: true}).check();
      expect((await saving).ok()).toBe(true);
      await back.click();
      await page.getByRole('button', {name: 'Dashboard', exact: true}).click();
      const dashboard = page.getByTestId('dashboard-coach-block-' + block.id);
      const displayedDate = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(chosen + 'T12:00:00'));
      await expect(dashboard).toContainText(displayedDate);
      await expect(page.locator('.plan-dashboard-stat strong')).toHaveText(String(unchangedPlan.plan.remaining_minutes + 15));
      await page.getByRole('button', {name: 'Study plan', exact: true}).click();
      const planBlock = page.getByTestId('plan-coach-block-' + block.id);
      await expect(planBlock).toContainText(displayedDate);
      await expect(page.locator('.plan-overview')).toContainText((unchangedPlan.plan.remaining_minutes + 15) + ' min remaining');
      await planBlock.getByTestId('coach-block-open-' + block.id).click();
      await expect(page).toHaveURL(bookmark);

      const { miss, edited } = await saveNetworkMiss(page, coachApp.url);
      await coachApp.restartApp();
      await page.reload();
      await expect(page).toHaveURL(bookmark);
      await expect(savedReason).toHaveText(session.reason);
      const archivedQuiz = page.waitForResponse(r => r.url().endsWith('/attempts/' + attempt.id) && r.request().method() === 'GET');
      await launch.click();
      const reopened = await (await archivedQuiz).json();
      expect(reopened.questions[0]).toMatchObject({ id: question.id, selected_option_id: option.id });
      await expect(page.getByRole('group', {name: attempt.questions[1].prompt, exact: true})).toBeVisible();
      await back.click();
      await expect(switchActivity).toBeVisible();
      const detail = '/coach/blocks/' + block.id;
      expect(await read(detail)).toMatchObject({ scheduled_date: chosen, activity: block.activity,
        candidate: { objective_id: 'networking-02', action: 'repair', target_id: networkExercise } });
      await page.getByTestId('coach-block-evidence-result-' + fresh.id).click();
      await expect(page).toHaveURL(new RegExp('#coach-review/' + first.id + '/result/' + fresh.id + '$'));
      await expect(page.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', 'first_unassisted');
      await back.click();
      await expect(savedReason).toHaveText(session.reason);
      await page.getByTestId('coach-block-candidate-evidence-result-' + miss.id).click();
      await expect(page).toHaveURL(new RegExp(miss.id + '$'));
      await back.click();
      await expect(switchActivity).toBeVisible();
      await switchActivity.scrollIntoViewIfNeeded();
      await capture(page, 'planned-block-switch-' + device);
      await switchActivity.click();
      await expect(savedReason).toContainText('4/5');
      expect((await read(detail)).scheduled_date).toBe(chosen);
      await launch.click();
      const editor = page.getByRole('textbox', {name: 'YAML manifest', exact: true});
      await expect(editor).toHaveValue(edited);
      await coachApp.restartApp();
      await page.reload();
      await expect(editor).toHaveValue(edited);
      await back.click();
      await page.getByTestId('coach-block-evidence-result-' + miss.id).click();
      await expect(page).toHaveURL(new RegExp(miss.id + '$'));
      expect(await read(runPath + '/results/' + fresh.id)).toEqual(fresh);
      expect((await read(reviews + second.id)).scheduled_date).toBe(reserved);
      expect((await read('/study-plan')).plan.entries).toEqual(unchangedPlan.plan.entries);
      const held = (await read(dashboardSession)).session;
      expect(held).toMatchObject({ id: session.id, action: session.action, target_id: session.target_id });

      await coachApp.restart(4);
      await signInAfterTimeAdvance(page, coachApp.url);
      await page.goto(bookmark);
      await expect(savedReason).toContainText('4/5');
      await expect(page.getByRole('button', {name: 'Open due review'})).toBeVisible();
      expect((await read(detail)).candidate).toMatchObject({ action: 'followup', target_id: second.id });
      await expect(switchActivity).toHaveCount(0);
      await page.getByRole('button', {name: 'Open due review'}).click();
      await expect(page).toHaveURL(new RegExp('#coach-review/' + second.id + '/exercise$'));
      expect((await read(detail)).scheduled_date).toBe(chosen);
      await back.click();
      await page.getByRole('button', {name: 'Mark block finished'}).click();
      await expect(page.getByTestId('coach-block-detail')).toContainText('Finished');
      await page.getByRole('button', {name: 'Study plan', exact: true}).click();
      await expect(planBlock).toContainText('Finished');
      await expect(page.locator('.plan-overview')).toContainText(unchangedPlan.plan.remaining_minutes + ' min remaining');
      await page.getByRole('button', {name: 'Dashboard', exact: true}).click();
      await expect(dashboard).toHaveCount(0);
      await expect(page.locator('.plan-dashboard-stat strong')).toHaveText(String(unchangedPlan.plan.remaining_minutes));
    });

    test('Plan for later explains a full week without booking or moving existing work', async ({ page, coachApp }) => {
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const now = new Date();
      const today = new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
      await page.getByTestId('dashboard-coach').click();
      await page.getByTestId('coach-plan-later').click();
      const preview = page.getByTestId('coach-block-suggestion');
      await expect(preview.getByRole('button', {name: 'Create a study plan'})).toBeVisible();
      await page.getByTestId('coach-block-skip').click();
      // A learner can create the budget in another tab while this coach stays open.
      const originalPlan = await save('put', '/study-plan', { start_date: today, weekly_minutes: 30, revision: null });
      const work = originalPlan.plan.entries.find((entry: {scheduled_date: string}) => entry.scheduled_date === today);
      expect(30 - work.estimated_minutes).toBeLessThan(15);
      const before = (await read(dashboardSession)).session;
      await page.getByTestId('coach-plan-later').click();
      await expect(page.getByTestId('coach-block-date-reason')).toContainText(/no|cannot|doesn.t|insufficient|full/i);
      await expect(page.getByTestId('coach-block-accept')).toHaveCount(0);
      await expect(preview.getByRole('button', {name: 'Create a study plan'})).toHaveCount(0);
      await capture(page, 'planned-block-full-week-' + device);
      expect((await read('/coach/blocks')).blocks).toEqual([]);
      expect((await read('/study-plan')).plan).toEqual(originalPlan.plan);
      const after = (await read(dashboardSession)).session;
      expect(after).toMatchObject({ id: before.id, target_id: before.target_id, reason: before.reason });
    });

    test('outage recheck evidence identifies a hinted solution without assigning independent credit', async ({ page, coachApp }) => {
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const { repair } = await seedOutageRepair(page, coachApp.url, 'service', null, false);
      const route = '/coach/followups/' + repair.id;
      const offered = await read(route);
      await save('post', route, { command: 'accept', scheduled_date: offered.suggested_date, revision: offered.revision });
      await coachApp.restart(3);
      await signInAfterTimeAdvance(page, coachApp.url);
      await page.getByTestId('dashboard-followup-' + repair.id).getByTestId('followup-open-' + repair.id).click();
      await page.getByTestId('followup-enter').click();
      await expect(page.getByTestId('checkpoint-resource')).toBeVisible();
      const { run_id: runId } = await read(route);
      const path = checkpointPath + '/' + runId;
      const run = await read(path);
      const resource = run.case_id === 'outage-03' ? 'service' : 'policy';
      await chooseOutage(page, resource);
      const runUrl = coachApp.url + '/api/v1' + path;
      await checkOutage(page, runUrl, 'miss', [true, true, false], repair.id);
      await page.getByTestId('followup-back').click();
      await page.getByTestId('followup-enter').click();
      await page.getByTestId('checkpoint-hint').click();
      await expect(page.getByTestId('checkpoint-shown-hint')).toBeVisible();
      await page.getByTestId('checkpoint-yaml').fill(delayedOutageRepair(run.starters[resource], resource, device === 'mobile'));
      const passed = await checkOutage(page, runUrl, 'hinted_repair', [true, true, true], repair.id);
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      const reason = page.getByTestId('coach-reason');
      await expect(reason).toContainText('3/3');
      await expect(reason).toContainText(/hint/i);
      const evidence = (await read(dashboardSession)).session.evidence;
      expect(evidence).toContainEqual(expect.objectContaining({
        kind: 'delayed_review', outcome: 'hinted_repair', result_id: passed.id, review_id: repair.id, run_id: run.id,
        objective_id: resource === 'service' ? 'troubleshooting-05' : 'networking-02',
      }));
      expect(evidence.some((entry: {outcome?: string}) => entry.outcome === 'first_unassisted')).toBe(false);
      const proof = page.getByTestId('coach-evidence-result-' + passed.id);
      await expect(proof).toContainText(/hinted repair/i);
      await capture(page, 'outage-recheck-hinted-evidence-' + device);
      await proof.click();
      await expect(page).toHaveURL(new RegExp('#coach-review/' + repair.id + '/result/' + passed.id + '$'));
      await expect(page.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', 'hinted_repair');

      const scopedObjective = resource === 'service' ? 'troubleshooting-05' : 'networking-02';
      await openMapCoach(page, scopedObjective);
      await expect(page.getByTestId('coach-objective')).toHaveAttribute('data-objective', scopedObjective);
      await expect(page.getByTestId('coach-evidence-result-' + passed.id)).toHaveCount(0);
      const scoped = (await read('/coach?scope=' + scopedObjective)).session;
      expect(scoped.evidence.every((entry: { objective_id: string }) => entry.objective_id === scopedObjective)).toBe(true);
    });

    test('three-day outage rechecks preserve mixed due order, both unseen causes, exact repairs and repeat credit', async ({ page, coachApp }) => {
      test.setTimeout(180_000);
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const { offer: ordinary } = await seedPolicyRepair(page, coachApp.url, false);
      const list = '/coach/followups';
      const { session: dashboard } = await save('post', '/coach/start', { scope: 'dashboard' });
      await save('post', '/coach/session', { session_id: dashboard.id, revision: dashboard.revision, command: 'redirect', target: 'lesson' });
      const sources = [];
      for (const [i, resource] of (['service', 'policy', 'service', 'policy'] as const).entries()) {
        const source = await seedOutageRepair(page, coachApp.url, resource, sources.at(-1)?.run.id ?? null, i === 1);
        sources.push(source);
        await page.goto(coachApp.url + '/#checkpoint/' + source.run.id + '/result/' + source.repair.id);
        const offer = await read(list + '/' + source.repair.id);
        const card = page.getByTestId('followup-offer');
        await expect(card).toHaveAttribute('data-review-id', offer.id);
        expect(offer).toMatchObject({ kind: 'outage', status: 'offered', source_run_id: source.run.id, source_miss_id: source.miss.id });
        expect(offer.run_id ?? null).toBeNull();
        expect(offer.suggested_date).toBe(daysAfter(new Intl.DateTimeFormat('en-CA').format(new Date()), 3));
        await expect(card.getByTestId('followup-evidence')).toContainText(offer.reason);
        expect(offer.reason).toMatch(/repair|manifest/i);
        expect(offer.reason).toMatch(i === 1 ? /with (?:a |the )?(?:requested |coach )?hint|after .*hint|requested a hint/i : /without .*hint|no .*hint/i);
        if (i === 3) {
          await card.getByTestId('followup-skip').click();
          await expect(card).toHaveCount(0);
          expect((await read(list + '/' + offer.id)).status).toBe('skipped');
          continue;
        }
        // Date order interleaves this checkpoint with an ordinary NetworkPolicy review.
        const date = daysAfter(offer.suggested_date, [1, 2, 3][i]);
        await card.getByTestId('followup-date').fill(date);
        const scheduled = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith(list + '/' + offer.id));
        await card.getByTestId('followup-accept').click();
        expect((await scheduled).ok()).toBe(true);
        const duplicate = await save('post', list + '/' + offer.id, { command: 'accept', revision: offer.revision, scheduled_date: date });
        expect(duplicate).toMatchObject({ id: offer.id, status: 'scheduled', scheduled_date: date });
        expect(duplicate.run_id ?? null).toBeNull();
        expect((await read(list)).reviews.filter((r: {id: string}) => r.id === offer.id)).toHaveLength(1);
      }
      const regularDate = daysAfter(ordinary.suggested_date, 1);
      await save('post', list + '/' + ordinary.id, { revision: ordinary.revision, command: 'accept', scheduled_date: regularDate });
      const firstId = sources[0].repair.id;
      await page.getByRole('button', { name: 'Study plan', exact: true }).click();
      const planRow = page.getByTestId('plan-followup-' + firstId);
      await expect(planRow).toBeVisible();
      await expect(planRow).not.toContainText(/selector|NetworkPolicy|ledger-front|ingress/i);
      await planRow.getByTestId('followup-open-' + firstId).click();
      await expect(page.getByTestId('followup-enter')).toHaveCount(0);
      const future = await read(list + '/' + firstId);
      expect(future.run_id ?? null).toBeNull();
      await page.getByTestId('followup-date').fill(future.suggested_date);
      const rescheduling = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith(list + '/' + firstId));
      await page.getByTestId('followup-reschedule').click();
      expect((await rescheduling).ok()).toBe(true);
      expect((await read(list + '/' + firstId)).scheduled_date).toBe(future.suggested_date);
      expect((await read(list + '/' + ordinary.id)).scheduled_date).toBe(regularDate);

      await coachApp.restart(7);
      await signInAfterTimeAdvance(page, coachApp.url);
      const entry = page.getByTestId('dashboard-followup-' + firstId);
      await expect(entry).toContainText(/outage/i);
      await expect(entry).not.toContainText(/selector|NetworkPolicy|ledger-front|ingress/i);
      await openMapCoach(page, 'networking-02');
      const scoped = (await read(networkSession)).session;
      expect(scoped.due_review.id).toBe(ordinary.id);
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'lesson');
      expect((await read(dashboardSession)).session.due_review.id).toBe(firstId);
      await page.getByTestId('coach-switch-review').click();
      await expect(action).toHaveAttribute('data-action', 'followup');

      const assignments: string[] = [];
      const delayedProofs: Array<{ result_id: string; run_id: string; review_id: string; objective_id: string; outcome: string }> = [];
      for (const [i, source] of sources.slice(0, 3).entries()) {
        const reviewId = source.repair.id, reviewPath = list + '/' + reviewId;
        if (i > 0) {
          // End the previous coach session so the dashboard selects the oldest eligible review.
          const previous = (await read(dashboardSession)).session;
          await save('post', '/coach/session', { command: 'end', session_id: previous.id, revision: previous.revision });
          await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
          await page.getByTestId('dashboard-coach').click();
          await expect(action).toHaveAttribute('data-action', 'followup');
          if (i === 1) {
            expect((await read(dashboardSession)).session.target_id).toBe(ordinary.id);
            const later = daysAfter(ordinary.suggested_date, 10);
            await page.getByTestId('coach-reschedule').click();
            const change = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith(list + '/' + ordinary.id));
            await page.getByTestId('followup-date').fill(later);
            await page.getByTestId('followup-reschedule').click();
            expect((await change).ok()).toBe(true);
            await page.getByTestId('coach-return').click();
            expect((await read(list + '/' + ordinary.id)).scheduled_date).toBe(later);
          }
        }
        await expect(action).toHaveAttribute('data-action', 'followup');
        expect((await read(dashboardSession)).session.target_id).toBe(reviewId);
        await action.click();
        await expect(page.getByTestId('checkpoint-resource')).toBeVisible();
        const editorUrl = page.url();
        expect(editorUrl).toContain('#coach-review/' + reviewId + '/exercise');
        const { run_id: runId } = await read(reviewPath);
        const path = checkpointPath + '/' + runId;
        const run = await read(path);
        assignments.push(run.case_id);
        expect(['outage-03', 'outage-04']).toContain(run.case_id);
        const resource = run.case_id === 'outage-03' ? 'service' : 'policy';
        expect(run.ticket).toBe('A reporting client cannot reach an API through its Service.');
        expect(run).toMatchObject({ inspected: [], hints: [], results: [], case_revision: 1, grader_revision: 2 });
        await chooseOutage(page, resource);
        const editor = page.getByTestId('checkpoint-yaml');
        const valid = delayedOutageRepair(run.starters[resource], resource, device === 'mobile');
        let missed;
        const runUrl = coachApp.url + '/api/v1' + path;
        if (i === 1) {
          missed = await checkOutage(page, runUrl, 'miss', [true, true, false], reviewId);
          await page.getByTestId('coach-return').click();
          const proof = page.getByTestId('coach-evidence-result-' + missed.id);
          await expect(proof).toContainText(/outage recheck/i);
          await proof.click();
          await expect(page).toHaveURL(new RegExp('#coach-review/' + reviewId + '/result/' + missed.id + '$'));
          await expect(page.getByTestId('checkpoint-feedback-repair')).toContainText('Needs attention');
          await page.getByTestId('followup-back').click();
          await page.getByTestId('followup-enter').click();
          await expect(editor).toHaveValue(run.starters[resource]);
          await page.getByTestId('checkpoint-hint').click();
          await expect(page.getByTestId('checkpoint-shown-hint')).toBeVisible();
        }
        const yaml = valid + '# Saved delayed response.\n';
        await editor.fill(yaml);
        const saving = page.waitForResponse(r => r.request().method() === 'PUT' && r.url() === runUrl + '/draft');
        await page.getByTestId('checkpoint-save').click();
        expect((await saving).ok()).toBe(true);
        await coachApp.restart();
        await page.reload();
        await expect(page).toHaveURL(editorUrl);
        await expect(editor).toHaveValue(yaml);
        if (missed) {
          await expect(page.getByTestId('checkpoint-shown-hint')).toBeVisible();
          expect(await read(path + '/results/' + missed.id)).toEqual(missed);
        }
        expect((await read(reviewPath)).run_id).toBe(runId);
        const outcome = ['first_unassisted', 'hinted_repair', 'practice_pass'][i];
        const passed = await checkOutage(page, runUrl, outcome, [true, true, true], reviewId);
        delayedProofs.push({
          result_id: passed.id, run_id: runId, review_id: reviewId,
          objective_id: resource === 'service' ? 'troubleshooting-05' : 'networking-02', outcome,
        });
        expect(passed.hints.map((h: {result_id:string}) => h.result_id)).toEqual(missed ? [missed.id] : []);
        expect(await read(reviewPath)).toMatchObject({ run_id: runId, status: 'completed', first_result_id: missed?.id ?? passed.id, last_result_id: passed.id, outcome });
        const resultUrl = page.url();
        await coachApp.restart();
        await page.reload();
        await expect(page).toHaveURL(resultUrl);
        await expect(page.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', outcome);
        expect(await read(path + '/results/' + passed.id)).toEqual(passed);
        if (i < 2) await capture(page, 'outage-recheck-' + outcome + '-' + device);
        await page.getByTestId('followup-back').click();
        await expect(page.getByTestId('followup-detail')).toBeVisible();
        const detailUrl = page.url();
        for (const [which, archived] of [['miss', source.miss], ['repair', source.repair]] as const) {
          await page.getByTestId('followup-source-' + which).click();
          await expect(page.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', archived.outcome);
          expect(await read(checkpointPath + '/' + source.run.id + '/results/' + archived.id)).toEqual(archived);
          await page.goto(detailUrl);
        }
      }
      expect(new Set(assignments.slice(0, 2))).toEqual(new Set(['outage-03', 'outage-04']));
      expect(assignments[2]).toBe(assignments[0]);
      expect((await read(checkpointPath)).runs.map((r: {id:string}) => r.id).sort()).toEqual(sources.map(s => s.run.id).sort());
      expect((await read(list)).reviews.filter((r: {kind:string}) => r.kind === 'outage')).toHaveLength(4);

      const previous = (await read(dashboardSession)).session;
      await save('post', '/coach/session', { command: 'end', session_id: previous.id, revision: previous.revision });
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      const objective = page.getByTestId('coach-objective'), reason = page.getByTestId('coach-reason');
      await expect(objective).toHaveAttribute('data-objective', 'workloads-02');
      await expect(reason).toContainText(/repeat practice pass/i);
      await expect(reason).toContainText(/earlier fresh first pass/i);
      await expect(reason).toContainText('3/3');
      const decision = (await read(dashboardSession)).session;
      const [fresh, , repeat] = delayedProofs;
      await capture(page, 'outage-recheck-repeat-evidence-' + device);
      for (const proof of [repeat, fresh]) {
        expect(decision.evidence).toContainEqual(expect.objectContaining({
          ...proof, kind: 'delayed_review', score: 3, total: 3,
        }));
        const link = page.getByTestId('coach-evidence-result-' + proof.result_id);
        await expect(link).toContainText(/outage recheck/i);
        await expect(link).toContainText(proof === fresh ? /first unassisted/i : /repeat practice/i);
        await link.click();
        await expect(page).toHaveURL(new RegExp('#coach-review/' + proof.review_id + '/result/' + proof.result_id + '$'));
        if (proof === repeat) {
          await coachApp.restart();
          await page.reload();
        }
        await expect(page.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', proof.outcome);
        await page.getByTestId('coach-return').click();
        await expect(reason).toHaveText(decision.reason);
        expect((await read(dashboardSession)).session).toMatchObject({
          id: decision.id, target_id: decision.target_id, evidence: decision.evidence,
        });
      }

      const { miss, edited } = await saveNetworkMiss(page, coachApp.url);
      await page.reload();
      await expect(reason).toHaveText(decision.reason);
      await expect(page.getByTestId('coach-candidate-evidence-result-' + miss.id)).toBeVisible();
      await page.getByTestId('coach-switch-activity').click();
      await expect(action).toHaveAttribute('data-action', 'repair');
      await expect(objective).toHaveAttribute('data-objective', 'networking-02');
      await expect(reason).toContainText('4/5');
      await page.getByTestId('coach-evidence-result-' + miss.id).click();
      await expect(page).toHaveURL(new RegExp(miss.id + '$'));
      await page.getByTestId('coach-return').click();
      await action.click();
      await expect(page.getByRole('textbox', {name: 'YAML manifest', exact: true})).toHaveValue(edited);
    });

    test('checkpoint assigns both unseen incidents then records independent and repeat solutions', async ({ page, coachApp }) => {
      test.setTimeout(90_000);
      await setupOwner(page, coachApp.url);
      const { read } = account(page, coachApp.url);
      await page.getByTestId('dashboard-checkpoint').click();
      const runIds = new Set<string>();
      let ticket;
      for (const [index, resource] of (['service', 'policy', 'service'] as const).entries()) {
        const editor = page.getByTestId('checkpoint-yaml');
        await expect(page.getByTestId('checkpoint-resource')).toBeVisible();
        const runId = page.url().split('#checkpoint/')[1];
        expect(runId).toMatch(/^[a-z0-9-]+$/);
        expect(runIds.has(runId)).toBe(false);
        runIds.add(runId);
        const path = checkpointPath + '/' + runId;
        const workspace = await read(path);
        expect(workspace).toMatchObject({ case_id: resource === 'service' ? 'outage-01' : 'outage-02',
          title: 'Diagnose the outage', inspected: [], hints: [], results: [],
          draft: { resource: null, diagnosis: null, observation: null } });
        expect(workspace).not.toHaveProperty('answer');
        const publicContent = [workspace.ticket, workspace.instructions, workspace.diagnoses, workspace.observations];
        if (ticket) expect(publicContent).toEqual(ticket);
        else ticket = publicContent;
        await chooseOutage(page, resource);
        await editor.fill(checkpointRepair(workspace.starters[resource], resource, device === 'mobile'));
        const result = await checkOutage(page, coachApp.url + '/api/v1' + path,
          index < 2 ? 'first_unassisted' : 'practice_pass', [true, true, true]);
        expect(result.hints).toEqual([]);
        if (index === 1) {
          await coachApp.restart(); await page.reload();
          await expect(page.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', 'first_unassisted');
          expect(await read(path + '/results/' + result.id)).toEqual(result);
          await capture(page, 'outage-independent-' + device);
        }
        if (resource === 'service') {
          const resultUrl = page.url();
          await openMapCoach(page, 'troubleshooting-05');
          const evidence = page.getByTestId('coach-evidence-result-' + result.id);
          await expect(evidence).toContainText(index === 0 ? /first unassisted/i : /repeat practice/i);
          await evidence.click();
          await expect(page).toHaveURL(new RegExp('#checkpoint/' + runId + '/result/' + result.id + '$'));
          await expect(page.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', result.outcome);
          await page.getByTestId('coach-return').click();
          await page.getByTestId('coach-end').click();
          await expect(page.getByTestId('coach-start')).toBeVisible();
          await page.goto(resultUrl);
        }
        if (index < 2) await page.getByTestId('checkpoint-next').click();
      }
    });

    test('checkpoint saves the exact Service and policy repair paths without interrupting the coach', async ({ page, coachApp }) => {
      test.setTimeout(120_000);
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const { offer } = await seedPolicyRepair(page, coachApp.url, false);
      const { session: initial } = await save('post', '/coach/start', { scope: 'dashboard' });
      await save('post', '/coach/session', { session_id: initial.id, revision: initial.revision, command: 'redirect', target: 'lesson' });
      const scheduled = await save('post', '/coach/followups/' + offer.id, { command: 'accept', revision: offer.revision,
        scheduled_date: daysAfter(offer.suggested_date, -3) });
      const { session: held } = await save('post', '/coach/start', { scope: 'dashboard' });
      expect(held.action).toBe('lesson');
      expect(held.due_review.id).toBe(offer.id);
      await page.reload();
      await page.getByTestId('dashboard-checkpoint').click();
      for (const resource of ['service', 'policy'] as const) {
        const policy = resource === 'policy';
        const editor = page.getByTestId('checkpoint-yaml');
        await expect(page.getByTestId('checkpoint-resource')).toBeVisible();
        const bookmark = page.url(), runId = bookmark.split('#checkpoint/')[1];
        const path = checkpointPath + '/' + runId, runUrl = coachApp.url + '/api/v1' + path;
        const workspace = await read(path);
        const repaired = checkpointRepair(workspace.starters[resource], resource, device === 'mobile');
        await chooseOutage(page, resource, policy);
        await editor.fill(policy ? repaired : workspace.starters.service);
        const miss = await checkOutage(page, runUrl, 'miss', policy ? [false, false, true] : [true, true, false]);
        expect(miss.hints).toEqual([]);
        await expect(page.getByTestId('checkpoint-next-action')).toContainText(miss.recommendation);
        expect(miss.recommendation).toMatch(policy ? /endpoint.*(?:Pod|target)/i : /selector/i);
        const missUrl = page.url();
        await page.getByTestId('checkpoint-reopen').click();
        if (policy) {
          await page.getByTestId('checkpoint-hint').click();
          await expect(page.getByTestId('checkpoint-shown-hint')).toBeVisible();
          await page.getByTestId('checkpoint-diagnosis').selectOption('policy');
          await page.getByTestId('checkpoint-observation').selectOption('ingress');
        }
        const yaml = repaired + '# Ready to check after restart.\n';
        await editor.fill(yaml);
        const saving = page.waitForResponse(r => r.url() === runUrl + '/draft' && r.request().method() === 'PUT');
        await page.getByTestId('checkpoint-save').click();
        expect((await saving).ok()).toBe(true);
        const paused = await read(path);
        expect(paused.draft).toMatchObject({ manifest: yaml, resource, diagnosis: resource,
          observation: policy ? 'ingress' : 'endpoints' });
        expect(paused.hints.map((hint: {result_id: string}) => hint.result_id)).toEqual(policy ? [miss.id] : []);
        await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
        await page.getByTestId('dashboard-checkpoint').click();
        await expect(page).toHaveURL(bookmark);
        await coachApp.restart(); await page.reload();
        await expect(page).toHaveURL(bookmark);
        await expect(editor).toHaveValue(yaml);
        await expect(page.getByTestId('checkpoint-diagnosis')).toHaveValue(resource);
        await expect(page.getByTestId('checkpoint-observation')).toHaveValue(policy ? 'ingress' : 'endpoints');
        await expect(page.getByTestId('checkpoint-resource')).toHaveValue(resource);
        if (policy) await expect(page.getByTestId('checkpoint-shown-hint')).toContainText(paused.hints[0].text);
        expect(await read(path)).toEqual(paused);
        const pass = await checkOutage(page, runUrl, policy ? 'hinted_repair' : 'unassisted_repair', [true, true, true]);
        expect(pass.draft).toEqual(paused.draft);
        expect(pass.hints).toEqual(paused.hints);
        const passUrl = page.url();
        await coachApp.restart(); await page.reload();
        await expect(page).toHaveURL(passUrl);
        await expect(page.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', pass.outcome);
        expect(await read(path + '/results/' + pass.id)).toEqual(pass);
        const old = await page.context().newPage();
        await old.goto(missUrl);
        await expect(old.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', 'miss');
        expect(await read(path + '/results/' + miss.id)).toEqual(miss);
        await old.close();
        if (policy) await capture(page, 'outage-hinted-' + device);
        else await page.getByTestId('checkpoint-next').click();
      }
      expect((await read(dashboardSession)).session).toEqual(held);
      expect((await read('/coach/followups/' + offer.id)).scheduled_date).toBe(scheduled.scheduled_date);
    });

    test('checkpoint handoff preserves due priority and an unfinished scoped session, then reopens the exact Service repair', async ({ page, coachApp }) => {
      test.setTimeout(100_000);
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const { offer } = await seedPolicyRepair(page, coachApp.url, false);
      const due = await save('post', '/coach/followups/' + offer.id, {
        command: 'accept', scheduled_date: daysAfter(offer.suggested_date, -3), revision: offer.revision,
      });
      await openMapCoach(page, 'troubleshooting-05');
      const { session: held } = await read(caseSession);
      expect(held.action).not.toBe('checkpoint');
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-checkpoint').click();
      await expect(page.getByTestId('checkpoint-resource')).toBeVisible();
      const runId = page.url().split('#checkpoint/')[1];
      const path = checkpointPath + '/' + runId;
      const workspace = await read(path);
      await chooseOutage(page, 'service');
      const miss = await checkOutage(page, coachApp.url + '/api/v1' + path, 'miss', [true, true, false]);
      const feedback = miss.feedback.find((item: {id: string}) => item.id === 'repair').message;
      const edited = workspace.starters.service + '# Preserve my post-check edit.\n';
      await save('put', path + '/draft', { ...miss.draft, manifest: edited });
      await page.getByTestId('checkpoint-open-coach').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'followup');
      expect((await read(dashboardSession)).session.target_id).toBe(due.id);
      await page.getByTestId('coach-defer-review').click();
      await expect(action).toHaveAttribute('data-action', 'checkpoint');
      await expect(page.getByTestId('coach-evidence-result-' + miss.id)).toBeVisible();
      expect((await read('/coach/followups/' + due.id)).scheduled_date).toBe(due.scheduled_date);

      await openMapCoach(page, 'troubleshooting-05');
      await expect(action).toHaveAttribute('data-action', held.action);
      await expect(page.getByTestId('coach-candidate-evidence-result-' + miss.id)).toBeVisible();
      expect((await read(caseSession)).session.id).toBe(held.id);
      await page.getByTestId('coach-switch-activity').click();
      await expect(action).toHaveAttribute('data-action', 'checkpoint');
      const { session } = await read(caseSession);
      expect(session).toMatchObject({ id: held.id, scope: 'troubleshooting-05', objective_id: 'troubleshooting-05',
        target_id: runId, evidence: [{ kind: 'checkpoint', finding: 'repair', result_id: miss.id }] });
      await expect(page.getByTestId('coach-reason')).toHaveText(session.reason);
      await page.getByTestId('coach-evidence-result-' + miss.id).click();
      await expect(page).toHaveURL(new RegExp('#checkpoint/' + runId + '/result/' + miss.id + '$'));
      await expect(page.getByTestId('checkpoint-feedback-repair')).toContainText(feedback);
      await page.getByTestId('coach-return').click();
      await action.click();
      await expect(page.getByTestId('checkpoint-yaml')).toHaveValue(edited);
      await expect(page.getByTestId('checkpoint-handoff-feedback')).toContainText(feedback);
      const bookmark = page.url();
      expect(new URL(bookmark).searchParams.get('coach')).toBe(held.id);
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(bookmark);
      await expect(page.getByTestId('checkpoint-yaml')).toHaveValue(edited);
      await expect(page.getByTestId('checkpoint-handoff-feedback')).toContainText(feedback);
      expect(await read(path + '/results/' + miss.id)).toEqual(miss);
      await capture(page, 'handoff-service-' + device);
    });

    test('checkpoint handoff prioritizes diagnosis then the missed policy observation over repair and retains the hinted outcome', async ({ page, coachApp }) => {
      test.setTimeout(100_000);
      await setupOwner(page, coachApp.url);
      const { read } = account(page, coachApp.url);
      await page.getByTestId('dashboard-checkpoint').click();
      await expect(page.getByTestId('checkpoint-resource')).toBeVisible();
      const serviceId = page.url().split('#checkpoint/')[1];
      const servicePath = checkpointPath + '/' + serviceId;
      const service = await read(servicePath);
      await chooseOutage(page, 'service');
      const editor = page.getByTestId('checkpoint-yaml');
      await editor.fill(checkpointRepair(service.starters.service, 'service', false));
      const pass = await checkOutage(page, coachApp.url + '/api/v1' + servicePath, 'first_unassisted', [true, true, true]);
      await page.getByTestId('checkpoint-next').click();
      await expect(page.getByTestId('checkpoint-resource')).toBeVisible();
      const policyId = page.url().split('#checkpoint/')[1];
      const path = checkpointPath + '/' + policyId;
      const runUrl = coachApp.url + '/api/v1' + path;
      const policy = await read(path);
      await page.getByTestId('checkpoint-diagnosis').selectOption('service');
      await page.getByTestId('checkpoint-observation').selectOption('endpoints');
      await page.getByTestId('checkpoint-resource').selectOption('policy');
      const miss = await checkOutage(page, runUrl, 'miss', [false, false, false]);
      await page.getByTestId('checkpoint-open-coach').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'checkpoint');
      const { session } = await read(dashboardSession);
      expect(session).toMatchObject({ objective_id: 'networking-02', target_id: policyId,
        evidence: [{ kind: 'checkpoint', result_id: miss.id, finding: 'diagnosis' }] });
      await expect(page.getByTestId('coach-reason')).toHaveText(session.reason);
      await expect(page.getByTestId('coach-reason')).toContainText(/endpoint/i);
      await expect(page.getByTestId('coach-reason')).toContainText(/Pod/i);
      await action.click();
      await expect(page.getByTestId('checkpoint-snapshot-endpointslice')).toBeVisible();
      await expect(page.getByTestId('checkpoint-snapshot-pods')).toBeVisible();
      const bookmark = page.url();
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(bookmark);
      await expect(page.getByTestId('checkpoint-snapshot-endpointslice')).toBeVisible();
      await expect(page.getByTestId('checkpoint-snapshot-pods')).toBeVisible();
      await expect(editor).toHaveValue(policy.starters.policy);
      expect(await read(path)).toMatchObject({ inspected: [], hints: [] });
      await page.getByTestId('checkpoint-hint').click();
      await expect(page.getByTestId('checkpoint-shown-hint')).toBeVisible();
      await page.getByTestId('checkpoint-diagnosis').selectOption('policy');
      const evidenceMiss = await checkOutage(page, runUrl, 'miss', [true, false, false]);

      await openMapCoach(page, 'workloads-02');
      await expect(page.getByTestId('coach-objective')).toHaveAttribute('data-objective', 'workloads-02');
      await expect(action).not.toHaveAttribute('data-action', 'checkpoint');
      await expect(page.getByTestId('coach-evidence-result-' + evidenceMiss.id)).toHaveCount(0);
      await openMapCoach(page, 'networking-02');
      await expect(action).toHaveAttribute('data-action', 'checkpoint');
      const scoped = (await read(networkSession)).session;
      expect(scoped).toMatchObject({ target_id: policyId,
        evidence: [{ result_id: evidenceMiss.id, finding: 'evidence', snapshot_id: 'policy' }] });
      await page.getByTestId('coach-evidence-result-' + evidenceMiss.id).click();
      await expect(page).toHaveURL(new RegExp('#checkpoint/' + policyId + '/result/' + evidenceMiss.id + '$'));
      await expect(page.getByTestId('checkpoint-feedback-evidence')).toContainText('Needs attention');
      await page.getByTestId('coach-return').click();
      await action.click();
      await expect(page.getByTestId('checkpoint-snapshot-policy')).toBeVisible();
      await expect(page.getByTestId('checkpoint-snapshot-endpointslice')).toHaveCount(0);
      await page.getByTestId('checkpoint-record-inspection-policy').click();
      await expect(page.getByTestId('checkpoint-record-inspection-policy')).toHaveCount(0);
      await page.getByTestId('checkpoint-observation').selectOption('ingress');
      await editor.fill(checkpointRepair(policy.starters.policy, 'policy', device === 'mobile'));
      const repaired = await checkOutage(page, runUrl, 'hinted_repair', [true, true, true]);
      await coachApp.restart();
      await page.reload();
      await expect(page.getByTestId('checkpoint-outcome')).toHaveAttribute('data-outcome', 'hinted_repair');
      expect(await read(path + '/results/' + repaired.id)).toEqual(repaired);
      expect(await read(servicePath + '/results/' + pass.id)).toEqual(pass);
      await capture(page, 'handoff-policy-' + device);
      await page.getByTestId('coach-return').click();
      await expect(page.getByTestId('coach-evidence-result-' + repaired.id)).toContainText(/hinted repair/i);
    });

    test('a new owner gets a diagnostic and can redirect or end the session', async ({ page, coachApp }) => {
      await setupOwner(page, coachApp.url);
      await page.getByTestId('dashboard-coach').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'diagnostic');
      const { read } = account(page, coachApp.url);
      const { session } = await read(dashboardSession);
      expect(session).toMatchObject({ scope: 'dashboard', objective_id: 'workloads-02', target_id: lesson });
      await expect(page.getByTestId('coach-reason')).toHaveText(session.reason);
      expect(session.reason).toMatch(/no |none|three objectives/i);
      expect(session.reason).toMatch(/configuration.*first/i);
      await capture(page, 'diagnostic-' + device);
      await action.click();
      await expect(page.getByTestId('coach-return')).toBeVisible();
      await expect(page).toHaveURL(new RegExp('#practice/' + lesson));
      await page.getByTestId('coach-return').click();

      await page.getByTestId('coach-redirect').selectOption('lesson');
      await page.getByTestId('coach-redirect-submit').click();
      await expect(action).toHaveAttribute('data-action', 'lesson');
      await action.click();
      await expect(page.getByRole('heading', {level: 1})).toHaveText('Supply application configuration using ConfigMaps and Secrets');
      await page.getByTestId('coach-return').click();
      await page.getByTestId('coach-end').click();
      await expect(page.getByTestId('coach-start')).toBeVisible();
      expect((await read(dashboardSession)).session).toMatchObject({ id: session.id, status: 'ended', hints_shown: 0 });
      await page.getByTestId('coach-start').click();
      await expect(action).toHaveAttribute('data-action', 'diagnostic');
      const next = (await read(dashboardSession)).session;
      expect(next.id).not.toBe(session.id);
      expect(next).toMatchObject({ objective_id: session.objective_id, target_id: session.target_id, reason: session.reason });

      await action.click();
      const starting = page.waitForResponse(r => r.url().endsWith('/attempts') && r.request().method() === 'POST');
      await page.getByRole('button', { name: 'Start practice', exact: true }).click();
      const attempt = await (await starting).json();
      const question = attempt.questions[0];
      const choice = question.options[0];
      const saving = page.waitForResponse(r => r.url().endsWith('/responses/' + question.id) && r.request().method() === 'PUT');
      await page.getByRole('radio', { name: choice.text, exact: true }).check();
      expect((await saving).ok()).toBe(true);
      await page.getByTestId('coach-return').click();
      await page.getByTestId('coach-end').click();
      await expect(page.getByTestId('coach-start')).toBeVisible();
      await page.getByTestId('coach-start').click();
      await expect(page.getByTestId('coach-objective')).toHaveAttribute('data-objective', 'networking-02');
      await expect(action).toHaveAttribute('data-action', 'diagnostic');
      const untouched = (await read(dashboardSession)).session;
      expect(untouched).toMatchObject({ objective_id: 'networking-02', target_id: networkLesson });
      expect(untouched.id).not.toBe(next.id);
      await action.click();
      await expect(page).toHaveURL(new RegExp('#practice/' + networkLesson));
      const originalQuiz = await read('/attempts/' + attempt.id);
      expect(originalQuiz).toMatchObject({ id: attempt.id, lesson_id: lesson, status: 'in_progress', score: null, deadline_at: attempt.deadline_at });
      expect(originalQuiz.questions[0]).toMatchObject({ id: question.id, selected_option_id: choice.id });
    });


    test('keeps unfinished dashboard work and explicitly switches to the saved NetworkPolicy repair', async ({ page, coachApp }) => {
      const { read } = account(page, coachApp.url);
      await setupOwner(page, coachApp.url);
      await page.getByTestId('dashboard-coach').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'diagnostic');
      const initial = (await read(dashboardSession)).session;
      await page.getByTestId('coach-redirect').selectOption('original');
      await page.getByTestId('coach-redirect-submit').click();
      await expect(action).toHaveAttribute('data-action', 'original');
      await action.click();
      const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
      const unfinished = '# My configuration draft, left unfinished.\n';
      await editor.fill(unfinished);
      const saving = page.waitForResponse(r => r.url().endsWith('/draft') && r.request().method() === 'PUT');
      await page.getByRole('button', { name: 'Save draft', exact: true }).click();
      expect((await saving).ok()).toBe(true);

      await passNetworkQuiz(page, coachApp.url);
      const { miss, edited } = await saveNetworkMiss(page, coachApp.url);
      const history = await read('/practice-history');
      await page.getByTestId('coach-return').click();
      await expect(action).toHaveAttribute('data-action', 'original');
      const alternative = page.getByTestId('coach-switch-activity');
      await expect(alternative).toBeVisible();
      await alternative.click();
      await expect(action).toHaveAttribute('data-action', 'repair');
      const switched = (await read(dashboardSession)).session;
      expect(switched).toMatchObject({ id: initial.id, objective_id: 'networking-02', target_id: networkExercise });
      const reason = page.getByTestId('coach-reason');
      await expect(reason).toHaveText(switched.reason);
      await expect(reason).toContainText('5/5');
      await expect(reason).toContainText('4/5');
      await expect(reason).toContainText(/source|peer/i);
      await capture(page, 'two-objective-recommendation-' + device);
      await action.click();
      await expect(editor).toHaveValue(edited);
      await page.getByTestId('coach-hint-button').click();
      const hint = page.getByTestId('coach-hint');
      await expect(hint).toContainText(/source|peer|ingress|selector/i);
      const saved = (await read(dashboardSession)).session;
      expect(saved.hints_shown).toBe(1);
      const exactRoute = page.url();
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(exactRoute);
      await expect(editor).toHaveValue(edited);
      await expect(hint).toHaveText(/source|peer|ingress|selector/i);
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      await expect(action).toHaveAttribute('data-action', 'repair');
      expect((await read(dashboardSession)).session).toEqual(saved);
      await action.click();
      await expect(page).toHaveURL(exactRoute);
      const checked = await checkYAML(page, networkExercise, validPolicy, 5, 5);
      await page.getByTestId('coach-return').click();
      await expect(page.getByTestId('coach-network-outcome')).toContainText(/repair/i);
      const resultSession = (await read(dashboardSession)).session;
      expect(resultSession.network_outcome).toEqual({ result_id: checked.id, outcome: 'assisted_repair' });
      expect(resultSession.hints_shown).toBe(1);
      await page.getByTestId('coach-network-result').click();
      await expect(page.getByTestId('exercise-result')).toContainText(/manifest checked/i);
      expect(await read('/exercise-results/' + checked.id)).toEqual(checked);
      expect(await read('/exercise-results/' + miss.id)).toEqual(miss);
      expect((await read('/exercises/' + original)).draft.manifest).toBe(unfinished);
      expect(await read('/practice-history')).toEqual(history);
      await openMapCoach(page, 'networking-02');
      const offered = page.getByTestId('followup-offer');
      await expect(offered).toHaveAttribute('data-review-id', checked.id);
      await offered.getByTestId('followup-skip').click();
      await expect(offered).toHaveCount(0);
      expect(await read('/coach/followups/' + checked.id)).toMatchObject({ status: 'skipped', scheduled_date: null });
    });

    test('preserves unfinished work until switching to the newer Service diagnosis miss', async ({ page, coachApp }) => {
      const { url } = coachApp;
      await setupOwner(page, url);
      const { read, save } = account(page, url);
      await page.getByTestId('dashboard-coach').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'diagnostic');
      const initial = (await read(dashboardSession)).session;
      await page.getByTestId('coach-redirect').selectOption('original');
      await page.getByTestId('coach-redirect-submit').click();
      await expect(action).toHaveAttribute('data-action', 'original');
      await action.click();
      const editor = page.getByRole('textbox', { name: 'YAML manifest' });
      const working = '# My unfinished Secret manifest.\n';
      await editor.fill(working);
      await page.getByRole('button', { name: 'Save draft', exact: true }).click();
      await expect(page.locator('#draft-status')).toHaveText('Draft saved to your account.');

      const path = '/exercises/' + serviceCase;
      await save('post', path + '/inspect', { exercise_revision: 1, evidence_id: 'pods' });
      const { result: first } = await saveServiceCheck(page, url, 'selector', 'api');
      expect(first.case).toMatchObject({ outcome: 'first_unassisted', inspected: ['pods'], hints: [] });
      const { draft, result: miss } = await saveServiceCheck(page, url, 'port', 'api');
      expect(miss.case.outcome).toBe('miss');
      const edited = draft.manifest + '# Triage note after the scored check.\n';
      await save('put', path + '/draft', {
        exercise_revision: 1, revision: draft.revision, manifest: edited, diagnosis: 'port',
      });
      await page.getByTestId('coach-return').click();
      await expect(action).toHaveAttribute('data-action', 'original');
      const pending = (await read(dashboardSession)).session;
      expect(pending).toMatchObject({ id: initial.id, objective_id: 'workloads-02', target_id: original,
        activity_candidate: { objective_id: 'troubleshooting-05', action: 'repair', target_id: serviceCase } });
      await page.getByTestId('coach-switch-activity').click();
      await expect(action).toHaveAttribute('data-action', 'repair');
      const choice = (await read(dashboardSession)).session;
      expect(choice).toMatchObject({ id: initial.id, scope: 'dashboard', objective_id: 'troubleshooting-05', target_id: serviceCase });
      const reason = page.getByTestId('coach-reason');
      await expect(reason).toHaveText(choice.reason);
      await expect(reason).toContainText('3/4');
      await expect(reason).toContainText(/diagnos|cause/i);
      expect(choice.evidence).toContainEqual(expect.objectContaining({result_id: miss.id, kind: 'manifest', outcome: 'failed'}));
      await capture(page, 'service-newer-miss-' + device);

      await page.getByTestId('coach-evidence-result-' + miss.id).click();
      const failedUrl = url + '/?coach=' + choice.id + '#exercise/' + serviceCase + '/' + miss.id;
      await expect(page).toHaveURL(failedUrl);
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(failedUrl);
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'miss');
      expect(await read('/exercise-results/' + miss.id)).toEqual(miss);
      await page.getByTestId('coach-return').click();
      await expect(reason).toHaveText(choice.reason);
      await action.click();
      const draftUrl = url + '/?coach=' + choice.id + '#exercise/' + serviceCase;
      await expect(page).toHaveURL(draftUrl);
      await expect(editor).toHaveValue(edited);
      await expect(page.getByTestId('case-diagnosis')).toHaveValue('port');
      await page.getByTestId('case-hint').click();
      await expect(page.getByTestId('case-shown-hint')).toContainText(/diagnos|cause|trace/i);
      const investigation = await read(path);
      expect(investigation.case.hints).toMatchObject([{ result_id: miss.id }]);

      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(draftUrl);
      await expect(editor).toHaveValue(edited);
      await expect(page.getByTestId('case-diagnosis')).toHaveValue('port');
      expect(await read(path)).toEqual(investigation);
      await page.getByTestId('case-diagnosis').selectOption('selector');
      const repaired = await checkYAML(page, serviceCase, edited, 4, 4);
      expect(repaired.case).toMatchObject({ outcome: 'hinted_repair', inspected: ['pods'], hints: [{ result_id: miss.id }] });
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'hinted_repair');
      await openMapCoach(page, 'troubleshooting-05');
      const completed = (await read(caseSession)).session;
      expect(completed).toMatchObject({ objective_id: 'troubleshooting-05', action: 'complete' });
      await expect(page.getByTestId('coach-reason')).toContainText(/4\/4.*hint/i);
      const evidence = page.getByTestId('coach-evidence-result-' + repaired.id);
      await evidence.click();
      await expect(page).toHaveURL(url + '/?coach=' + completed.id + '#exercise/' + serviceCase + '/' + repaired.id);
      await coachApp.restart();
      await page.reload();
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'hinted_repair');
      expect(await read('/exercise-results/' + repaired.id)).toEqual(repaired);
      expect(await read('/exercise-results/' + first.id)).toEqual(first);
      expect((await read('/exercises/' + original)).draft.manifest).toBe(working);
    });

    test('prioritizes a due review over a Service miss while the scoped coach reopens that case', async ({ page, coachApp }) => {
      const { url } = coachApp;
      await setupOwner(page, url);
      const { read, save } = account(page, url);
      const { reviews: [later, review], before } = await seedReviewQueue(page, url, [3, 2]);
      const { draft, result: miss } = await saveServiceCheck(page, url, 'selector', 'worker');
      const edited = draft.manifest + '# Saved after observing the unintended worker.\n';
      const path = '/exercises/' + serviceCase;
      await save('put', path + '/draft', {
        revision: draft.revision, exercise_revision: 1, manifest: edited, diagnosis: 'selector',
      });
      await coachApp.restart(4);
      await signInAfterTimeAdvance(page, url);
      await page.getByTestId('dashboard-coach').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'followup');
      const due = (await read(dashboardSession)).session;
      expect(due).toMatchObject({ objective_id: 'workloads-02', target_id: review.id });
      await expect(page.getByTestId('coach-reason')).toContainText(review.scheduled_date!);
      await openMapCoach(page, 'troubleshooting-05');
      await expect(action).toHaveAttribute('data-action', 'repair');
      const scoped = (await read(caseSession)).session;
      expect(scoped).toMatchObject({ scope: 'troubleshooting-05', objective_id: 'troubleshooting-05', target_id: serviceCase });
      expect(scoped.id).not.toBe(due.id);
      await expect(page.getByTestId('coach-reason')).toContainText('3/4');
      await expect(page.getByTestId('coach-reason')).toContainText(/worker|unintended/i);
      await expect(page.getByTestId('coach-switch-review')).toHaveCount(0);
      await capture(page, 'service-scoped-repair-' + device);
      await page.getByTestId('coach-evidence-result-' + miss.id).click();
      const resultUrl = url + '/?coach=' + scoped.id + '#exercise/' + serviceCase + '/' + miss.id;
      await expect(page).toHaveURL(resultUrl);
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(resultUrl);
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'miss');
      await page.getByTestId('coach-return').click();
      await expect(page.getByTestId('coach-reason')).toHaveText(scoped.reason);
      await action.click();
      const draftUrl = url + '/?coach=' + scoped.id + '#exercise/' + serviceCase;
      await expect(page).toHaveURL(draftUrl);
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(draftUrl);
      await expect(page.getByRole('textbox', { name: 'YAML manifest' })).toHaveValue(edited);
      await expect(page.getByTestId('case-diagnosis')).toHaveValue('selector');
      await openMapCoach(page, 'troubleshooting-05');
      expect((await read(caseSession)).session).toMatchObject({ id: scoped.id, reason: scoped.reason, target_id: serviceCase });
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      // A separate selector prediction must leave both the due review and scoped repair in place.
      const questionPath = '/exercise-results/' + miss.id + '/selector-questions/worker';
      const answer = await save('post', questionPath, {});
      const note = await save('post', questionPath + '/note', { text: answer.suggested_takeaway });
      const practice = await save('post', '/notes/' + note.id + '/practice', {});
      const practiceHistory = await read(path);
      const result = await save('post', '/note-practices/' + practice.id + '/checks', {
        revision: practice.revision, selected_pod_ids: [], no_pods_match: true,
      });
      expect(result.results[0].outcome).toBe('incorrect');
      const handoff = await read('/note-practices/' + practice.id + '/results/' + result.results[0].id + '/handoff');
      expect(handoff).toMatchObject({ action: 'retry_prediction', prediction_id: result.results[0].id });
      expect(await read(path)).toEqual(practiceHistory);
      expect((await read(caseSession)).session).toMatchObject({ id: scoped.id, target_id: serviceCase });
      expect((await read(dashboardSession)).session).toMatchObject({ id: due.id, target_id: review.id, action: 'followup' });

      // A separate local render must preserve both coach sessions, the due review and the original grade.
      const originalGrade = await read('/exercise-results/' + miss.id);
      const originalReview = await read('/coach/followups/' + review.id);
      const overlay = await save('post', '/overlay/runs', { variant: 'summary' });
      const overlayDraft = await save('put', '/overlay/runs/' + overlay.id + '/draft', {
        revision: overlay.revision, prediction: { replicas: 2, config_map: 'generated', key: 'MODE' },
      });
      const render = await save('post', '/overlay/runs/' + overlay.id + '/check', { revision: overlayDraft.revision });
      expect(render.results[0].outcome).toBe('first_unassisted');
      expect((await read(dashboardSession)).session).toMatchObject({ id: due.id, target_id: review.id, action: 'followup' });
      expect((await read(caseSession)).session).toMatchObject({ id: scoped.id, target_id: serviceCase });
      expect(await read('/coach/followups/' + review.id)).toEqual(originalReview);
      expect(await read('/exercise-results/' + miss.id)).toEqual(originalGrade);
      await page.getByTestId('coach-defer-review').click();
      await expect(action).toHaveAttribute('data-action', 'repair');
      expect((await read(dashboardSession)).session).toMatchObject({ objective_id: 'troubleshooting-05', target_id: serviceCase });
      expect((await read('/coach/followups/' + review.id)).scheduled_date).toBe(review.scheduled_date);
      expect((await read('/coach/followups/' + later.id)).scheduled_date).toBe(later.scheduled_date);
      expectPlanWithReservations((await read('/study-plan')).plan, before.plan.plan, [review.scheduled_date!, later.scheduled_date!]);
      expect(await read('/exercise-results/' + miss.id)).toEqual(miss);
    });

    test('prioritizes a due configuration review on the dashboard while the networking map resumes its own repair', async ({ page, coachApp }) => {
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const { before, reviews: [review], originalWorkspace } = await seedReviewQueue(page, coachApp.url, [3]);
      await passNetworkQuiz(page, coachApp.url);
      const { miss, edited } = await saveNetworkMiss(page, coachApp.url);
      const history = await read('/practice-history');
      await page.getByTestId('dashboard-coach').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'repair');
      expect((await read(dashboardSession)).session).toMatchObject({ objective_id: 'networking-02', target_id: networkExercise });
      await expect(page.getByTestId('coach-reason')).toContainText(/source|peer/i);
      await page.getByTestId('coach-end').click();
      await expect(page.getByTestId('coach-start')).toBeVisible();

      await coachApp.restart(5);
      await signInAfterTimeAdvance(page, coachApp.url);
      await page.getByTestId('dashboard-coach').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      const dashboard = (await read(dashboardSession)).session;
      expect(dashboard).toMatchObject({ scope: 'dashboard', objective_id: 'workloads-02', target_id: review.id });
      await expect(page.getByTestId('coach-reason')).toContainText(review.scheduled_date!);
      await action.click();
      await expect(page).toHaveURL(new RegExp('#coach-review/' + review.id + '/exercise$'));
      await expect(page.getByRole('textbox', { name: 'YAML manifest' })).toBeVisible();

      await openMapCoach(page, 'networking-02');
      await expect(action).toHaveAttribute('data-action', 'repair');
      await expect(page.getByTestId('coach-switch-review')).toHaveCount(0);
      await expect(page.getByTestId('coach-reason')).toContainText(/source|peer/i);
      const scoped = (await read(networkSession)).session;
      expect(scoped).toMatchObject({ scope: 'networking-02', objective_id: 'networking-02', target_id: networkExercise });
      expect(scoped.id).not.toBe(dashboard.id);

      // A blocked operational lab must leave the due review and both held coach sessions intact.
      const grade = await read('/exercise-results/' + miss.id);
      const draftBefore = (await read('/exercises/' + networkExercise)).draft;
      const dueBefore = await read('/coach/followups/' + review.id);
      const lab = await save('post', '/live-lab/runs', {});
      preflightWithoutCluster(coachApp.databasePath, lab.id);
      const recorded = await read('/live-lab/runs/' + lab.id);
      expect(recorded.events).toHaveLength(1);
      expect(recorded.events[0]).toMatchObject({ stage: 'preflight', status: 'blocked' });
      expect(await read('/exercise-results/' + miss.id)).toEqual(grade);
      expect((await read('/exercises/' + networkExercise)).draft).toEqual(draftBefore);
      expect(await read('/coach/followups/' + review.id)).toEqual(dueBefore);
      expect((await read(dashboardSession)).session).toEqual(dashboard);
      expect((await read(networkSession)).session).toEqual(scoped);
      await action.click();
      const editor = page.getByRole('textbox', { name: 'YAML manifest' });
      await expect(editor).toHaveValue(edited);
      const mapRoute = page.url();
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(mapRoute);
      await expect(editor).toHaveValue(edited);
      await expect(page.getByTestId('coach-return')).toBeVisible();

      await openMapCoach(page, 'networking-02');
      await expect(action).toHaveAttribute('data-action', 'repair');
      expect((await read(networkSession)).session).toEqual(scoped);
      await action.click();
      await expect(page).toHaveURL(mapRoute);
      await expect(editor).toHaveValue(edited);
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      expect((await read(dashboardSession)).session).toMatchObject({ id: dashboard.id, target_id: review.id });
      expect((await read('/coach/followups/' + review.id)).scheduled_date).toBe(review.scheduled_date);
      expectPlanWithReservations((await read('/study-plan')).plan, before.plan.plan, [review.scheduled_date!]);
      expect(await read('/practice-history')).toEqual(history);
      expect(await read('/exercise-results/' + miss.id)).toEqual(miss);
      expect(await read('/exercises/' + original)).toEqual(originalWorkspace);

      const comparison = await save('post', '/exercise-results/' + miss.id + '/connection-comparison', {});
      expect(comparison.status).toBe('demonstrated');
      const current = await read('/exercises/' + networkExercise);
      const preview = await read('/exercise-results/' + miss.id + '/connection-comparison/draft-preview?draft_revision=' + current.draft.revision);
      expect(preview).toMatchObject({ status: 'evaluated', draft_decision: 'allow', connection: comparison.connection });
      expect(await read('/exercises/' + networkExercise)).toEqual(current);
      expect((await read(dashboardSession)).session).toEqual(dashboard);
      expect((await read(networkSession)).session).toEqual(scoped);
      expect((await read('/coach/followups/' + review.id)).scheduled_date).toBe(review.scheduled_date);
      expectPlanWithReservations((await read('/study-plan')).plan, before.plan.plan, [review.scheduled_date!]);
      expect((await read('/exercises/' + networkExercise)).draft.manifest).toBe(edited);
    });

    test('compares saved ingress policy connections and reopens the exact comparison with the current draft',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
      const { url } = coachApp;
      await setupOwner(page, url);
      const { read } = account(page, url);
      const workspace = '/exercises/' + networkExercise;
      const workspaceUrl = url + '/#exercise/' + networkExercise;
      const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
      const requestButton = page.getByRole('button', { name: 'Show me one connection my policy gets wrong', exact: true });
      const comparison = page.getByRole('region', { name: 'Static policy comparison', exact: true });
      const draftButton = page.getByRole('button', { name: 'Open current NetworkPolicy draft', exact: true });
      const requestUrls: string[] = [];
      page.on('request', r => {
        if (r.method() === 'POST' && r.url().endsWith('/connection-comparison')) requestUrls.push(r.url());
      });
      await page.getByRole('button', { name: 'Objective map', exact: true }).click();
      await page.getByTestId('objective-exercise-networking-02-' + networkExercise).click();
      await expect(page).toHaveURL(workspaceUrl);

      async function requestComparison(resultId: string) {
        const endpoint = url + '/api/v1/exercise-results/' + resultId + '/connection-comparison';
        await expect(requestButton).toBeVisible();
        expect((await page.request.get(endpoint)).status()).toBe(404);
        const checked = page.waitForResponse(r => r.url() === endpoint && r.request().method() === 'POST');
        await requestButton.click();
        const response = await checked;
        expect(response.ok()).toBe(true);
        await expect(comparison).toBeVisible();
        return response.json();
      }
      async function checkConnection(policy: string, sourceName: string, port: number, expected: 'allow' | 'deny') {
        const result = await checkYAML(page, networkExercise, policy, 4, 5);
        const answer = await requestComparison(result.id);
        const submitted = expected === 'allow' ? 'deny' : 'allow';
        expect(answer).toMatchObject({ status: 'demonstrated', result_id: result.id, snapshot_revision: 1,
          connection: { source: { name: sourceName, namespace: 'study' }, destination: { name: 'api-primary', namespace: 'study' },
            protocol: 'TCP', port, expected, submitted } });
        await expect(comparison.getByTestId('connection-source')).toContainText(sourceName);
        await expect(comparison.getByTestId('connection-destination')).toContainText('api-primary');
        const source = comparison.getByTestId('connection-source');
        await expect(source).toContainText('Namespace study');
        await source.getByText('Snapshot labels', { exact: true }).click();
        await expect(source.getByText('role=' + (sourceName === 'batch-worker' ? 'worker' : 'client'), { exact: true })).toBeVisible();
        await expect(comparison.getByTestId('connection-protocol')).toContainText('TCP');
        await expect(comparison.getByTestId('connection-port')).toContainText(String(port));
        await expect(comparison.getByTestId('connection-expected')).toContainText(new RegExp(expected, 'i'));
        await expect(comparison.getByTestId('connection-submitted')).toContainText(new RegExp(submitted, 'i'));
        await expect(comparison.getByTestId('connection-explanation')).toHaveText(answer.explanation);
        await expect(comparison.getByTestId('connection-citation').getByRole('link')).toHaveAttribute('href', /github\.com\/kubernetes\/website\/blob\/[0-9a-f]{40}\/.+#L\d+/);
        expect(await read('/exercise-results/' + result.id)).toEqual(result);
        return { result, answer };
      }

      const worker = await checkConnection(broadPolicy, 'batch-worker', 8080, 'deny');
      const savedUrl = page.url();
      const stored = '/exercise-results/' + worker.result.id + '/connection-comparison';
      await comparison.scrollIntoViewIfNeeded();
      await capture(page, 'static-policy-comparison-' + device);
      await page.goto(workspaceUrl);
      await checkConnection(validPolicy.replace('role: client', 'role: absent'), 'report-client', 8080, 'allow');
      await page.goto(workspaceUrl);
      await checkConnection(validPolicy.replace('port: 8080}', 'port: 8080}, {port: 9090}'), 'report-client', 9090, 'deny');
      await page.goto(workspaceUrl);
      const unusual = validPolicy + '    - from: [{podSelector: {matchLabels: {role: not-in-snapshot}}}]\n'
        + '      ports: [{port: 8080}]\n';
      const insufficient = await checkYAML(page, networkExercise, unusual, 4, 5);
      const missing = await requestComparison(insufficient.id);
      expect(missing).toMatchObject({ status: 'insufficient_evidence', connection: null });
      await expect(comparison.getByTestId('connection-explanation')).toHaveText(missing.explanation);
      await expect(comparison.getByTestId('connection-source')).toHaveCount(0);

      const equivalent = validPolicy.replace('matchLabels: {role: client}', 'matchExpressions: [{key: role, operator: In, values: [client]}]')
        .replace('protocol: TCP, ', '');
      await page.goto(workspaceUrl);
      await checkYAML(page, networkExercise, equivalent, 5, 5);
      await expect(requestButton).toHaveCount(0);
      const newer = equivalent + '# My later saved revision.\n';
      await page.goto(workspaceUrl);
      await editor.fill(newer);
      await page.getByRole('button', { name: 'Save draft', exact: true }).click();
      await expect(page.locator('#draft-status')).toHaveText('Draft saved to your account.');
      const savedWorkspace = await read(workspace);
      const requestCount = requestUrls.length;

      await page.goto(savedUrl);
      await expect(comparison.getByTestId('connection-source')).toContainText('batch-worker');
      await coachApp.restartApp();
      await page.reload();
      await expect(page).toHaveURL(savedUrl);
      await expect(comparison.getByTestId('connection-explanation')).toHaveText(worker.answer.explanation);
      await expect(comparison.getByTestId('connection-citation').getByRole('link')).toHaveAttribute('href', worker.answer.citation.url);
      expect(await read(stored)).toEqual(worker.answer);
      await draftButton.click();
      const draftUrl = savedUrl + '/connection-draft';
      await expect(page).toHaveURL(draftUrl);
      await expect(editor).toHaveValue(newer);
      const sourceResult = page.getByRole('region', { name: 'Original manifest result', exact: true });
      await expect(sourceResult).toBeVisible();
      await coachApp.restartApp();
      await page.reload();
      await expect(page).toHaveURL(draftUrl);
      await expect(editor).toHaveValue(newer);
      await expect(sourceResult).toContainText('4 / 5 requirements met · manifest checked');
      await expect(sourceResult).toContainText(worker.result.feedback.find((row: { id: string }) => row.id === 'sources').message);
      await sourceResult.getByText('View originally submitted YAML', { exact: true }).click();
      await expect(sourceResult.locator('pre')).toHaveText(worker.result.manifest);
      await capture(page, 'static-policy-draft-' + device);
      expect(await read(workspace)).toEqual(savedWorkspace);
      expect(await read('/exercise-results/' + worker.result.id)).toEqual(worker.result);
      expect(requestUrls).toHaveLength(requestCount);
    });

    test('previews one frozen worker connection against the saved draft revision before a full check',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
      const { url } = coachApp;
      await setupOwner(page, url);
      const { read } = account(page, url);
      const { miss, edited } = await saveNetworkMiss(page, url);
      const workspace = '/exercises/' + networkExercise;
      const resultPath = '/exercise-results/' + miss.id;
      const comparisonPath = resultPath + '/connection-comparison';
      const resultUrl = url + '/#exercise/' + networkExercise + '/' + miss.id;
      const draftUrl = resultUrl + '/connection-draft';
      const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
      const previewButton = page.getByRole('button', { name: 'Does my draft fix this connection?', exact: true });
      const fullCheck = page.getByRole('button', { name: 'Check full manifest', exact: true });
      const panel = page.getByRole('region', { name: 'Draft connection preview', exact: true });
      const previewEndpoint = url + '/api/v1' + comparisonPath + '/draft-preview';
      const fullEndpoint = url + '/api/v1' + workspace + '/check';
      let previews = 0;
      let checks = 0;
      page.on('request', req => {
        if (req.url().startsWith(previewEndpoint + '?')) previews++;
        if (req.url() === fullEndpoint && req.method() === 'POST') checks++;
      });

      await page.goto(resultUrl);
      await page.getByRole('button', { name: 'Show me one connection my policy gets wrong', exact: true }).click();
      await page.getByRole('button', { name: 'Open current NetworkPolicy draft', exact: true }).click();
      await expect(page).toHaveURL(draftUrl);
      await expect(editor).toHaveValue(edited);
      const comparison = await read(comparisonPath);
      expect(comparison.connection).toMatchObject({
        source: { name: 'batch-worker', namespace: 'study' }, destination: { name: 'api-primary', namespace: 'study' },
        protocol: 'TCP', port: 8080, expected: 'deny', submitted: 'allow',
      });
      const initial = await read(workspace);
      expect(previews).toBe(0);

      async function saveEdit(yaml: string) {
        await editor.fill(yaml);
        await expect(previewButton).toBeDisabled();
        await page.getByRole('button', { name: 'Save draft', exact: true }).click();
        await expect(page.locator('#draft-status')).toHaveText('Draft saved to your account.');
        return (await read(workspace)).draft.revision as number;
      }

      async function preview(revision: number, status: string, decision: 'allow' | 'deny' | null) {
        const responsePending = page.waitForResponse(r => r.url() === previewEndpoint + '?draft_revision=' + revision);
        await previewButton.click();
        const response = await responsePending;
        expect(response.request().method()).toBe('GET');
        expect(response.ok(), await response.text()).toBe(true);
        const answer = await response.json();
        expect(answer).toMatchObject({ result_id: miss.id, snapshot_id: comparison.snapshot_id,
          snapshot_revision: comparison.snapshot_revision, connection: comparison.connection,
          draft_revision: revision, status, draft_decision: decision });
        await expect(panel.getByTestId('preview-revision')).toContainText('Draft revision ' + revision);
        await expect(panel.getByTestId('preview-expected')).toHaveText(/^deny$/i);
        await expect(panel.getByTestId('preview-submitted')).toHaveText(/^allow$/i);
        const decisionText = decision ?? (status === 'invalid_manifest' ? 'Invalid manifest' : 'Destination not selected');
        await expect(panel.getByTestId('preview-decision')).toHaveText(new RegExp('^' + decisionText + '$', 'i'));
        await expect(panel).toContainText('study/batch-worker');
        await expect(panel).toContainText('study/api-primary');
        await expect(panel).toContainText('TCP 8080');
        await expect(panel).toContainText('Snapshot revision ' + comparison.snapshot_revision);
        await expect(panel.getByTestId('preview-explanation')).toHaveText(answer.explanation);
        await expect(panel.getByTestId('preview-stale')).toHaveCount(0);
        return answer;
      }

      async function submitFull(yaml: string, score: number) {
        const responsePending = page.waitForResponse(r => r.url() === fullEndpoint && r.request().method() === 'POST');
        await fullCheck.click();
        const result = await (await responsePending).json();
        expect(result).toMatchObject({ score, total: 5, label: 'manifest checked', manifest: yaml });
        await expect(page.getByTestId('exercise-result')).toContainText(score + ' / 5');
        return result;
      }

      await preview(initial.draft.revision, 'evaluated', 'allow');
      await editor.fill('spec: [');
      await expect(panel.getByTestId('preview-stale')).toContainText(/out of date/i);
      const malformed = await saveEdit('spec: [');
      await expect(panel.getByTestId('preview-stale')).toContainText(/out of date/i);
      await preview(malformed, 'invalid_manifest', null);
      const wrongTarget = await saveEdit(validPolicy.replace('app: api', 'app: jobs'));
      await preview(wrongTarget, 'destination_not_selected', null);

      // A draft with an absent source label excludes the worker and intended clients alike.
      const excludesClients = validPolicy.replace('role: client', 'role: unknown');
      const excludesClientsRevision = await saveEdit(excludesClients);
      await preview(excludesClientsRevision, 'evaluated', 'deny');
      expect((await read(workspace)).results).toEqual(initial.results);
      expect(await read(resultPath)).toEqual(miss);
      expect(checks).toBe(0);
      await panel.scrollIntoViewIfNeeded();
      await capture(page, 'draft-connection-preview-' + device);
      const partial = await submitFull(excludesClients, 4);
      expect(partial.feedback.filter((f: { passed: boolean }) => !f.passed)).toMatchObject([{ id: 'sources' }]);

      await page.goto(draftUrl);
      await expect(editor).toHaveValue(excludesClients);
      await preview(excludesClientsRevision, 'evaluated', 'deny');
      const corrected = validPolicy + '# Ready for a full check.\n';
      const secondEditor = await page.context().newPage();
      await secondEditor.goto(draftUrl);
      await secondEditor.getByRole('textbox', { name: 'YAML manifest', exact: true }).fill(corrected);
      await secondEditor.getByRole('button', { name: 'Save draft', exact: true }).click();
      await expect(secondEditor.locator('#draft-status')).toHaveText('Draft saved to your account.');
      const latest = (await read(workspace)).draft;
      await page.bringToFront();
      // Headless Chromium can mark both pages visible; deliver the resume event explicitly.
      await page.evaluate(() => window.dispatchEvent(new Event('focus')));
      await expect(panel.getByTestId('preview-stale')).toContainText(/out of date/i);
      await expect(editor).toHaveValue(excludesClients);
      await page.getByRole('button', { name: 'Compare saved draft', exact: true }).click();
      await page.getByRole('button', { name: 'Use saved draft', exact: true }).click();
      await expect(editor).toHaveValue(corrected);
      await secondEditor.close();
      const savedPreview = await preview(latest.revision, 'evaluated', 'deny');

      await coachApp.restartApp();
      await page.goto(resultUrl);
      await expect(page.getByRole('region', { name: 'Static policy comparison', exact: true })).toContainText('batch-worker');
      expect(await read(comparisonPath)).toEqual(comparison);
      const beforeOpen = previews;
      await page.getByRole('button', { name: 'Open current NetworkPolicy draft', exact: true }).click();
      await expect(page).toHaveURL(draftUrl);
      await expect(editor).toHaveValue(corrected);
      await expect(page.getByRole('region', { name: 'Original manifest result', exact: true })).toContainText('4 / 5');
      expect(previews).toBe(beforeOpen);
      expect(await preview(latest.revision, 'evaluated', 'deny')).toEqual(savedPreview);
      expect((await read(workspace)).results).toHaveLength(2);
      await submitFull(corrected, 5);
      expect(checks).toBe(2);
      expect(await read(resultPath)).toEqual(miss);
      expect(await read(comparisonPath)).toEqual(comparison);
    });

    test('recognizes a first unassisted NetworkPolicy pass from the scoped objective map', async ({ page, coachApp }) => {
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const quiz = await passNetworkQuiz(page, coachApp.url);
      await openMapCoach(page, 'networking-02');
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'original');
      const quizDecision = (await read(networkSession)).session;
      await page.getByTestId('coach-evidence-result-' + quiz.id).click();
      await expect(page).toHaveURL(new RegExp('#history/' + quiz.id + '/'));
      await expect(page.getByTestId('coach-return')).toBeVisible();
      await page.reload();
      await expect(page).toHaveURL(new RegExp('#history/' + quiz.id + '/'));
      await page.getByTestId('coach-return').click();
      await expect(action).toHaveAttribute('data-action', 'original');
      expect((await read(networkSession)).session.id).toBe(quizDecision.id);
      await action.click();
      await expect(page.getByRole('textbox', { name: 'YAML manifest' })).toHaveValue('');
      const result = await checkYAML(page, networkExercise, validPolicy, 5, 5);
      await page.getByTestId('coach-return').click();
      const outcome = page.getByTestId('coach-network-outcome');
      await expect(outcome).toContainText(/first/i);
      await expect(outcome).toContainText(/unassisted|without/i);
      const saved = (await read(networkSession)).session;
      expect(saved).toMatchObject({ hints_shown: 0, network_outcome: { result_id: result.id, outcome: 'first_unassisted' } });
      await outcome.scrollIntoViewIfNeeded();
      await capture(page, 'two-objective-first-pass-' + device);
      await page.getByTestId('coach-network-result').click();
      await expect(page.getByTestId('exercise-result')).toContainText(/manifest checked/i);
      expect(await read('/exercise-results/' + result.id)).toEqual(result);

      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      await expect(action).toHaveAttribute('data-action', 'diagnostic');
      expect((await read(dashboardSession)).session.target_id).toBe(lesson);
      await page.getByTestId('coach-end').click();
      await expect(page.getByTestId('coach-start')).toBeVisible();
      const draft = await save('put', '/exercises/' + original + '/draft', {
        exercise_revision: 1, revision: 0, manifest: manifest('api'),
      });
      const config = await save('post', '/exercises/' + original + '/check', {
        exercise_revision: 1, draft_revision: draft.revision,
      });
      expect(config.score).toBe(config.total);
      await page.getByTestId('coach-start').click();
      await expect(action).toHaveAttribute('data-action', 'original');
      const next = (await read(dashboardSession)).session;
      expect(next).toMatchObject({ objective_id: 'troubleshooting-05', target_id: serviceCase });
      await expect(page.getByTestId('coach-reason')).toHaveText(next.reason);
      await action.click();
      await expect(page).toHaveURL(new RegExp('#exercise/' + serviceCase + '$'));
      await expect(page.getByRole('textbox', { name: 'YAML manifest' })).toHaveValue((await read('/exercises/' + serviceCase)).case.starter_manifest);
      expect((await read('/exercises/' + serviceCase)).results).toEqual([]);
      await capture(page, 'service-untouched-' + device);
      await page.getByTestId('case-inspect-pods').click();
      await expect(page.getByTestId('case-snapshot-pods')).toBeVisible();
      await openMapCoach(page, 'troubleshooting-05');
      await expect(action).toHaveAttribute('data-action', 'original');
      await expect(page.getByTestId('coach-reason')).toContainText(/inspected 1 of 3/i);
      await action.click();
      const partlyInspected = await read('/exercises/' + serviceCase);
      expect(partlyInspected.case.inspected).toEqual(['pods']);
      expect(partlyInspected.results).toEqual([]);
    });

    test('an assisted repair leads to a fresh unassisted check after restart', async ({ page, coachApp }) => {
      await setupOwner(page, coachApp.url);
      const { read } = account(page, coachApp.url);
      const before = await seedDisagreement(page, coachApp.url);
      await page.getByRole('button', { name: 'Objective map', exact: true }).click();
      const entry = page.getByTestId('objective-coach-workloads-02');
      if (device === 'mobile') await entry.tap();
      else await entry.click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'repair');
      const { session } = await read('/coach');
      await expect(page.getByTestId('coach-reason')).toHaveText(session.reason);
      expect(session.reason).toMatch(/5\s*(?:\/|of|out of)\s*5/i);
      expect(session.hints_shown).toBe(0);
      await action.click();
      const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
      await expect(editor).toHaveValue(before.edited);
      await page.getByTestId('coach-hint-button').click();
      const hint = page.getByTestId('coach-hint');
      await expect(hint).toContainText(/key|reference/i);
      expect((await read('/coach')).session.hints_shown).toBe(1);
      await hint.scrollIntoViewIfNeeded();
      await capture(page, 'repair-' + device);
      const repaired = await checkYAML(page, original, manifest('api'));
      await page.getByTestId('coach-return').click();
      await expect(action).toHaveAttribute('data-action', 'transfer');
      await expect(page.getByTestId('coach-repair-outcome')).toContainText(/hint/i);
      const resumed = await read('/coach');
      expect(resumed.session).toMatchObject({ id: session.id, action: 'transfer', repair_outcome: 'assisted', hints_shown: 1 });
      await coachApp.restart();
      expect(await read('/coach')).toEqual(resumed);
      await page.reload();
      await expect(action).toHaveAttribute('data-action', 'transfer');
      await expect(page.getByTestId('coach-reason')).toHaveText(resumed.session.reason);
      await action.click();
      await expect(page.getByRole('heading', {level: 1})).toHaveText('Configure a worker Deployment from a Secret');
      await expect(editor).toHaveValue('');
      await expect(page.locator('#manifest-input-note')).toContainText('cloudforge-demo-only');
      await expect(page.getByTestId('coach-hint-button')).toHaveCount(0);
      await checkYAML(page, variation, manifest('worker'));
      await page.getByTestId('coach-return').click();
      const outcome = page.getByTestId('coach-transfer-outcome');
      await expect(outcome).toContainText(/first check passed without a hint/i);
      await outcome.scrollIntoViewIfNeeded();
      await capture(page, 'outcome-' + device);
      expect((await read('/coach')).session).toMatchObject({
        id: session.id, repair_outcome: 'assisted', transfer_outcome: 'first_unassisted', hints_shown: 1,
      });
      const offer = (await read('/coach/followups')).reviews[0];
      expect(offer.status).toBe('offered');
      await page.getByTestId('followup-skip').click();
      await expect(page.getByTestId('followup-offer')).toHaveCount(0);
      expect((await read('/coach/followups/' + offer.id)).status).toBe('skipped');
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await expect(page.getByTestId('dashboard-followup-' + offer.id)).toHaveCount(0);
      expect(await read('/study-plan')).toEqual(before.plan);
      expect(await read('/practice-history')).toEqual(before.history);
      expect(await read('/exercise-results/' + before.checked.id)).toEqual(before.checked);
      expect(await read('/exercise-results/' + repaired.id)).toEqual(repaired);
    });

    for (const retry of [false, true]) {
      test(`delayed review ${retry ? 'recommends a repair after a miss' : 'recognizes a fresh pass'} and reopens the exact result`, async ({ page, coachApp }) => {
        await setupOwner(page, coachApp.url);
        const { read, save } = account(page, coachApp.url);
        const { before, repaired, immediate } = await seedRepairedOwner(page, coachApp.url);
        await openMapCoach(page, 'workloads-02');
        await expect(page.getByTestId('followup-offer')).toBeVisible();
        const { reviews } = await read('/coach/followups');
        expect(reviews).toHaveLength(1);
        const offer = reviews[0];
        expect(offer.status).toBe('offered');
        const today = new Intl.DateTimeFormat('en-CA').format(new Date(repaired.checked_at));
        expect(offer.suggested_date).toBe(daysAfter(today, 3));
        await expect(page.getByTestId('followup-evidence')).toContainText(offer.reason);
        await expect(page.getByTestId('followup-date')).toHaveValue(offer.suggested_date);
        const requestedDate = retry ? daysAfter(today, 4) : offer.suggested_date;
        if (retry) await page.getByTestId('followup-date').fill(requestedDate);
        const path = '/coach/followups/' + offer.id;
        const accepted = page.waitForResponse(r => r.url().endsWith(path) && r.request().method() === 'POST');
        await page.getByTestId('followup-accept').click();
        expect((await accepted).ok()).toBe(true);
        const again = await save('post', path, { command: 'accept', revision: offer.revision, scheduled_date: requestedDate });
        expect(again).toMatchObject({ id: offer.id, scheduled_date: requestedDate, status: 'scheduled' });
        expect((await read('/coach/followups')).reviews).toHaveLength(1);
        await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
        const dashboard = page.getByTestId('dashboard-followup-' + offer.id);
        await expect(dashboard).toBeVisible();
        await dashboard.getByTestId('followup-open-' + offer.id).click();
        await expect(page).toHaveURL(new RegExp('#coach-review/' + offer.id + '$'));
        await expect(page.getByTestId('followup-detail')).toBeVisible();
        const newDate = daysAfter(today, 5);
        await page.getByTestId('followup-date').fill(newDate);
        const moved = page.waitForResponse(r => r.url().endsWith(path) && r.request().method() === 'POST');
        await page.getByTestId('followup-reschedule').click();
        expect((await moved).ok()).toBe(true);
        const future = await read(path);
        expect(future).toMatchObject({ scheduled_date: newDate, available: false });
        expectPlanWithReservations((await read('/study-plan')).plan, before.plan.plan, [newDate]);

        await coachApp.restart(5);
        await page.goto(coachApp.url);
        await page.getByLabel('Email', { exact: true }).fill('coach@cloudforge.test');
        await page.getByLabel('Password', { exact: true }).fill('Local-coach-fixture-only!');
        await page.getByRole('button', { name: 'Sign in', exact: true }).click();
        await page.getByRole('button', { name: 'Study plan', exact: true }).click();
        const planRow = page.getByTestId('plan-followup-' + offer.id);
        await expect(planRow).toBeVisible();
        await planRow.getByTestId('followup-open-' + offer.id).click();
        await expect(page).toHaveURL(new RegExp('#coach-review/' + offer.id + '$'));
        await expect(page.getByTestId('followup-enter')).toBeEnabled();
        if (!retry) await capture(page, 'followup-date-' + device);
        await page.getByTestId('followup-enter').click();
        await expect(page).toHaveURL(new RegExp('#coach-review/' + offer.id + '/exercise$'));
        await expect(page.getByRole('heading', {level: 1})).toHaveText('Configure a reporting Deployment from a Secret');
        await expect(page.getByRole('textbox', { name: 'YAML manifest' })).toHaveValue('');
        await expect(page.locator('#manifest-input-note')).toContainText('cloudforge-demo-only');

        const yaml = manifest('reporter');
        let first;
        if (retry) {
          first = await checkYAML(page, offer.exercise_id, yaml.replace('key: export-token', 'key: queue-token'), 5);
          await expect(page.getByTestId('followup-recommendation')).toContainText(/key/i);
          await capture(page, 'followup-repair-' + device);
          await page.getByTestId('followup-enter').click();
          await expect(page.getByRole('textbox', { name: 'YAML manifest' })).toHaveValue(first.manifest);
        }
        const passed = await checkYAML(page, offer.exercise_id, yaml);
        const final = await read(path);
        expect(final).toMatchObject({
          id: offer.id, status: 'completed', first_result_id: first?.id ?? passed.id,
          last_result_id: passed.id, outcome: retry ? 'after_repair' : 'first_unassisted',
        });
        await expect(page.getByTestId('followup-outcome')).toBeVisible();
        if (!retry) await capture(page, 'followup-pass-' + device);
        await page.getByTestId('followup-back').click();
        const exact = first ?? passed;
        await page.getByTestId('followup-result-' + exact.id).click();
        await expect(page).toHaveURL(new RegExp('#coach-review/' + offer.id + '/result/' + exact.id + '$'));
        await coachApp.restart();
        await page.reload();
        await expect(page.getByTestId('exercise-result')).toBeVisible();
        expect(await read('/exercise-results/' + exact.id)).toEqual(exact);
        expect(await read('/exercise-results/' + repaired.id)).toEqual(repaired);
        expect(await read('/exercise-results/' + immediate.id)).toEqual(immediate);
        expect(await read('/exercise-results/' + before.checked.id)).toEqual(before.checked);
        expect((await read('/study-plan')).plan).toEqual(before.plan.plan);
        expect(await read('/practice-history')).toEqual(before.history);
      });
    }

    test('uses a fresh delayed pass to choose configuration until a newer policy miss needs repair', async ({ page, coachApp }) => {
      const { url } = coachApp;
      await setupOwner(page, url);
      const { read, save } = account(page, url);
      // Keep the Service case independently passed when comparing the two older objectives.
      await saveServiceCheck(page, url, 'selector', 'api');
      const { offer } = await seedPolicyRepair(page, url, false);
      const scheduled = await save('post', '/coach/followups/' + offer.id, { command: 'accept', revision: offer.revision });
      const configPath = '/exercises/' + original;
      const yaml = manifest('api');
      const saved = await save('put', configPath + '/draft', { exercise_revision: 1, revision: 0, manifest: yaml });
      const config = await save('post', configPath + '/check', { exercise_revision: 1, draft_revision: saved.revision });
      expect(config.score).toBe(6);
      const pendingDraft = yaml + '# My configuration notes before coaching.\n';
      await save('put', configPath + '/draft', { exercise_revision: 1, revision: saved.revision, manifest: pendingDraft });

      // With both original checks passing, the older NetworkPolicy check wins the original fallback.
      await page.getByTestId('dashboard-coach').click();
      const objective = page.getByTestId('coach-objective');
      await expect(objective).toHaveAttribute('data-objective', 'networking-02');
      await page.getByTestId('coach-end').click();
      await expect(page.getByTestId('coach-start')).toBeVisible();

      await coachApp.restart(4);
      await signInAfterTimeAdvance(page, url);
      await page.getByTestId('dashboard-followup-' + offer.id).getByTestId('followup-open-' + offer.id).click();
      await page.getByTestId('followup-enter').click();
      const fresh = await checkYAML(page, offer.exercise_id, delayedPolicy, 5, 5);
      const completed = await read('/coach/followups/' + offer.id);
      expect(completed).toMatchObject({ scheduled_date: scheduled.scheduled_date, outcome: 'first_unassisted', first_result_id: fresh.id });
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      await expect(objective).toHaveAttribute('data-objective', 'workloads-02');
      const decision = (await read(dashboardSession)).session;
      expect(decision.evidence).toEqual(expect.arrayContaining([expect.objectContaining({
        kind: 'delayed_review', objective_id: 'networking-02', result_id: fresh.id,
        review_id: offer.id, outcome: 'first_unassisted', score: 5, total: 5,
      })]));
      const reason = page.getByTestId('coach-reason');
      await expect(reason).toHaveText(decision.reason);
      await expect(reason).toContainText(/NetworkPolicy|networking-02/i);
      await expect(reason).toContainText(/5\/5/);
      await expect(reason).toContainText(/independent|unassisted|without.*hint/i);
      const source = page.getByTestId('coach-evidence-result-' + fresh.id);
      await source.scrollIntoViewIfNeeded();
      await capture(page, 'after-review-choice-' + device);
      await source.click();
      await expect(page).toHaveURL(new RegExp('#coach-review/' + offer.id + '/result/' + fresh.id));
      const evidenceRoute = page.url();
      await expect(page.getByTestId('exercise-result')).toContainText(/manifest checked/i);
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(evidenceRoute);
      await expect(page.getByTestId('exercise-result')).toContainText(/manifest checked/i);
      await page.getByTestId('coach-return').click();
      await expect(reason).toHaveText(decision.reason);
      expect((await read(dashboardSession)).session).toMatchObject({
        id: decision.id, target_id: decision.target_id, reason: decision.reason, evidence: decision.evidence,
      });
      expect(await read('/coach/followups/' + offer.id)).toEqual(completed);
      expect((await read(configPath)).draft.manifest).toBe(pendingDraft);

      // Learning evidence changes outside the unfinished dashboard session.
      const { miss, edited } = await saveNetworkMiss(page, url);
      await page.reload();
      await expect(reason).toHaveText(decision.reason);
      await expect(objective).toHaveAttribute('data-objective', 'workloads-02');
      const switchLink = page.getByTestId('coach-candidate-evidence-result-' + miss.id);
      await expect(switchLink).toBeVisible();
      await page.getByTestId('coach-switch-activity').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'repair');
      await expect(objective).toHaveAttribute('data-objective', 'networking-02');
      await expect(reason).toContainText(/4\/5/);
      await expect(reason).toContainText(/source|peer/i);
      const failedSource = page.getByTestId('coach-evidence-result-' + miss.id);
      await failedSource.scrollIntoViewIfNeeded();
      await capture(page, 'after-review-newer-miss-' + device);
      await failedSource.click();
      await expect(page).toHaveURL(new RegExp(miss.id));
      await expect(page.getByTestId('exercise-result')).toContainText(/manifest checked/i);
      await page.getByTestId('coach-return').click();
      await action.click();
      const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
      await expect(editor).toHaveValue(edited);
      await coachApp.restart();
      await page.reload();
      await expect(editor).toHaveValue(edited);
      expect(await read('/exercise-results/' + fresh.id)).toEqual(fresh);
      expect(await read('/exercise-results/' + miss.id)).toEqual(miss);
      expect(await read('/coach/followups/' + offer.id)).toEqual(completed);
      expect((await read(configPath)).draft.manifest).toBe(pendingDraft);
    });

    for (const delayedMiss of [false, true]) {
      test(`Service worker-routing review ${delayedMiss ? 'repairs a miss with a hint' : 'earns fresh independent credit'} and resumes exact saved evidence`, async ({ page, coachApp }) => {
        const { url } = coachApp;
        await setupOwner(page, url);
        const { read, save } = account(page, url);
        const { reviews: [config], before } = await seedReviewQueue(page, url, [3]);
        const policy = await seedPolicyRepair(page, url, false);
        // All three dates tie so that choosing the oldest also exercises the stable ID.
        await save('post', '/coach/followups/' + policy.offer.id, {
          command: 'accept', revision: policy.offer.revision, scheduled_date: config.scheduled_date,
        });

        const { result: sourceMiss } = await saveServiceCheck(page, url, 'selector', 'worker');
        await openMapCoach(page, 'troubleshooting-05');
        const action = page.getByTestId('coach-action');
        await expect(action).toHaveAttribute('data-action', 'repair');
        await action.click();
        await page.getByTestId('case-hint').click();
        await expect(page.getByTestId('case-shown-hint')).toContainText(/worker/i);
        const sourceYaml = sourceMiss.manifest.replace('tier: worker', 'tier: api');
        const sourcePass = await checkYAML(page, serviceCase, sourceYaml, 4, 4);
        expect(sourcePass.case).toMatchObject({ outcome: 'hinted_repair', hints: [{result_id: sourceMiss.id}] });
        const sourceUrl = page.url();
        const sourceWorkspace = await read('/exercises/' + serviceCase);

        await openMapCoach(page, 'troubleshooting-05');
        const offer = await read('/coach/followups/' + sourcePass.id);
        const path = '/coach/followups/' + offer.id;
        expect(offer).toMatchObject({ id: sourcePass.id, status: 'offered', objective_id: 'troubleshooting-05' });
        expect(offer.reason).toMatch(/worker|unintended/i);
        expect(offer.reason).toMatch(/hint/i);
        const repairedOn = new Intl.DateTimeFormat('en-CA').format(new Date(sourcePass.checked_at));
        expect(offer.suggested_date).toBe(daysAfter(repairedOn, 3));
        await acceptVisibleOffer(page, offer);
        const accepted = await read(path);
        expect(await save('post', path, { command: 'accept', revision: offer.revision })).toEqual(accepted);
        expect((await read('/coach/followups')).reviews.filter((r: {id: string}) => r.id === offer.id)).toHaveLength(1);
        await page.getByRole('button', { name: 'Study plan', exact: true }).click();
        const planCard = page.getByTestId('plan-followup-' + offer.id);
        await expect(planCard.locator('time')).toHaveAttribute('datetime', offer.suggested_date);
        await planCard.getByTestId('followup-open-' + offer.id).click();
        await expect(page.getByTestId('followup-enter')).toHaveCount(0);

        await coachApp.restart(3);
        await signInAfterTimeAdvance(page, url);
        await expect(page.getByTestId('dashboard-followup-' + offer.id)).toBeVisible();
        await page.getByTestId('dashboard-coach').click();
        await expect(action).toHaveAttribute('data-action', 'followup');
        const tied = [config.id, policy.offer.id, offer.id].sort();
        expect((await read(dashboardSession)).session.target_id).toBe(tied[0]);
        await openMapCoach(page, 'troubleshooting-05');
        await expect(action).toHaveAttribute('data-action', 'followup');
        const scoped = (await read(caseSession)).session;
        expect(scoped).toMatchObject({ objective_id: 'troubleshooting-05', target_id: offer.id });
        await action.click();
        const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
        const reviewPath = '/exercises/' + offer.exercise_id;
        const initial = await read(reviewPath);
        expect(initial.case).toMatchObject({ inspected: [], hints: [] });
        await expect(editor).toHaveValue(initial.case.starter_manifest);
        const reviewUrl = page.url();
        expect(reviewUrl).toContain('#coach-review/' + offer.id + '/exercise');
        for (const id of ['endpointslice', 'pods']) {
          await page.getByTestId('case-inspect-' + id).click();
          const snapshot = page.getByTestId('case-snapshot-' + id);
          await expect(snapshot).toContainText('ledger-http-east');
          await expect(snapshot).toContainText('ledger-http-west');
          await expect(snapshot).toContainText('ledger-consumer');
        }
        await page.getByTestId('case-diagnosis').selectOption('selector');
        // Leave the starter selector broad on purpose. A successful learner narrows
        // to the two HTTP Pods, while a missed check must identify the consumer.
        let missed;
        if (delayedMiss) {
          missed = await checkYAML(page, offer.exercise_id, initial.case.starter_manifest, 3, 4);
          expect(missed.case).toMatchObject({ outcome: 'miss', hints: [] });
          await expect(page.getByTestId('feedback-selector')).toContainText('ledger-consumer');
          await expect(page.getByTestId('followup-recommendation')).toContainText(/worker|unintended/i);
          await page.getByTestId('followup-enter').click();
          await expect(page).toHaveURL(reviewUrl);
          await expect(editor).toHaveValue(missed.manifest);
          await page.getByTestId('case-hint').click();
          await expect(page.getByTestId('case-shown-hint')).toContainText(/worker/i);
        }
        const yaml = initial.case.starter_manifest.replace('suite: ledger', device === 'desktop'
          ? 'component: http' : 'suite: ledger\n    component: http') + '# Saved after inspecting the endpoints.\n';
        await editor.fill(yaml);
        const confirmation = page.waitForEvent('dialog');
        await page.evaluate(hash => { location.hash = hash; }, new URL(sourceUrl).hash);
        const dialog = await confirmation;
        expect(dialog.type()).toBe('confirm');
        await dialog.dismiss();
        await expect(page).toHaveURL(reviewUrl);
        await expect(editor).toHaveValue(yaml);
        await page.getByRole('button', { name: 'Save draft', exact: true }).click();
        await expect(page.locator('#draft-status')).toHaveText('Draft saved to your account.');
        const draftState = await read(reviewPath);
        expect(draftState.draft).toMatchObject({ manifest: yaml, diagnosis: 'selector' });
        expect(draftState.case.inspected.slice().sort()).toEqual(['endpointslice', 'pods']);
        expect(draftState.case.hints).toHaveLength(delayedMiss ? 1 : 0);
        await coachApp.restart();
        await page.reload();
        await expect(page).toHaveURL(reviewUrl);
        await expect(editor).toHaveValue(yaml);
        await expect(page.getByTestId('case-diagnosis')).toHaveValue('selector');
        expect(await read(reviewPath)).toEqual(draftState);
        if (missed) await expect(page.getByTestId('case-shown-hint')).toContainText(/worker/i);
        const pass = await checkYAML(page, offer.exercise_id, yaml, 4, 4);
        const outcome = delayedMiss ? 'hinted_repair' : 'first_unassisted';
        expect(pass.case).toMatchObject({ outcome, diagnosis: 'selector', hints: draftState.case.hints });
        expect(pass.case.inspected.slice().sort()).toEqual(['endpointslice', 'pods']);
        if (missed) expect(pass.case.hints[0].result_id).toBe(missed.id);
        expect(pass.exercise_id).not.toBe(sourcePass.exercise_id);
        const savedReview = await read(path);
        expect(savedReview).toMatchObject({ outcome, status: 'completed', scheduled_date: accepted.scheduled_date,
          first_result_id: missed?.id ?? pass.id, last_result_id: pass.id });
        await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', outcome);
        await expect(page.getByTestId('followup-outcome')).toContainText(delayedMiss ? /repair.*hint/i : /first.*without.*hint/i);
        const passUrl = page.url();
        await expect(page).toHaveURL(new RegExp('#coach-review/' + offer.id + '/result/' + pass.id + '$'));
        await page.getByTestId('followup-outcome').scrollIntoViewIfNeeded();
        await capture(page, 'service-review-' + outcome + '-' + device);
        await coachApp.restart();
        await page.reload();
        await expect(page).toHaveURL(passUrl);
        await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', outcome);
        await expect(page.getByTestId('exercise-result')).toContainText('manifest checked');
        if (missed) {
          await page.getByTestId('followup-back').click();
          await page.getByTestId('followup-result-' + missed.id).click();
          await expect(page).toHaveURL(new RegExp('#coach-review/' + offer.id + '/result/' + missed.id + '$'));
          await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'miss');
          await expect(page.getByTestId('case-result-hints')).toHaveText('None');
          expect(await read('/exercise-results/' + missed.id)).toEqual(missed);
        }
        const sourceTab = await page.context().newPage();
        await sourceTab.goto(sourceUrl);
        await expect(sourceTab).toHaveURL(sourceUrl);
        await expect(sourceTab.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'hinted_repair');
        await sourceTab.close();
        // Opening a bookmark that changes only the fragment keeps this tab alive.
        // Its rendered diagnosis and result must switch to the original repair too.
        const delayedResultUrl = page.url();
        await page.goto(sourceUrl);
        await expect(page).toHaveURL(sourceUrl);
        await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'hinted_repair');
        await expect(page.getByRole('heading', { level: 1 })).toHaveText(sourcePass.title);
        await page.goBack();
        await expect(page).toHaveURL(delayedResultUrl);
        await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', missed ? 'miss' : outcome);
        await expect(page.getByRole('heading', { level: 1 })).toHaveText(pass.title);
        expect(await read('/exercises/' + serviceCase)).toEqual(sourceWorkspace);
        for (const checked of [sourceMiss, sourcePass, pass, before.checked, policy.repair]) {
          expect(await read('/exercise-results/' + checked.id)).toEqual(checked);
        }
        expect(await read(path)).toEqual(savedReview);
        expect((await read('/coach/followups/' + config.id)).scheduled_date).toBe(config.scheduled_date);
        expect((await read('/coach/followups/' + policy.offer.id)).scheduled_date).toBe(config.scheduled_date);
        expectPlanWithReservations((await read('/study-plan')).plan, before.plan.plan, [config.scheduled_date!, config.scheduled_date!]);
      });
    }

    test('orders delayed NetworkPolicy and configuration reviews while preserving scoped work', async ({ page, coachApp }) => {
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const { before, repaired } = await seedRepairedOwner(page, coachApp.url);
      const config = await read('/coach/followups/' + repaired.id);
      const { offer, repair } = await seedPolicyRepair(page, coachApp.url, true);
      await openMapCoach(page, 'networking-02');
      const card = page.getByTestId('followup-offer');
      await expect(card).toHaveCount(1);
      await expect(card).toHaveAttribute('data-review-id', offer.id);
      await expect(card.getByTestId('followup-evidence')).toHaveText(offer.reason);
      expect(offer.suggested_date).toBe(daysAfter(new Intl.DateTimeFormat('en-CA').format(new Date(repair.checked_at)), 3));
      await card.scrollIntoViewIfNeeded();
      await capture(page, 'network-review-offer-' + device);
      await acceptVisibleOffer(page, offer);
      const repeated = await save('post', '/coach/followups/' + offer.id, {
        command: 'accept', revision: offer.revision, scheduled_date: offer.suggested_date,
      });
      expect(repeated).toMatchObject({ id: offer.id, scheduled_date: offer.suggested_date });
      expect((await read('/coach/followups')).reviews).toHaveLength(2);
      await openMapCoach(page, 'workloads-02');
      await expect(card).toHaveCount(1);
      await expect(card).toHaveAttribute('data-review-id', config.id);
      await acceptVisibleOffer(page, config);
      await page.getByRole('button', { name: 'Study plan', exact: true }).click();
      await expect(page.getByTestId('plan-followup-' + config.id)).toContainText(/configuration/i);
      const policyRow = page.getByTestId('plan-followup-' + offer.id);
      await expect(policyRow).toContainText(/NetworkPolicy/i);
      await policyRow.getByTestId('followup-open-' + offer.id).click();
      const detail = page.getByTestId('followup-detail');
      await expect(detail).toContainText(/NetworkPolicy/i);
      // Put the policy first, then restore the tie while both reviews are due.
      const earlier = daysAfter(config.suggested_date, -1);
      await page.getByTestId('followup-date').fill(earlier);
      await page.getByTestId('followup-reschedule').click();
      await expect(detail.locator('time')).toHaveAttribute('datetime', earlier);

      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      await page.getByTestId('coach-redirect').selectOption('lesson');
      await page.getByTestId('coach-redirect-submit').click();
      await expect(page.getByTestId('coach-action')).toHaveAttribute('data-action', 'lesson');
      const unfinished = (await read(dashboardSession)).session;
      await coachApp.restart(3);
      await signInAfterTimeAdvance(page, coachApp.url);
      await page.getByTestId('dashboard-coach').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'lesson');
      const pending = (await read(dashboardSession)).session;
      expect(pending).toMatchObject({ id: unfinished.id, target_id: unfinished.target_id, due_review: { id: offer.id } });
      await page.getByTestId('coach-switch-review').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      expect((await read(dashboardSession)).session).toMatchObject({ objective_id: 'networking-02', target_id: offer.id });
      await page.getByTestId('coach-defer-review').click();
      await expect(action).toHaveAttribute('data-action', 'lesson');
      await coachApp.restart();
      await page.reload();
      await expect(action).toHaveAttribute('data-action', 'lesson');
      expect((await read(dashboardSession)).session).toMatchObject({ id: unfinished.id, due_review: { id: config.id } });
      expect((await read('/coach/followups/' + offer.id)).scheduled_date).toBe(earlier);
      await page.getByTestId('coach-end').click();
      await page.getByTestId('coach-start').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      expect((await read(dashboardSession)).session.target_id).toBe(offer.id);
      await page.getByTestId('coach-reschedule').click();
      await page.getByTestId('followup-date').fill(config.suggested_date);
      await page.getByTestId('followup-reschedule').click();
      await expect(detail.locator('time')).toHaveAttribute('datetime', config.suggested_date);
      await page.getByTestId('coach-return').click();
      await page.getByTestId('coach-end').click();
      await page.getByTestId('coach-start').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      const tied = (await read(dashboardSession)).session;
      expect(tied.target_id).toBe([offer.id, config.id].sort()[0]);
      await expect(page.getByTestId('coach-reason')).toContainText(config.suggested_date);
      for (const [scope, id] of [['workloads-02', config.id], ['networking-02', offer.id]] as const) {
        await openMapCoach(page, scope);
        // An older open map session may still have an unfinished activity.
        await page.getByTestId('coach-end').click();
        await page.getByTestId('coach-start').click();
        await expect(action).toHaveAttribute('data-action', 'followup');
        expect((await read('/coach?scope=' + scope)).session).toMatchObject({ scope, objective_id: scope, target_id: id });
        await expect(page.getByTestId('coach-switch-review')).toHaveCount(0);
      }
      expectPlanWithReservations((await read('/study-plan')).plan, before.plan.plan, [config.suggested_date, config.suggested_date]);
      expect(await read('/exercise-results/' + repaired.id)).toEqual(repaired);
      expect(await read('/exercise-results/' + repair.id)).toEqual(repair);
      expect((await read('/coach/followups/' + config.id)).scheduled_date).toBe(config.suggested_date);
    });

    for (const retry of [false, true]) {
      test(`NetworkPolicy follow-up ${retry ? 'repairs a missed port' : 'earns a fresh first pass'} and reopens exact evidence`, async ({ page, coachApp }) => {
        await setupOwner(page, coachApp.url);
        const { read, save } = account(page, coachApp.url);
        const { before, reviews: [configuration] } = await seedReviewQueue(page, coachApp.url, [3]);
        const { miss, repair, offer } = await seedPolicyRepair(page, coachApp.url, retry);
        await openMapCoach(page, 'networking-02');
        await acceptVisibleOffer(page, offer);
        await coachApp.restart(4);
        await signInAfterTimeAdvance(page, coachApp.url);

        // Completing the other objective's delayed template must leave the policy fresh.
        await page.getByTestId('dashboard-followup-' + configuration.id).getByTestId('followup-open-' + configuration.id).click();
        await page.getByTestId('followup-enter').click();
        const configPass = await checkYAML(page, configuration.exercise_id, manifest('reporter'));
        const configSnapshot = await read('/coach/followups/' + configuration.id);
        await openMapCoach(page, 'networking-02');
        const action = page.getByTestId('coach-action');
        await expect(action).toHaveAttribute('data-action', 'followup');
        expect((await read(networkSession)).session.target_id).toBe(offer.id);
        await action.click();
        const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
        await expect(page.getByRole('heading', { level: 1 })).toHaveText('Restrict ingress to the metrics Pods');
        await expect(editor).toHaveValue('');
        const route = page.url();
        let failed;
        if (retry) {
          const wrong = delayedPolicy.replace('port: 9090', 'port: 9091');
          failed = await checkYAML(page, offer.exercise_id, wrong, 4, 5);
          expect(failed.feedback.filter((row: { passed: boolean }) => !row.passed)).toMatchObject([{ id: 'ports' }]);
          await expect(page.getByTestId('followup-recommendation')).toContainText(/port/i);
          await page.getByTestId('followup-enter').click();
          await expect(editor).toHaveValue(wrong);
          await expect(page).toHaveURL(route);
          await coachApp.restart();
          await page.reload();
          await expect(editor).toHaveValue(wrong);
          await expect(page.getByTestId('followup-recommendation')).toContainText(/port/i);
          await page.getByTestId('followup-recommendation').scrollIntoViewIfNeeded();
          await capture(page, 'network-review-repair-' + device);
        }
        const pass = await checkYAML(page, offer.exercise_id, delayedPolicy, 5, 5);
        const final = await read('/coach/followups/' + offer.id);
        expect(final).toMatchObject({ status: 'completed', outcome: retry ? 'after_repair' : 'first_unassisted',
          first_result_id: failed?.id ?? pass.id, last_result_id: pass.id });
        expect(pass.id).not.toBe(repair.id);
        const outcome = page.getByTestId('followup-outcome');
        await expect(outcome).toContainText(retry ? /after a repair/i : /first.*without a coach hint/i);
        if (!retry) {
          await outcome.scrollIntoViewIfNeeded();
          await capture(page, 'network-review-pass-' + device);
        }
        await page.getByTestId('followup-back').click();
        const exact = failed ?? pass;
        await page.getByTestId('followup-result-' + exact.id).click();
        const resultRoute = page.url();
        await expect(page).toHaveURL(new RegExp('#coach-review/' + offer.id + '/result/' + exact.id + '$'));
        await coachApp.restart();
        await page.reload();
        await expect(page).toHaveURL(resultRoute);
        await expect(page.getByTestId('exercise-result')).toContainText(/manifest checked/i);
        expect(await read('/coach/followups/' + configuration.id)).toEqual(configSnapshot);
        for (const checked of [before.checked, configPass, miss, repair, exact, pass]) {
          expect(await read('/exercise-results/' + checked.id)).toEqual(checked);
        }
        expect(await read('/study-plan')).toEqual(before.plan);
        let lastReviewId: string = offer.id;
        let lastId: string = pass.id;
        if (!retry) {
          // The same delayed template on a new review earns practice credit after prior exposure.
          const prior = (await read(networkSession)).session;
          await save('post', '/coach/session', { session_id: prior.id, revision: prior.revision, command: 'end' });
          const { offer: later } = await seedPolicyRepair(page, coachApp.url, false);
          lastReviewId = later.id;
          expect(later.id).not.toBe(offer.id);
          await openMapCoach(page, 'networking-02');
          await acceptVisibleOffer(page, later);
          await coachApp.restart(8);
          await signInAfterTimeAdvance(page, coachApp.url);
          const next = page.getByTestId('dashboard-followup-' + later.id);
          await next.getByTestId('followup-open-' + later.id).click();
          await page.getByTestId('followup-enter').click();
          await expect(editor).toHaveValue('');
          const repeat = await checkYAML(page, later.exercise_id, delayedPolicy, 5, 5);
          lastId = repeat.id;
          await expect(page.getByTestId('followup-outcome')).toContainText(/practice check passed/i);
          expect(await read('/coach/followups/' + later.id)).toMatchObject({
            first_result_id: repeat.id, last_result_id: repeat.id, outcome: 'practice_pass',
          });
          expect((await read('/coach/followups/' + offer.id)).outcome).toBe('first_unassisted');
        }
        // Start a new objective-map session after the delayed check.
        const networkDecision = (await read(networkSession)).session;
        if (networkDecision.status === 'active') {
          await save('post', '/coach/session', { command: 'end', session_id: networkDecision.id, revision: networkDecision.revision });
        }
        await openMapCoach(page, 'networking-02');
        await expect(page.getByTestId('coach-objective')).toHaveAttribute('data-objective', 'networking-02');
        const scoped = (await read(networkSession)).session;
        expect(scoped.evidence.every((entry: { objective_id: string }) => entry.objective_id === 'networking-02')).toBe(true);
        const lastOutcome = retry ? 'after_repair' : 'practice_pass';
        expect(scoped.evidence).toEqual(expect.arrayContaining([expect.objectContaining({
          result_id: lastId, review_id: lastReviewId, outcome: lastOutcome, score: 5, total: 5,
        })]));
        const reason = page.getByTestId('coach-reason');
        await expect(reason).toHaveText(scoped.reason);
        await expect(reason).toContainText(/5\/5/);
        await expect(reason).toContainText(retry ? /repair/i : /repeat|practice pass/i);
        if (!retry) {
          expect(scoped.evidence).toEqual(expect.arrayContaining([expect.objectContaining({
            result_id: pass.id, review_id: offer.id, outcome: 'first_unassisted',
          })]));
          const firstLink = page.getByTestId('coach-evidence-result-' + pass.id);
          await firstLink.click();
          await expect(page).toHaveURL(new RegExp('#coach-review/' + offer.id + '/result/' + pass.id));
          await page.getByTestId('coach-return').click();
        }
        const resultLink = page.getByTestId('coach-evidence-result-' + lastId);
        await resultLink.scrollIntoViewIfNeeded();
        await capture(page, 'after-review-' + (retry ? 'repaired-' : 'repeat-') + device);
        await resultLink.click();
        await expect(page).toHaveURL(new RegExp('#coach-review/' + lastReviewId + '/result/' + lastId));
        await expect(page.getByTestId('exercise-result')).toContainText(/manifest checked/i);
        await page.getByTestId('coach-return').click();
        await expect(reason).toHaveText(scoped.reason);
      });
    }

    test('prioritizes overdue reviews in stable order, reschedules and defers only for this session', async ({ page, coachApp }) => {
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const { before, reviews, originalWorkspace } = await seedReviewQueue(page, coachApp.url, [2, 1, 1, 'skip']);
      const [later, a, b, skipped] = reviews;
      const [oldest, tied] = [a, b].sort((left, right) => left.id.localeCompare(right.id));
      const old = (await read('/coach')).session;
      await save('post', '/coach/session', { session_id: old.id, revision: old.revision, command: 'end' });
      await coachApp.restart(5);
      await signInAfterTimeAdvance(page, coachApp.url);
      await page.getByTestId('dashboard-coach').click();
      const action = page.getByTestId('coach-action');
      const reason = page.getByTestId('coach-reason');
      await expect(action).toHaveAttribute('data-action', 'followup');
      let selected = (await read(dashboardSession)).session;
      expect(selected).toMatchObject({ target_id: oldest.id, due_review: { id: oldest.id, scheduled_date: oldest.scheduled_date } });
      await expect(reason).toHaveText(selected.reason);
      expect(selected.reason).toContain(oldest.scheduled_date);
      expect(selected.reason).toMatch(/6\/6/);
      expect(selected.reason).toMatch(/hint/i);
      await capture(page, 'due-oldest-' + device);

      await page.getByTestId('coach-reschedule').click();
      await expect(page).toHaveURL(new RegExp('#coach-review/' + oldest.id + '$'));
      const futureDate = daysAfter(oldest.scheduled_date!, 9);
      await page.getByTestId('followup-date').fill(futureDate);
      const moved = page.waitForResponse(r => r.url().endsWith('/coach/followups/' + oldest.id) && r.request().method() === 'POST');
      await page.getByTestId('followup-reschedule').click();
      expect((await moved).ok()).toBe(true);
      await page.getByTestId('coach-return').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      selected = (await read(dashboardSession)).session;
      expect(selected.target_id).toBe(tied.id);
      const tiedState = await read('/coach/followups/' + tied.id);
      await page.getByTestId('coach-defer-review').click();
      await expect(action).not.toHaveAttribute('data-action', 'followup');
      await coachApp.restart();
      await page.reload();
      await expect(action).not.toHaveAttribute('data-action', 'followup');
      expect((await read(dashboardSession)).session.id).toBe(selected.id);
      expect(await read('/coach/followups/' + tied.id)).toEqual(tiedState);
      await page.getByTestId('coach-end').click();
      await page.getByTestId('coach-start').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      expect((await read(dashboardSession)).session.target_id).toBe(tied.id);

      await action.click();
      await expect(page).toHaveURL(new RegExp('#coach-review/' + tied.id + '/exercise$'));
      const result = await checkYAML(page, tied.exercise_id, manifest('reporter'));
      await expect(page.getByTestId('followup-outcome')).toContainText(/first.*without a coach hint/i);
      await page.getByTestId('coach-return').click();
      await expect(page.getByTestId('coach-last-review-outcome')).toContainText(/first|unassisted/i);
      await expect(action).toHaveAttribute('data-action', 'followup');
      expect((await read(dashboardSession)).session.target_id).toBe(later.id);
      expect(await read('/coach/followups/' + oldest.id)).toMatchObject({ scheduled_date: futureDate, available: false });
      expect(await read('/coach/followups/' + skipped.id)).toMatchObject({ status: 'skipped' });
      expect(await read('/exercise-results/' + result.id)).toEqual(result);
      expect(await read('/exercises/' + original)).toEqual(originalWorkspace);
      expectPlanWithReservations((await read('/study-plan')).plan, before.plan.plan, [futureDate, later.scheduled_date!]);
      expect(await read('/practice-history')).toEqual(before.history);
    });

    test('preserves unfinished work until switching, resumes the missed review and reports the repaired outcome', async ({ page, coachApp }) => {
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const { before, reviews: [review] } = await seedReviewQueue(page, coachApp.url, [3]);
      const active = (await read('/coach')).session;
      await save('post', '/coach/session', { session_id: active.id, revision: active.revision, command: 'redirect', target: 'original' });
      const oldPath = '/exercises/' + original;
      const workspace = await read(oldPath);
      const edited = await save('put', oldPath + '/draft', {
        exercise_revision: 1, revision: workspace.draft.revision, manifest: workspace.draft.manifest + '\n# unfinished saved activity\n',
      });

      await coachApp.restart(5);
      await signInAfterTimeAdvance(page, coachApp.url);
      await openMapCoach(page, 'workloads-02');
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'original');
      const resumed = (await read('/coach')).session;
      expect(resumed).toMatchObject({ id: active.id, action: 'original', target_id: original, due_review: { id: review.id } });
      await expect(page.getByTestId('coach-switch-review')).toBeVisible();
      await page.getByTestId('coach-switch-review').scrollIntoViewIfNeeded();
      await capture(page, 'due-switch-' + device);
      await action.click();
      await expect(page.getByRole('textbox', { name: 'YAML manifest' })).toHaveValue(edited.manifest);
      await page.getByTestId('coach-return').click();
      await page.getByTestId('coach-switch-review').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      await action.click();
      await expect(page).toHaveURL(new RegExp('#coach-review/' + review.id + '/exercise$'));
      const wrong = manifest('reporter').replace('key: export-token', 'key: old-token');
      const failed = await checkYAML(page, review.exercise_id, wrong, 5);
      await expect(page.getByTestId('followup-recommendation')).toContainText(/key/i);
      await page.getByTestId('coach-return').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      const missed = (await read('/coach')).session;
      expect(missed).toMatchObject({ id: active.id, target_id: review.id, due_review: { id: review.id, status: 'needs_repair' } });
      await expect(page.getByTestId('coach-review-recommendation')).toContainText(/key/i);
      await coachApp.restart();
      await page.reload();
      await expect(action).toHaveAttribute('data-action', 'followup');
      expect((await read('/coach')).session).toEqual(missed);
      await action.click();
      await expect(page.getByRole('textbox', { name: 'YAML manifest' })).toHaveValue(wrong);
      const passed = await checkYAML(page, review.exercise_id, manifest('reporter'));
      await page.getByTestId('coach-return').click();
      await expect(page.getByTestId('coach-last-review-outcome')).toContainText(/repair/i);
      await expect(action).not.toHaveAttribute('data-action', 'followup');
      await capture(page, 'due-outcome-' + device);
      expect((await read('/coach')).session.last_review).toMatchObject({ id: review.id, result_id: passed.id, outcome: 'after_repair' });
      expect((await read(oldPath)).draft).toEqual(edited);
      expect(await read('/exercise-results/' + failed.id)).toEqual(failed);
      expect(await read('/exercise-results/' + before.checked.id)).toEqual(before.checked);
      expect(await read('/study-plan')).toEqual(before.plan);
      expect(await read('/practice-history')).toEqual(before.history);
    });
  });
}
