import { devices, type Page } from '@playwright/test';
import { test, expect } from './coach-fixture';
import { preflightWithoutCluster, seedPracticalObservations, seedStorageObservations, seedSyntheticObservations, seedUnavailablePracticalAdapter } from './live-lab-operator';

const collection = '/api/v1/live-lab/runs';
const practicalAdapter = { adapter_id: 'cka-kubernetes-practical', adapter_revision: 1, adapter_available: true };
const adapterLabel = 'Lab adapter · cka-kubernetes-practical · Revision 1';
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });

async function setupOwner(page: Page, url: string) {
  await page.goto(url);
  await page.getByLabel('Display name', { exact: true }).fill('Lab learner');
  await page.getByLabel('Email', { exact: true }).fill('lab@example.test');
  await page.getByLabel('Password', { exact: true }).fill('Private-lab-fixture-only!');
  await button(page, 'Create account').click();
  await expect(page.getByTestId('dashboard-coach')).toBeVisible();
}

async function startFrom(page: Page, url: string, route: string) {
  await page.goto(url + route);
  await button(page, 'Open live Kubernetes lab').click();
  const created = page.waitForResponse(r => new URL(r.url()).pathname === collection && r.request().method() === 'POST');
  await button(page, 'Start live lab').click();
  const response = await created;
  expect(response.ok(), await response.text()).toBe(true);
  const run = await response.json();
  await expect(page).toHaveURL(url + '/#live-lab/' + run.id);
  expect(run).toMatchObject({ status: 'active', next_stage: 'preflight', preparation_status: 'needed', events: [] });
  await expect(page.getByRole('heading', { name: 'Prepare this run’s namespace' })).toBeVisible();
  await expect(page.getByLabel('Local runner command')).toHaveText(`.venv/bin/python scripts/cka-live-lab.py ${run.id} prepare`);
  return run;
}

async function readRun(page: Page, url: string, id: string) {
  const response = await page.request.get(url + collection + '/' + id);
  expect(response.ok(), await response.text()).toBe(true);
  return response.json();
}

async function openEvent(page: Page, runUrl: string, index: number, eventId: string) {
  await button(page, 'Open observation ' + index).click();
  await expect(page).toHaveURL(runUrl + '/' + eventId);
}

async function diagnose(page: Page, runId: string, choice: string) {
  await page.getByRole('radio', { name: choice, exact: true }).check();
  const posted = page.waitForResponse(r => new URL(r.url()).pathname === collection + '/' + runId + '/diagnosis'
    && r.request().method() === 'POST');
  await button(page, 'Save diagnosis').click();
  const response = await posted;
  expect(response.ok(), await response.text()).toBe(true);
  return response.json();
}

