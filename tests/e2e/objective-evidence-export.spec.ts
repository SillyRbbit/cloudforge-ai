import { openCkaSection } from './course-menu';
import { readFile } from 'node:fs/promises';
import { devices, type Page } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { account, gradedPractical, setupOwner, validPolicy } from './learner-fixture';
import { learnerState } from './learner-database';

const objective = 'storage-03';
const evidencePath = '/objectives/' + objective + '/evidence';
const exportPath = '/api/v1' + evidencePath + '/export';
const filename = 'cloudforge-cka-evidence-v1.json';
type Pair = { miss_id: string; resolution_id: string };
type Preview = { preview_token: string; json_text: string };
type Timed = Awaited<ReturnType<typeof gradedPractical>>;

async function selectPair(page: Page, selected: Pair) {
  const region = page.getByRole('region', { name: 'Export timed evidence' });
  const miss = region.getByRole('combobox', { name: 'Original timed miss' });
  const resolution = region.getByRole('combobox', { name: 'Recorded resolving result' });
  const preview = region.getByRole('button', { name: 'Preview JSON' });
  await expect(miss).toHaveValue('');
  await expect(preview).toBeDisabled();
  await miss.selectOption(selected.miss_id);
  await expect(resolution).toHaveValue('');
  await expect(preview).toBeDisabled();
  await resolution.selectOption(selected.resolution_id);
  const [response] = await Promise.all([
    page.waitForResponse(r => new URL(r.url()).pathname === exportPath + '/preview' && r.request().method() === 'POST'),
    preview.click(),
  ]);
  expect(response.request().postDataJSON()).toEqual(selected);
  expect(response.ok()).toBe(true);
  const result: Preview = await response.json();
  const visible = region.locator('pre[aria-label="JSON preview"]');
  await expect(visible).toBeVisible();
  expect(await visible.textContent()).toBe(result.json_text);
  return result;
}

async function downloadPair(page: Page, selection: Pair, preview: Preview) {
  const [attachment, response] = await Promise.all([
    page.waitForEvent('download'),
    page.waitForResponse(r => new URL(r.url()).pathname === exportPath + '/download' && r.request().method() === 'POST'),
    page.getByRole('button', { name: 'Download JSON' }).click(),
  ]);
  expect(response.request().postDataJSON()).toEqual({ ...selection, preview_token: preview.preview_token });
  expect(response.ok()).toBe(true);
  expect(response.headers()['content-type']).toMatch(/^application\/json\b/);
  expect(response.headers()['content-disposition']).toContain(filename);
  expect(response.headers()['cache-control']).toContain('no-store');
  expect(attachment.suggestedFilename()).toBe(filename);
  expect(await attachment.failure()).toBeNull();
  const file = await attachment.path();
  expect(file).toBeTruthy();
  expect(await readFile(file!)).toEqual(Buffer.from(preview.json_text, 'utf8'));
}

async function post(page: Page, url: string, endpoint: string, body: object) {
  const session = await account(page, url).read('/auth/session');
  return page.request.post(url + exportPath + endpoint, {
    data: body, headers: { Origin: url, 'X-CSRF-Token': session.csrf_token },
  });
}

