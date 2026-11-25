import { devices, type Page } from '@playwright/test';
import { test, expect } from './coach-fixture';

const entry = 'Predict and check my Kustomize overlay';
const lesson = 'cka-package-components';
const runs = '/api/v1/overlay/runs';
const summaryMiss = { replicas: 1, config_map: 'generated', key: 'MODE' };
const summaryCorrect = { ...summaryMiss, replicas: 2 };

async function setupOwner(page: Page, url: string) {
  await page.goto(url);
  await page.getByLabel('Display name', { exact: true }).fill('Overlay learner');
  await page.getByLabel('Email', { exact: true }).fill('overlay@example.test');
  await page.getByLabel('Password', { exact: true }).fill('Private-overlay-fixture-only!');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await expect(page.getByTestId('dashboard-coach')).toBeVisible();
}

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });

async function action(page: Page, name: string, path: string, method = 'POST') {
  const pending = page.waitForResponse(r => new URL(r.url()).pathname === path && r.request().method() === method);
  await button(page, name).click();
  const res = await pending;
  expect(res.ok(), await res.text()).toBe(true);
  return res.json();
}

async function summaryPrediction(page: Page, replicas: number) {
  await page.getByLabel('Replica count', { exact: true }).fill(String(replicas));
  await page.getByRole('combobox', { name: 'ConfigMap source', exact: true }).selectOption('generated');
  await page.getByLabel('ConfigMap key', { exact: true }).fill('MODE');
}

async function readRun(page: Page, url: string, id: string) {
  const res = await page.request.get(url + runs + '/' + id);
  expect(res.ok()).toBe(true);
  return res.json();
}