for (const mobile of [false, true]) {
  test.describe(mobile ? 'mobile live Kubernetes lab' : 'desktop live Kubernetes lab', () => {
    test.use(mobile
      ? { isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent, viewport: { width: 390, height: 844 } }
      : { viewport: { width: 1440, height: 900 } });

    test('records a real blocked local preflight and reopens the exact observation after both services restart',
      { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
        const { url, databasePath } = coachApp;
        await setupOwner(page, url);
        const run = await startFrom(page, url, '/#course');
        const runUrl = page.url();
        preflightWithoutCluster(databasePath, run.id);
        await button(page, 'Refresh observations').click();
        const blocked = await readRun(page, url, run.id);
        expect(blocked).toMatchObject({ status: 'active', next_stage: 'preflight' });
        expect(blocked.events).toHaveLength(1);
        const event = blocked.events[0];
        expect(event).toMatchObject({ stage: 'preflight', status: 'blocked' });
        expect(event.reason).toBe('prerequisites');
        await openEvent(page, runUrl, 1, event.id);
        const eventUrl = page.url();
        await expect(page.getByRole('article', { name: 'Saved lab record' })).toContainText('Blocked check');
        await expect(page.getByRole('radio')).toHaveCount(0);
        await coachApp.restartApp();
        await page.goto(eventUrl);
        await expect(page).toHaveURL(eventUrl);
        await expect(page.getByRole('article', { name: 'Saved lab record' })).toContainText('Blocked check');
        expect(await readRun(page, url, run.id)).toEqual(blocked);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.screenshot({ path: testInfo.outputPath('blocked-preflight.png') });
        await page.goto(url + '/#history');
        await button(page, 'Open live Kubernetes lab').click();
        await expect(button(page, 'Start another live lab')).toHaveCount(0);
        await button(page, 'Resume live lab').click();
        await expect(page).toHaveURL(runUrl);
        await openEvent(page, runUrl, 1, event.id);
      });

    test('times a practical across restart and preserves a hinted partial result beside a distinct retry',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
        const { url, databasePath } = coachApp;
        await setupOwner(page, url);
        await button(page, 'Open CKA course').click();
        await button(page, 'Open timed live practical').click();
        await button(page, 'Start timed practical').click();
        await expect(page).toHaveURL(/#live-practical\/[a-f0-9-]+$/);
        const runUrl = page.url();
        const id = runUrl.split('/').at(-1)!;
        const original = await readRun(page, url, id);
        expect(original.practical).toMatchObject({ ...practicalAdapter, state: 'preparing', result: null, hint: null, deadline_at: null });
        const ticket = page.getByRole('region', { name: 'Practical ticket' });
        await expect(ticket).toContainText(original.practical.ticket);
        await expect(ticket.getByText(adapterLabel, {exact: true})).toBeVisible();
        for (const criterion of original.practical.success_criteria) await expect(ticket).toContainText(criterion);
        await expect(page.getByRole('region', { name: 'Practical assessment result' })).toHaveCount(0);
        seedPracticalObservations(databasePath, id, ['preflight', 'setup']);
        await button(page, 'Refresh observations').click();
        await expect(page.getByRole('timer')).toBeVisible();
        const running = await readRun(page, url, id);
        expect(Date.parse(running.practical.deadline_at) - Date.parse(running.practical.started_at)).toBe(20 * 60_000);
        const deadline = ticket.locator('time');
        await coachApp.restartApp();
        await page.reload();
        await expect(page.getByRole('timer')).toBeVisible();
        await expect(page).toHaveURL(runUrl);
        await expect(ticket.getByText(adapterLabel, {exact: true})).toBeVisible();
        await expect(deadline).toHaveAttribute('datetime', running.practical.deadline_at);
        expect(await readRun(page, url, id)).toEqual({
          ...running, practical: {...running.practical, server_now: expect.any(String)},
        });
        await button(page, 'Request a hint').click();
        await expect(ticket).toContainText('Saved hint');
        seedPracticalObservations(databasePath, id, ['submit'], 'policy');
        await button(page, 'Refresh observations').click();
        await button(page, 'Review submitted result').click();
        const checked = await readRun(page, url, id);
        const result = checked.practical.result;
        expect(result).toMatchObject({ outcome: 'miss', score: 2, total: 3 });
        expect(checked.practical.assisted).toBe(true);
        const resultUrl = runUrl + '/' + result.event_id;
        await expect(page).toHaveURL(resultUrl);
        const grade = page.getByRole('region', { name: 'Practical assessment result' });
        await expect(grade).toContainText('Worker isolation · Missed');
        const failed = result.requirements.find((row: { passed: boolean }) => !row.passed);
        await expect(grade).toContainText(failed.feedback);
        await button(page, 'Review worker isolation lesson').click();
        await expect(page).toHaveURL(new RegExp('#lesson/' + failed.review_lesson_id + '$'));
        seedPracticalObservations(databasePath, id, ['cleanup']);
        const historical = await readRun(page, url, id);
        await page.goto(url + '/#live-practical');
        await button(page, 'Start another practical').click();
        await expect(page).toHaveURL(/#live-practical\/[a-f0-9-]+$/);
        const retryUrl = page.url();
        const retry = await readRun(page, url, retryUrl.split('/').at(-1)!);
        expect(retry.practical.variant).not.toBe(original.practical.variant);
        await expect(button(page, 'Refresh observations')).toBeVisible();
        seedPracticalObservations(databasePath, retry.id, ['preflight', 'setup', 'submit', 'cleanup']);
        await button(page, 'Refresh observations').click();
        await button(page, 'Review submitted result').click();
        await expect(grade).toContainText('Retry pass');
        await expect(grade).toContainText('3 / 3 requirements met');
        await coachApp.restartApp();
        await page.goto(url + '/#history');
        const history = page.getByRole('region', { name: 'Timed live practical history' });
        await history.getByRole('button', { name: 'Review result 1' }).click();
        await expect(page).toHaveURL(resultUrl);
        await expect(grade).toContainText(failed.feedback);
        const record = page.getByRole('article', {name: 'Saved practical record'});
        await expect(record.getByText(adapterLabel, {exact: true})).toBeVisible();
        expect(await readRun(page, url, id)).toEqual(historical);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      });

    test('reopens observations but offers no terminal action for an unavailable adapter revision',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
        const { url, databasePath } = coachApp;
        await setupOwner(page, url);
        await page.goto(url + '/#live-practical');
        await button(page, 'Start timed practical').click();
        await expect(page).toHaveURL(/#live-practical\/[a-f0-9-]+$/);
        const runUrl = page.url();
        const id = runUrl.split('/').at(-1)!;
        seedPracticalObservations(databasePath, id, ['preflight', 'setup']);
        const before = await readRun(page, url, id);
        seedUnavailablePracticalAdapter(databasePath, id);
        await coachApp.restartApp();
        await page.reload();
        const ticket = page.getByRole('region', { name: 'Practical ticket' });
        await expect(ticket).toContainText('Lab adapter · cka-kubernetes-practical · Revision 999');
        await expect(ticket.locator('time')).toHaveAttribute('datetime', before.practical.deadline_at);
        await expect(page.getByText(/requires its recorded lab adapter to continue/)).toBeVisible();
        await expect(page.getByRole('region', { name: 'Current practical step' })).toHaveCount(0);
        await expect(button(page, 'Request a hint')).toHaveCount(0);
        await expect(page.getByRole('timer')).toHaveCount(0);
        const setup = before.events.find((e: {stage: string}) => e.stage === 'setup');
        await button(page, 'Open starting evidence').click();
        await expect(page).toHaveURL(runUrl + '/' + setup.id);
        await expect(page.getByRole('article', {name: 'Saved practical record'})).toContainText('Revision 999');
        const reopened = await readRun(page, url, id);
        expect(reopened.events).toEqual(before.events);
        expect(reopened.practical).toMatchObject({ adapter_available: false, adapter_revision: 999, result: null });
      });

    test('distinguishes a first unassisted practical and enforces expiry on a fresh retry',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
        const { url, databasePath } = coachApp;
        await setupOwner(page, url);
        await page.goto(url + '/#live-practical');
        await button(page, 'Start timed practical').click();
        await expect(page).toHaveURL(/#live-practical\/[a-f0-9-]+$/);
        const firstId = page.url().split('/').at(-1)!;
        await expect(button(page, 'Refresh observations')).toBeVisible();
        seedPracticalObservations(databasePath, firstId, ['preflight', 'setup', 'submit', 'cleanup']);
        await button(page, 'Refresh observations').click();
        await button(page, 'Review submitted result').click();
        const grade = page.getByRole('region', { name: 'Practical assessment result' });
        await expect(grade).toContainText('First unassisted pass');
        await page.goto(url + '/#live-practical');
        await button(page, 'Start another practical').click();
        await expect(page).toHaveURL(/#live-practical\/[a-f0-9-]+$/);
        const retryUrl = page.url();
        const id = retryUrl.split('/').at(-1)!;
        seedPracticalObservations(databasePath, id, ['preflight', 'setup']);
        await button(page, 'Refresh observations').click();
        await expect(page.getByRole('timer')).toBeVisible();
        await coachApp.restart(1);
        await page.reload();
        await page.getByLabel('Email', { exact: true }).fill('lab@example.test');
        await page.getByLabel('Password', { exact: true }).fill('Private-lab-fixture-only!');
        await button(page, 'Sign in').click();
        await expect(button(page, 'Sign out')).toBeVisible();
        await page.goto('about:blank');
        await page.goto(retryUrl);
        await expect(page.getByText('Time expired', { exact: true })).toBeVisible();
        await expect(page.getByRole('region', {name: 'Current practical step'})).toContainText(id + ' cleanup');
        await expect(button(page, 'Review submitted result')).toHaveCount(0);
        const expired = await readRun(page, url, id);
        expect(expired.practical.result).toBeNull();
        const expiry = expired.events.find((event: {status: string}) => event.status === 'expired');
        await button(page, 'Open deadline reached').click();
        await expect(page).toHaveURL(retryUrl + '/' + expiry.id);
        await button(page, 'Coach me from my live practical').click();
        const bookmark = retryUrl + '/' + expiry.id + '/coach';
        await expect(page).toHaveURL(bookmark);
        const coaching = page.getByRole('region', { name: 'Practical coaching' });
        await expect(coaching).toContainText(/ungraded|no grad/i);
        await expect(coaching.getByRole('button', { name: /Open (guided Service|storage persistence|NetworkPolicy)/ })).toHaveCount(0);
        await coachApp.restartApp();
        await page.goto(bookmark);
        await expect(coaching).toContainText(/ungraded|no grad/i);
        expect(await readRun(page, url, id)).toEqual(expired);
        expect((await readRun(page, url, firstId)).practical.result.outcome).toBe('first_unassisted');
        await button(page, 'Sign out').click();
        await expect(button(page, 'Sign in')).toBeVisible();
        await page.goto(bookmark);
        await page.getByLabel('Email', { exact: true }).fill('lab@example.test');
        await page.getByLabel('Password', { exact: true }).fill('Private-lab-fixture-only!');
        await button(page, 'Sign in').click();
        await expect(coaching).toContainText(/ungraded|no grad/i);
        await expect(page).toHaveURL(bookmark);
      });

    test('opens the storage lab from the course, lesson and map and preserves a synthetic replacement miss through a repaired retry',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
        const { url, databasePath } = coachApp;
        await setupOwner(page, url);
        for (const entry of ['/#course', '/#lesson/cka-storage', '/#objectives']) {
          await page.goto('about:blank');
          await page.goto(url + entry);
          await button(page, 'Open live storage lab').click();
          await expect(page).toHaveURL(url + '/#storage-lab');
          await expect(page.getByRole('heading', { name: 'Prove data survives Pod replacement' })).toBeVisible();
        }
        const created = page.waitForResponse(r => new URL(r.url()).pathname === collection && r.request().method() === 'POST');
        await button(page, 'Start live lab').click();
        const run = await (await created).json();
        const runUrl = url + '/#storage-lab/' + run.id;
        await expect(page).toHaveURL(runUrl);
        expect(run).toMatchObject({ lab_type: 'storage-03', preparation_status: 'needed' });
        seedStorageObservations(databasePath, run.id, ['preflight', 'write', 'missing_backing']);
        await button(page, 'Refresh observations').click();
        await expect(page.getByText('Check blocked', { exact: true })).toBeVisible();
        await button(page, 'Inspect blocked check').click();
        const missedUrl = page.url();
        const article = page.getByRole('article', { name: 'Saved lab record' });
        await expect(article).toContainText('The backing directory was missing');
        const miss = (await readRun(page, url, run.id)).events.at(-1);
        expect(missedUrl).toBe(runUrl + '/' + miss.id);
        await coachApp.restartApp();
        await page.goto(missedUrl);
        await expect(article).toContainText('Blocked check');
        await button(page, '← Back to saved run').click();
        await expect(page.getByLabel('Current lab step')).toContainText(run.id + ' replace');

        seedStorageObservations(databasePath, run.id, ['replace', 'cleanup']);
        await button(page, 'Refresh observations').click();
        const passed = await readRun(page, url, run.id);
        expect(passed).toMatchObject({ lab_type: 'storage-03', status: 'passed', next_stage: null });
        expect(passed.events[2]).toEqual(miss);
        const written = passed.events[1].fields;
        const replaced = passed.events[3].fields;
        expect(replaced).toMatchObject({ marker: written.marker, claim_uid: written.claim_uid, pv_uid: written.pv_uid,
          backing_id: written.backing_id, writer_removed: true, writer_uid: written.writer_uid });
        expect(replaced.reader_uid).not.toBe(replaced.writer_uid);
        await coachApp.restartApp();
        await page.goto(url + '/#history');
        const history = page.getByRole('region', { name: 'Live storage lab history' });
        await history.getByRole('button', { name: 'Open saved run', exact: true }).click();
        await expect(page).toHaveURL(runUrl);
        await openEvent(page, runUrl, 4, passed.events[3].id);
        await expect(article).toContainText('recovered the saved marker');
        for (const field of ['marker', 'claim_uid', 'pv_uid', 'writer_uid', 'reader_uid', 'backing_id']) {
          await expect(article.getByText(replaced[field], { exact: true })).toBeVisible();
        }
        await page.goto(runUrl + '/' + passed.events[4].id);
        await expect(article.getByText('Observed backing directory disposition', { exact: true }).locator('..')).toContainText('removed');
        await expect(article.getByText('Observed volume disposition', { exact: true }).locator('..')).toContainText('deleted');
        expect(await readRun(page, url, run.id)).toEqual(passed);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      });

    test('reopens a synthetic QA transcript with an incorrect diagnosis, a retry and recorded cleanup',
      { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
        const { url, databasePath } = coachApp;
        await setupOwner(page, url);
        const run = await startFrom(page, url, '/#lesson/cka-service-selectors');
        const runUrl = page.url();
        seedSyntheticObservations(databasePath, run.id, ['preflight', 'deploy', 'baseline', 'fault']);
        await button(page, 'Refresh observations').click();
        const wrong = await diagnose(page, run.id, 'Ingress policy exclusion');
        expect(wrong).toMatchObject({ status: 'active', next_stage: 'diagnose' });
        const miss = wrong.events.at(-1);
        expect(miss).toMatchObject({ stage: 'diagnose', status: 'answered', fields: { choice: 'policy_exclusion', correct: false } });
        await page.goto(runUrl);
        const fixed = await diagnose(page, run.id, 'Service selector mismatch');
        expect(fixed).toMatchObject({ status: 'active', next_stage: 'repair' });
        expect(fixed.events).toHaveLength(6);
        expect(fixed.events[5].fields).toMatchObject({ choice: 'selector_mismatch', correct: true });
        seedSyntheticObservations(databasePath, run.id, ['repair', 'recovery', 'cleanup']);
        await button(page, 'Refresh observations').click();
        const completed = await readRun(page, url, run.id);
        expect(completed).toMatchObject({ status: 'passed', next_stage: null });
        const last = completed.events.at(-1);
        expect(last).toMatchObject({ stage: 'cleanup', status: 'verified' });
        await openEvent(page, runUrl, completed.events.length, last.id);
        const cleanupUrl = page.url();
        await coachApp.restartApp();
        await page.goto(cleanupUrl);
        await expect(page).toHaveURL(cleanupUrl);
        const record = page.getByRole('article', { name: 'Saved lab record' });
        await expect(record).toContainText('Live cluster evidence');
        await expect(record.getByText('Run-owned objects remaining', { exact: true }).locator('..')).toContainText('0');
        await expect(record.getByText('Training namespace retained', { exact: true }).locator('..')).toContainText('Yes');
        expect(await readRun(page, url, run.id)).toEqual(completed);
        await page.screenshot({ path: testInfo.outputPath('synthetic-cleanup-transcript.png') });
        await page.goto(runUrl);
        await openEvent(page, runUrl, 8, completed.events[7].id);
        await expect(record).toContainText('Prove that access recovered');
        await expect(record.getByText('Ready endpoints', { exact: true }).locator('..')).toContainText('2');
        await expect(record.getByText('Reporting client response', { exact: true }).locator('..')).toContainText('summary');
        await expect(record.getByText('Worker connection denied', { exact: true }).locator('..')).toContainText('Yes');
        await page.goto(runUrl);
        await button(page, 'Open diagnosis 5').click();
        await expect(page).toHaveURL(runUrl + '/' + miss.id);
        await expect(page.getByRole('main')).toContainText(/policy|ingress/i);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.goto(url + '/#live-lab');
        const created = page.waitForResponse(r => new URL(r.url()).pathname === collection && r.request().method() === 'POST');
        await button(page, 'Start another live lab').click();
        const next = await (await created).json();
        expect(next.id).not.toBe(run.id);
        expect(next.namespace).not.toBe(run.namespace);
        await expect(page).toHaveURL(url + '/#live-lab/' + next.id);
        await expect(page.getByLabel('Local runner command')).toContainText(next.id + ' prepare');
        await page.goto(url + '/#live-lab');
        await expect(button(page, 'Start another live lab')).toHaveCount(0);
        await button(page, 'Resume live lab').click();
        await expect(page).toHaveURL(url + '/#live-lab/' + next.id);
        expect(await readRun(page, url, run.id)).toEqual(completed);
      });
  });
}