function selected(miss: Timed, resolution: Timed): Pair {
  return { miss_id: 'timed:' + miss.result.event_id + ':volume', resolution_id: 'timed:' + resolution.result.event_id + ':volume' };
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' portable CKA evidence', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('previews and prints only the selected timed pair', async ({ page, coachApp }, testInfo) => {
      const { url, databasePath } = coachApp;
      await setupOwner(page, url);
      const source = await gradedPractical(page, coachApp, ['volume'], undefined, true);
      const resolution = await gradedPractical(page, coachApp, [], source.id);
      const pair = selected(source, resolution);
      await openCkaSection(page, 'Objective map');
      await page.getByTestId('objective-evidence-' + objective).press('Enter');
      const region = page.getByRole('region', { name: 'Export timed evidence' });
      const trigger = region.getByRole('button', { name: 'Preview portfolio entry' });
      const miss = region.getByLabel('Original timed miss');
      const resolved = region.getByLabel('Recorded resolving result');
      await expect(trigger).toBeDisabled();
      await miss.selectOption(pair.miss_id);
      await expect(trigger).toBeDisabled();
      await resolved.selectOption(pair.resolution_id);
      const before = learnerState(databasePath);
      const requests: string[] = [];
      page.on('request', req => {
        if (req.method() !== 'GET' && new URL(req.url()).pathname.startsWith('/api/')) requests.push(new URL(req.url()).pathname);
      });
      await trigger.focus();
      await trigger.press('Enter');
      const dialog = page.getByRole('dialog', { name: 'CKA portfolio entry' });
      await expect(dialog.getByRole('heading', { level: 2 })).toBeFocused();
      const original = dialog.getByRole('region', { name: 'Original timed finding' });
      const later = dialog.getByRole('region', { name: 'Recorded resolution' });
      await expect(original).toContainText('Hint requested');
      await expect(original).toContainText('emptyDir');
      await expect(original).toContainText('Package revision at submissionNot recorded');
      await expect(later).toContainText('No hint requested');
      await expect(later).toContainText('Requirement met');
      const a = (await original.boundingBox())!, b = (await later.boundingBox())!;
      expect(mobile ? b.y >= a.y + a.height : b.x >= a.x + a.width).toBe(true);
      expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);

      await page.evaluate(() => { window.print = () => { document.title = 'Print invoked'; }; });
      await dialog.getByRole('button', { name: 'Print / Save PDF' }).press('Enter');
      await expect(page).toHaveTitle('Print invoked');
      if (!mobile) {
        for (const format of ['Letter', 'A4'] as const) {
          const pdf = await page.pdf({ format, scale: 1, displayHeaderFooter: false, path: testInfo.outputPath(format + '.pdf') });
          expect(pdf.toString('latin1').match(/\/Type\s*\/Page\b/g)).toHaveLength(1);
        }
        await page.emulateMedia({ media: 'print' });
        await expect(region).toBeHidden();
        await expect(dialog.getByRole('button', { name: 'Print / Save PDF' })).toBeHidden();
        await page.emulateMedia({ media: 'screen' });
      }
      if (mobile) await dialog.getByRole('button', { name: 'Close preview' }).press('Enter');
      else await page.keyboard.press('Escape');
      await expect(dialog).toHaveCount(0);
      await expect(trigger).toBeFocused();
      expect(requests).toEqual([exportPath + '/preview']);

      // Hold a genuine reply across a selection change. Its content must never become printable.
      let received!: () => void, release!: () => void;
      const arrived = new Promise<void>(resolve => { received = resolve; });
      const hold = new Promise<void>(resolve => { release = resolve; });
      await page.route('**' + exportPath + '/preview', async route => {
        const response = await route.fetch();
        received();
        await hold;
        await route.fulfill({ response });
      }, { times: 1 });
      await trigger.click();
      await arrived;
      await resolved.selectOption('');
      release();
      await page.unrouteAll({ behavior: 'wait' });
      await expect(trigger).toBeDisabled();
      await expect(dialog).toHaveCount(0);
      expect(learnerState(databasePath)).toBe(before);
    });

    test('downloads only the explicitly previewed historical requirement pair after a later result and a restart',
      { tag: '@restart-web' }, async ({ page, browser, coachApp }) => {
        test.setTimeout(100_000);
        const { url, databasePath } = coachApp;
        const { save } = account(page, url);
        await setupOwner(page, url);
        const other = coachApp.seedSecondOwner();
        // Preserve unrelated work. The timed observations below are synthetic and confined to the disposable account DB.
        await save('put', '/study-plan', { weekly_minutes: 60, start_date: '2026-10-05', revision: null });
        await save('post', '/coach/start', { scope: 'troubleshooting-05' });
        await save('put', '/exercises/cka-network-policy-ingress/draft', { manifest: validPolicy, exercise_revision: 1, revision: 0 });
        const source = await gradedPractical(page, coachApp, ['volume'], undefined, true);
        const resolution = await gradedPractical(page, coachApp, [], source.id);
        const pair = selected(source, resolution);
        const location = url + '/#objectives/' + objective + '/evidence';
        const beforePreview = learnerState(databasePath);
        await page.goto(location);
        const preview = await selectPair(page, pair);
        const artifact = JSON.parse(preview.json_text);
        expect(artifact).toMatchObject({ schema_version: 1, evidence_type: 'timed_live', objective: { id: objective },
          course: { enrollment_package_revision: expect.any(Number) }, requirement: 'volume',
          miss: { finding: 'miss', observation: { marker_recovered: false, replacement_mount: 'emptyDir', marker_present: false },
            provenance: { event_id: source.result.event_id, attempt_number: 1, package_revision: null, prior_exposure: null,
            variant: 'harbor', assistance: 'hint_requested' } }, resolution: { finding: 'met', observation: { marker_recovered: true }, provenance: {
            event_id: resolution.result.event_id, attempt_number: 2, package_revision: null, prior_exposure: null, variant: 'orchard', assistance: 'no_hint_requested' } } });
        for (const secret of [source.id, resolution.id, 'coach@cloudforge.test', 'apiVersion:', 'kubeconfig', 'cloudforge-demo-only', 'http://', '?coach=', '#live-practical/']) {
          expect(preview.json_text).not.toContain(secret);
        }
        expect(learnerState(databasePath)).toBe(beforePreview);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

        // A further miss and its pass occur in another tab. The visible selection still refers to the first exact pair.
        const laterMiss = await gradedPractical(page, coachApp, ['volume'], resolution.id);
        const laterPass = await gradedPractical(page, coachApp, [], laterMiss.id);
        const laterPair = selected(laterMiss, laterPass);
        const unchanged = learnerState(databasePath);
        await downloadPair(page, pair, preview);
        expect(learnerState(databasePath)).toBe(unchanged);
        const wrongPair = await post(page, url, '/preview', { ...pair, resolution_id: laterPair.resolution_id });
        expect(wrongPair.status()).toBe(404);
        const unknown = await post(page, url, '/preview', { ...pair, miss_id: 'timed:' + crypto.randomUUID() + ':volume' });
        expect(unknown.status()).toBe(404);
        expect(await unknown.json()).toEqual(await wrongPair.json());
        const swappedToken = await post(page, url, '/download', { ...laterPair, preview_token: preview.preview_token });
        expect(swappedToken.status()).toBe(409);
        expect(swappedToken.headers()['content-disposition']).toBeUndefined();

        await coachApp.restartApp();
        await page.reload();
        await expect(page).toHaveURL(location);
        const expired = await post(page, url, '/download', { ...pair, preview_token: preview.preview_token });
        expect(expired.status()).toBe(409);
        expect(expired.headers()['content-disposition']).toBeUndefined();
        const restored = await selectPair(page, pair);
        expect(restored.json_text).toBe(preview.json_text);
        await downloadPair(page, pair, restored);
        expect(learnerState(databasePath)).toBe(unchanged);

        // Choosing a different miss must discard the preview and require a new explicit resolution.
        const region = page.getByRole('region', { name: 'Export timed evidence' });
        await region.getByRole('combobox', { name: 'Original timed miss' }).selectOption(laterPair.miss_id);
        const next = region.getByRole('combobox', { name: 'Recorded resolving result' });
        await expect(next).toHaveValue('');
        await expect(next.locator('option[value="' + pair.resolution_id + '"]')).toHaveCount(0);
        await expect(region.locator('pre[aria-label="JSON preview"]')).toHaveCount(0);
        await expect(region.getByRole('button', { name: 'Download JSON' })).toHaveCount(0);

        // A response that arrives after changing the selection cannot expose an obsolete preview.
        await next.selectOption(laterPair.resolution_id);
        let responseReady!: () => void;
        const arrived = new Promise<void>(resolve => { responseReady = resolve; });
        let release!: () => void;
        const hold = new Promise<void>(resolve => { release = resolve; });
        await page.route('**' + exportPath + '/preview', async route => {
          const response = await route.fetch();
          responseReady();
          await hold;
          await route.fulfill({ response });
        }, { times: 1 });
        await region.getByRole('button', { name: 'Preview JSON' }).click();
        await arrived;
        await region.getByRole('combobox', { name: 'Original timed miss' }).selectOption(pair.miss_id);
        release();
        await page.unrouteAll({ behavior: 'wait' });
        await expect(region.getByRole('button', { name: 'Preview JSON' })).toBeDisabled();
        await expect(region.getByRole('button', { name: 'Download JSON' })).toHaveCount(0);
        await expect(region.locator('pre[aria-label="JSON preview"]')).toHaveCount(0);

        const context = await browser.newContext();
        try {
          const foreign = await context.newPage();
          await foreign.goto(location);
          await foreign.getByLabel('Email', { exact: true }).fill(other.email);
          await foreign.getByLabel('Password', { exact: true }).fill(other.password);
          await foreign.getByRole('button', { name: 'Sign in', exact: true }).click();
          await expect(foreign.getByRole('region', { name: 'Objective evidence' })).toBeVisible();
          await expect(foreign.getByRole('region', { name: 'Export timed evidence' })).toContainText(
            'A timed miss and its recorded resolving result are needed for an export.');
          for (const [endpoint, payload] of [['/preview', pair], ['/download', { ...pair, preview_token: restored.preview_token }]] as const) {
            const denied = await post(foreign, url, endpoint, payload);
            expect(denied.status()).toBe(404);
            expect(await denied.text()).not.toContain(source.result.event_id);
            expect(denied.headers()['content-disposition']).toBeUndefined();
          }
        } finally {
          await context.close();
        }
        expect(learnerState(databasePath)).toBe(unchanged);
      });
  });
}

