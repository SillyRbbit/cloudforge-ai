import { devices, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { test, expect } from './coach-fixture';

const original = 'cka-secret-deployment';
const variation = 'cka-secret-deployment-transfer';
const lesson = 'cka-application-configuration';

function manifest(worker: boolean) {
  const app = worker ? 'worker' : 'api';
  const name = worker ? 'worker-credentials' : 'app-credentials';
  const key = worker ? 'queue-token' : 'api-token';
  const variable = worker ? 'QUEUE_TOKEN' : 'APP_TOKEN';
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
  async function save(method: 'post' | 'put', path: string, data: object, extra: Record<string, string> = {}) {
    const session = await read('/auth/session');
    const response = await page.request[method](url + '/api/v1' + path, {
      headers: { Origin: url, 'X-CSRF-Token': session.csrf_token, ...extra }, data,
    });
    expect(response.ok(), path + ' ' + await response.text()).toBe(true);
    return response.json();
  }
  return { read, save };
}

async function seedDisagreement(page: Page, url: string) {
  const { read, save } = account(page, url);
  let quiz = await save('post', '/attempts', { lesson_id: lesson }, { 'Idempotency-Key': crypto.randomUUID() });
  const answers = [
    'A ConfigMap for the log level and a Secret for the token',
    'name APP_LOG_LEVEL with configMapKeyRef name app-settings and key LOG_LEVEL',
    'Provision the intended Secret and key in study',
    'Move the APP_TOKEN env entry from metrics to api',
    'Change secretKeyRef.key to api-token',
  ];
  for (const [i, item] of quiz.questions.entries()) {
    const option = item.options.find((o: {text: string}) => o.text === answers[i]);
    quiz = await save('put', `/attempts/${quiz.id}/responses/${item.id}`, { option_id: option.id, revision: quiz.revision });
  }
  const result = await save('post', '/attempts/' + quiz.id + '/submit', {});
  expect(result.score).toBe(5);
  const date = new Date().toISOString().slice(0, 10);
  const { plan } = await save('put', '/study-plan', { weekly_minutes: 90, start_date: date, revision: null });
  await save('post', '/study-plan/reviews', { scheduled_date: date, revision: plan.revision, attempt_id: quiz.id });
  const path = '/exercises/' + original;
  const wrong = manifest(false).replace('key: api-token', 'key: API_TOKEN');
  const draft = await save('put', path + '/draft', { exercise_revision: 1, revision: 0, manifest: wrong });
  const checked = await save('post', path + '/check', { exercise_revision: 1, draft_revision: draft.revision });
  expect(checked.score).toBe(5);
  const edited = wrong + '# my subsequent edit before coaching\n';
  await save('put', path + '/draft', { exercise_revision: 1, revision: draft.revision, manifest: edited });
  return { edited, checked, plan: await read('/study-plan'), history: await read('/practice-history') };
}

async function checkYAML(page: Page, id: string, yaml: string) {
  await page.getByRole('textbox', { name: 'YAML manifest', exact: true }).fill(yaml);
  const checked = page.waitForResponse(r => r.url().endsWith('/exercises/' + id + '/check') && r.request().method() === 'POST');
  await page.getByRole('button', { name: 'Check manifest', exact: true }).click();
  const response = await checked;
  expect(response.ok()).toBe(true);
  const result = await response.json();
  expect(result).toMatchObject({ score: 6, total: 6, manifest: yaml, label: 'manifest checked' });
  await expect(page.getByTestId('exercise-result')).toBeVisible();
  return result;
}

async function capture(page: Page, name: string) {
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await mkdir('work', { recursive: true });
  await page.screenshot({ path: `work/coach-${name}.png`, animations: 'disabled' });
}

for (const device of ['desktop', 'mobile'] as const) {
  test.describe(`${device} coaching`, () => {
    test.use(device === 'mobile'
      ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('a new owner gets a diagnostic and can redirect or end the session', async ({ page, coachApp }) => {
      await setupOwner(page, coachApp.url);
      await page.getByTestId('dashboard-coach').click();
      const action = page.getByTestId('coach-action');
      await expect(action).toHaveAttribute('data-action', 'diagnostic');
      const { read } = account(page, coachApp.url);
      const { session } = await read('/coach');
      await expect(page.getByTestId('coach-reason')).toHaveText(session.reason);
      expect(session.reason).toMatch(/no |first|yet/i);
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
      expect((await read('/coach')).session).toMatchObject({ id: session.id, status: 'ended', hints_shown: 0 });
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
      const repaired = await checkYAML(page, original, manifest(false));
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
      await checkYAML(page, variation, manifest(true));
      await page.getByTestId('coach-return').click();
      const outcome = page.getByTestId('coach-transfer-outcome');
      await expect(outcome).toContainText(/first check passed without a hint/i);
      await outcome.scrollIntoViewIfNeeded();
      await capture(page, 'outcome-' + device);
      expect((await read('/coach')).session).toMatchObject({
        id: session.id, repair_outcome: 'assisted', transfer_outcome: 'first_unassisted', hints_shown: 1,
      });
      expect(await read('/study-plan')).toEqual(before.plan);
      expect(await read('/practice-history')).toEqual(before.history);
      expect(await read('/exercise-results/' + before.checked.id)).toEqual(before.checked);
      expect(await read('/exercise-results/' + repaired.id)).toEqual(repaired);
    });
  });
}