for (const mobile of [false, true]) {
  const device = mobile ? 'mobile' : 'desktop';
  test.describe(device + ' Kustomize predictions', () => {
    test.use(mobile
      ? { isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent, viewport: { width: 390, height: 844 } }
      : { viewport: { width: 1440, height: 900 } });

    test('resumes the saved prediction, hinted repair and fresh follow-up after both services restart',
      { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
        const { url } = coachApp;
        await setupOwner(page, url);
        await page.goto(url + '/#lesson/' + lesson);
        const summary = await action(page, entry, runs);
        const summaryPath = runs + '/' + summary.id;
        const summaryUrl = url + '/#overlay/' + summary.id;
        await expect(page).toHaveURL(summaryUrl);
        await summaryPrediction(page, 1);
        const saved = await action(page, 'Save prediction', summaryPath + '/draft', 'PUT');
        expect(saved.prediction).toMatchObject(summaryMiss);
        expect(saved.results).toHaveLength(0);
        await coachApp.restartApp();
        await page.goto(summaryUrl);
        await expect(page.getByLabel('Replica count', { exact: true })).toHaveValue('1');
        await expect(page.getByRole('combobox', { name: 'ConfigMap source', exact: true })).toHaveValue('generated');
        await expect(page.getByLabel('ConfigMap key', { exact: true })).toHaveValue('MODE');
        expect(await readRun(page, url, summary.id)).toEqual(saved);

        const missed = await action(page, 'Check prediction', summaryPath + '/check');
        const first = missed.results[0];
        const resultUrl = summaryUrl + '/' + first.id;
        await expect(page).toHaveURL(resultUrl);
        expect(first).toMatchObject({ passed: false, outcome: 'miss', prediction: summaryMiss });
        expect(first.observation).toMatch(/replica/i);
        await expect(page.getByText(first.observation, { exact: true })).toBeVisible();
        const evidence = page.getByRole('region', { name: 'Rendered evidence' });
        await expect(evidence).toContainText('REPORT_MODE');
        await expect(evidence).toContainText('report-settings-');
        await expect(page.getByText('local render verified', { exact: true })).toBeVisible();
        expect(first.label).toBe('local render verified');
        const rendered = first.evidence.summary;
        expect(rendered).toMatchObject({ namespace: 'reporting', replicas: 2, key: 'MODE', value: 'summary' });
        expect(rendered.config_map).toMatch(/^report-settings-[a-z0-9]+$/);
        expect(rendered.reference_name).toBe(rendered.config_map);
        expect(rendered.manifest_yaml).toContain(rendered.config_map);
        expect(first.fixture_revision).toBe(saved.fixture_revision);
        expect(first.evidence.detail).toBeNull();
        expect(first.evidence.kubectl_version).toBeTruthy();
        expect(first.evidence.kustomize_version).toBeTruthy();
        const hinted = await action(page, 'Show targeted hint', summaryPath + '/hint');
        expect(hinted.results[0].hint).toMatch(/replica/i);
        await expect(page.getByText(hinted.results[0].hint, { exact: true })).toBeVisible();
        await button(page, 'Retry prediction').click();
        await page.getByLabel('Replica count', { exact: true }).fill('2');
        const repaired = await action(page, 'Check prediction', summaryPath + '/check');
        expect(repaired.results[1]).toMatchObject({ passed: true, outcome: 'hinted_retry', prediction: summaryCorrect });
        expect(repaired.results[0]).toEqual(hinted.results[0]);
        await expect(page.getByRole('heading', { name: 'Correct retry after a hint' })).toBeVisible();
        const detail = await action(page, 'Open follow-up', runs);
        const detailPath = runs + '/' + detail.id;
        const detailUrl = url + '/#overlay/' + detail.id;
        expect(detail.id).not.toBe(summary.id);
        expect(detail.variant).toBe('detail');
        await expect(page).toHaveURL(detailUrl);
        await page.getByRole('combobox', { name: 'Generated ConfigMap name', exact: true }).selectOption('change');
        await page.getByRole('combobox', { name: 'REPORT_MODE reference', exact: true }).selectOption('change');
        const complete = await action(page, 'Check prediction', detailPath + '/check');
        const fresh = complete.results[0];
        expect(fresh).toMatchObject({ passed: true, outcome: 'first_unassisted',
          prediction: { name_changes: true, reference_changes: true } });
        expect(fresh.evidence.summary).toEqual(rendered);
        const changed = fresh.evidence.detail;
        expect(changed).toMatchObject({ namespace: 'reporting', replicas: 2, key: 'MODE', value: 'detail' });
        expect(changed.config_map).not.toBe(rendered.config_map);
        expect(changed.reference_name).toBe(changed.config_map);
        const exactFollowup = detailUrl + '/' + fresh.id;
        await expect(page).toHaveURL(exactFollowup);
        await expect(page.getByRole('heading', { name: 'First unassisted success' })).toBeVisible();
        await expect(evidence).toContainText('summary');
        await expect(evidence).toContainText('detail');
        await expect(evidence).toContainText(rendered.config_map);
        await expect(evidence).toContainText(changed.config_map);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await evidence.screenshot({ path: testInfo.outputPath('compared-overlays.png') });
        await coachApp.restartApp();
        await page.goto(exactFollowup);
        await expect(evidence).toContainText('detail');
        expect(await readRun(page, url, detail.id)).toEqual(complete);
        await page.goto(resultUrl);
        await expect(page.getByText(hinted.results[0].hint, { exact: true })).toBeVisible();
        await expect(page.getByText(first.observation, { exact: true })).toBeVisible();
        expect(await readRun(page, url, summary.id)).toEqual(repaired);
        await page.goto(url + '/#objectives');
        await page.getByTestId('objective-cluster-06').getByRole('button', { name: entry, exact: true }).click();
        await expect(page).toHaveURL(new RegExp('#overlay/' + summary.id));
      });

    test('keeps a saved prediction when the local renderer is missing',
      { tag: ['@restart-web', '@missing-kubectl'] }, async ({ page, coachApp }) => {
        const { url } = coachApp;
        await setupOwner(page, url);
        await page.goto(url + '/#objectives');
        await page.getByTestId('objective-cluster-06').getByRole('button', { name: entry, exact: true }).click();
        await expect(page).toHaveURL(/#overlay\/[^/]+$/);
        const bookmark = page.url();
        const id = new URL(bookmark).hash.split('/')[1];
        await summaryPrediction(page, 2);
        const draft = await action(page, 'Save prediction', runs + '/' + id + '/draft', 'PUT');
        const checking = page.waitForResponse(r => r.url().endsWith(runs + '/' + id + '/check'));
        await button(page, 'Check prediction').click();
        const failure = await checking;
        expect(failure.status()).toBe(503);
        await expect(page.getByRole('main').getByRole('alert')).toContainText(/kubectl|local render/i);
        expect((await readRun(page, url, id)).results).toHaveLength(0);
        await coachApp.restartApp();
        await page.goto(bookmark);
        await expect(page.getByLabel('Replica count', { exact: true })).toHaveValue('2');
        const reopened = await readRun(page, url, id);
        expect(reopened.prediction).toEqual(draft.prediction);
        expect(reopened.results).toHaveLength(0);
      });
  });
}
