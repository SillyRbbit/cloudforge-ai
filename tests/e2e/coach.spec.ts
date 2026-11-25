import { devices, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { test, expect } from './coach-fixture';

const original = 'cka-secret-deployment';
const variation = 'cka-secret-deployment-transfer';
const lesson = 'cka-application-configuration';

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
  const wrong = manifest('api').replace('key: api-token', 'key: API_TOKEN');
  const draft = await save('put', path + '/draft', { exercise_revision: 1, revision: 0, manifest: wrong });
  const checked = await save('post', path + '/check', { exercise_revision: 1, draft_revision: draft.revision });
  expect(checked.score).toBe(5);
  const edited = wrong + '# my subsequent edit before coaching\n';
  await save('put', path + '/draft', { exercise_revision: 1, revision: draft.revision, manifest: edited });
  return { edited, checked, plan: await read('/study-plan'), history: await read('/practice-history') };
}

async function checkYAML(page: Page, id: string, yaml: string, score = 6) {
  await page.getByRole('textbox', { name: 'YAML manifest', exact: true }).fill(yaml);
  const checked = page.waitForResponse(r => r.url().endsWith('/exercises/' + id + '/check') && r.request().method() === 'POST');
  await page.getByRole('button', { name: 'Check manifest', exact: true }).click();
  const response = await checked;
  expect(response.ok()).toBe(true);
  const result = await response.json();
  expect(result).toMatchObject({ score, total: 6, manifest: yaml, label: 'manifest checked' });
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

async function signInAfterTimeAdvance(page: Page, url: string) {
  await page.goto(url);
  await page.getByLabel('Email', { exact: true }).fill('coach@cloudforge.test');
  await page.getByLabel('Password', { exact: true }).fill('Local-coach-fixture-only!');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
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
        await page.getByTestId('dashboard-coach').click();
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
        expect((await read('/study-plan')).plan).toEqual(before.plan.plan);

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
      let selected = (await read('/coach')).session;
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
      selected = (await read('/coach')).session;
      expect(selected.target_id).toBe(tied.id);
      const tiedState = await read('/coach/followups/' + tied.id);
      await page.getByTestId('coach-defer-review').click();
      await expect(action).not.toHaveAttribute('data-action', 'followup');
      await coachApp.restart();
      await page.reload();
      await expect(action).not.toHaveAttribute('data-action', 'followup');
      expect((await read('/coach')).session.id).toBe(selected.id);
      expect(await read('/coach/followups/' + tied.id)).toEqual(tiedState);
      await page.getByTestId('coach-end').click();
      await page.getByTestId('coach-start').click();
      await expect(action).toHaveAttribute('data-action', 'followup');
      expect((await read('/coach')).session.target_id).toBe(tied.id);

      await action.click();
      await expect(page).toHaveURL(new RegExp('#coach-review/' + tied.id + '/exercise$'));
      const result = await checkYAML(page, tied.exercise_id, manifest('reporter'));
      await expect(page.getByTestId('followup-outcome')).toContainText(/first.*without a coach hint/i);
      await page.getByTestId('coach-return').click();
      await expect(page.getByTestId('coach-last-review-outcome')).toContainText(/first|unassisted/i);
      await expect(action).toHaveAttribute('data-action', 'followup');
      expect((await read('/coach')).session.target_id).toBe(later.id);
      expect(await read('/coach/followups/' + oldest.id)).toMatchObject({ scheduled_date: futureDate, available: false });
      expect(await read('/coach/followups/' + skipped.id)).toMatchObject({ status: 'skipped' });
      expect(await read('/exercise-results/' + result.id)).toEqual(result);
      expect(await read('/exercises/' + original)).toEqual(originalWorkspace);
      expect(await read('/study-plan')).toEqual(before.plan);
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
      await page.getByTestId('dashboard-coach').click();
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