test('uses the selected requirement’s observations for Service routing and worker isolation', async ({ page, coachApp }) => {
  await setupOwner(page, coachApp.url);
  const source = await gradedPractical(page, coachApp, ['service', 'policy']);
  const resolution = await gradedPractical(page, coachApp, [], source.id);
  for (const [objectiveId, requirement, observation] of [
    ['troubleshooting-05', 'service', 'Client access succeeded'],
    ['networking-02', 'policy', 'Worker denied on both listeners'],
  ]) {
    await page.goto(coachApp.url + '/#objectives/' + objectiveId + '/evidence');
    const region = page.getByRole('region', { name: 'Export timed evidence' });
    await region.getByLabel('Original timed miss').selectOption('timed:' + source.result.event_id + ':' + requirement);
    await region.getByLabel('Recorded resolving result').selectOption('timed:' + resolution.result.event_id + ':' + requirement);
    await region.getByRole('button', { name: 'Preview portfolio entry' }).click();
    const dialog = page.getByRole('dialog', { name: 'CKA portfolio entry' });
    await expect(dialog.getByRole('region', { name: 'Original timed finding' })).toContainText(observation);
    await expect(dialog.getByRole('region', { name: 'Recorded resolution' })).toContainText(observation + 'Yes');
    await expect(dialog).not.toContainText('Original marker recovered');
    await dialog.getByRole('button', { name: 'Close preview' }).click();
  }
});
