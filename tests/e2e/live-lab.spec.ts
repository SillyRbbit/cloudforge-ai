import { devices, type Page } from '@playwright/test';
import { test, expect } from './coach-fixture';
import { preflightWithoutCluster, seedStorageObservations, seedSyntheticObservations } from './live-lab-operator';

const collection = '/api/v1/live-lab/runs';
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
