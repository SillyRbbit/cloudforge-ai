import { devices, type Locator, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { test, expect } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';
import { genuineDoctorReport, learnerDigest, syntheticDoctorReport } from './doctor-report-fixture';

const row = (page: Page, title: string) => page.getByRole('article', { name: title, exact: true });
const guide = (page: Page, title: string) => page.getByRole('region', { name: 'Setup guide for ' + title, exact: true });
const reader = (panel: Locator) => panel.getByRole('region', { name: 'Imported terminal observations', exact: true });
async function importFile(panel: Locator, source: string) {
  await reader(panel).getByLabel('Doctor JSON file', { exact: true }).setInputFiles({ name: 'doctor.json', mimeType: 'application/json', buffer: Buffer.from(source) });
}
async function openGuide(page: Page, title: string) {
  await row(page, title).getByRole('button', { name: 'View setup guide for ' + title, exact: true }).click();
  return guide(page, title);
}
function install(registry: string, revision: number) {
  execFileSync(resolve('.venv/bin/python'), ['-B', resolve('scripts/install-ai103-pilot.py'), '--registry', registry, '--revision', String(revision)]);
}

for (const mobile of [false, true]) test.describe(mobile ? 'mobile doctor viewer' : 'desktop doctor viewer', () => {
  test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
    : { viewport: { width: 1440, height: 1000 } });
  test('imports a genuine report, keeps evidence separate, clears transient state and preserves learner work',
    { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
      const source = genuineDoctorReport();
      await testInfo.attach('genuine-disposable-doctor.json', { body: source, contentType: 'application/json' });
      install(coachApp.packageRegistryPath, 3);
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const attempt = await save('post', '/attempts', { lesson_id: 'cka-service-selectors' }, { 'Idempotency-Key': 'doctor-viewer-saved' });
      const saved = await save('put', '/attempts/' + attempt.id + '/responses/' + attempt.questions[0].id,
        { option_id: attempt.questions[0].options[0].id, revision: attempt.revision });
      const courses = (await read('/certifications')).courses;
      const cka = courses.find((course: { is_cka: boolean }) => course.is_cka);
      const ai = courses.find((course: { certification_id: string }) => course.certification_id === 'ai-103');
      await page.getByRole('link', { name: 'Certification catalog', exact: true }).click();
      const panel = await openGuide(page, cka.title);
      const before = learnerDigest(coachApp.databasePath);
      const storage = await page.evaluate(() => [JSON.stringify(localStorage), JSON.stringify(sessionStorage)]);
      const requests: string[] = [], external: string[] = [];
      page.on('request', request => {
        if (!['GET', 'HEAD'].includes(request.method())) requests.push(request.method() + ' ' + request.url());
        if (/^https?:/.test(request.url()) && new URL(request.url()).origin !== coachApp.url) external.push(request.url());
      });
      const opener = panel.getByRole('button', { name: 'Review a local doctor report', exact: true });
      await opener.focus(); await page.keyboard.press('Enter');
      await expect(opener).toHaveAttribute('aria-expanded', 'true');
      await page.keyboard.press('Tab');
      await expect(reader(panel).getByRole('button', { name: 'Close report viewer' })).toBeFocused();
      await page.keyboard.press('Tab');
      await expect(reader(panel).getByLabel('Doctor JSON file', { exact: true })).toBeFocused();
      await importFile(panel, source);
      await expect(reader(panel).getByRole('status')).toContainText('imported observations loaded');
      await expect(reader(panel)).toContainText('cannot authenticate this report');
      await expect(reader(panel)).toContainText('not tied to this course release');
      await expect(panel.getByText('Environment not checked by this guide', { exact: true })).toBeVisible();
      await expect(panel.getByText('0 of 4 items reported by you · not verified', { exact: true })).toBeVisible();
      for (const [status, count] of Object.entries(JSON.parse(source).counts)) {
        const name = status === 'not_checked' ? 'Not checked' : status[0].toUpperCase() + status.slice(1);
        await expect(reader(panel).locator('dl[aria-label] > div').filter({ has: page.getByText(name, { exact: true }) })).toContainText(String(count));
      }
      await reader(panel).locator('summary').first().focus(); await page.keyboard.press('Enter');
      await expect(reader(panel).locator('details').first()).toHaveAttribute('open', '');
      const links = await reader(panel).getByRole('link').evaluateAll(nodes => nodes.map(node => (node as HTMLAnchorElement).href));
      expect(links.length).toBeGreaterThan(0);
      expect(links.every(link => link.startsWith('https://github.com/SillyRbbit/cloudforge-ai/blob/d898b20cd7e58d8ba0035b26ba4ff7b3889d9bad/'))).toBe(true);
      await reader(panel).getByRole('heading', { name: 'Imported terminal observations', exact: true }).click();
      await page.screenshot({ path: testInfo.outputPath('doctor-viewer.png') });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await reader(panel).getByRole('button', { name: 'Clear report' }).click();
      await expect(reader(panel).getByLabel('Doctor JSON file', { exact: true })).toBeFocused();
      await expect(reader(panel).getByRole('status')).toHaveText('Report cleared.');
      await expect(reader(panel).locator('time')).toHaveCount(0);
      await importFile(panel, source);
      await expect(reader(panel).locator('time')).toHaveCount(1);
      await page.keyboard.press('Escape');
      await expect(opener).toBeFocused(); await expect(reader(panel)).toHaveCount(0);
      await opener.click(); await expect(reader(panel).getByRole('status')).toHaveText('No report selected.');
      await importFile(panel, source);
      await expect(reader(panel).locator('time')).toHaveCount(1);
      await panel.getByRole('button', { name: 'Close setup guide' }).click();
      await openGuide(page, cka.title); await opener.click();
      await expect(reader(panel).getByRole('status')).toHaveText('No report selected.');
      await importFile(panel, source);
      await page.getByRole('searchbox', { name: 'Search certifications' }).fill('AI103');
      await expect(panel).toHaveCount(0);
      await page.getByRole('button', { name: 'Clear search', exact: true }).click();
      await openGuide(page, cka.title); await opener.click();
      await expect(reader(panel).getByRole('status')).toHaveText('No report selected.');
      await importFile(panel, source);
      await page.goto(coachApp.url + '/#dashboard');
      await expect(page.getByTestId('dashboard-coach')).toBeEnabled();
      await page.getByRole('link', { name: 'Certification catalog', exact: true }).click();
      await openGuide(page, cka.title); await opener.click();
      await expect(reader(panel).getByRole('status')).toHaveText('No report selected.');
      await importFile(panel, source);
      await page.reload();
      await openGuide(page, cka.title); await opener.click();
      await expect(reader(panel).getByRole('status')).toHaveText('No report selected.');
      await panel.getByRole('button', { name: 'Close setup guide' }).click();
      const aiPanel = await openGuide(page, ai.title);
      await aiPanel.getByRole('button', { name: 'Review a local doctor report', exact: true }).click();
      await importFile(aiPanel, source);
      await expect(reader(aiPanel).getByRole('status')).toContainText('imported observations loaded');
      await expect(aiPanel).toContainText('CloudForge cannot cap the Azure invoice');
      expect(requests).toEqual([]); expect(external).toEqual([]);
      expect(await page.evaluate(() => [JSON.stringify(localStorage), JSON.stringify(sessionStorage)])).toEqual(storage);
      expect(learnerDigest(coachApp.databasePath)).toEqual(before);
      await coachApp.restartApp(); await page.reload();
      await openGuide(page, ai.title);
      await aiPanel.getByRole('button', { name: 'Review a local doctor report', exact: true }).click();
      await expect(reader(aiPanel).getByRole('status')).toHaveText('No report selected.');
      expect(await read('/attempts/' + saved.id)).toMatchObject({ id: saved.id, revision: saved.revision,
        deadline_at: saved.deadline_at, questions: saved.questions, score: saved.score, status: saved.status });
      expect(learnerDigest(coachApp.databasePath)).toEqual(before);
    });
});

test('rejects invalid files, displays malicious text inertly, and cancels stale asynchronous reads',
  { tag: '@restart-web' }, async ({ page, coachApp }) => {
    await setupOwner(page, coachApp.url);
    const cka = (await account(page, coachApp.url).read('/certifications')).courses.find((c: { is_cka: boolean }) => c.is_cka);
    await page.getByRole('link', { name: 'Certification catalog', exact: true }).click();
    const panel = await openGuide(page, cka.title);
    const opener = panel.getByRole('button', { name: 'Review a local doctor report', exact: true });
    await opener.click();
    for (const [source, error] of [
      ['{', 'not valid JSON'],
      [JSON.stringify({ ...syntheticDoctorReport(), format_version: 999 }), 'Unsupported format'],
      [JSON.stringify({ ...syntheticDoctorReport(), exit_code: 2 }), 'exit code does not match'],
      ['x'.repeat(256 * 1024 + 1), 'exceeds 256 KiB'],
    ]) {
      await importFile(panel, JSON.stringify(syntheticDoctorReport()));
      await expect(reader(panel).locator('time')).toHaveCount(1);
      await importFile(panel, source);
      await expect(reader(panel).getByRole('alert')).toContainText(error);
      await expect(reader(panel).getByLabel('Doctor JSON file', { exact: true })).toHaveAttribute('aria-invalid', 'true');
      await expect(reader(panel).locator('time')).toHaveCount(0);
    }
    const malicious = syntheticDoctorReport();
    malicious.checked_at = '2099-01-01T00:00:00Z';
    malicious.checks[0].summary = '<img src="https://untrusted.invalid/report" onerror="alert(1)">';
    malicious.checks[0].guidance = '<script>fetch("https://untrusted.invalid/leak")</script>';
    malicious.checks[0].documentation = ['javascript:alert(1)', 'https://untrusted.invalid/link', 'docs/LOCAL_DOCTOR.md'];
    const external: string[] = [];
    page.on('request', request => { if (request.url().includes('untrusted.invalid')) external.push(request.url()); });
    await importFile(panel, JSON.stringify(malicious));
    await expect(reader(panel)).toContainText('in the future relative to this browser');
    await reader(panel).locator('summary').first().click();
    await expect(reader(panel).getByText(malicious.checks[0].summary, { exact: false })).toBeVisible();
    await expect(reader(panel)).toContainText(malicious.checks[0].guidance);
    await expect(reader(panel).locator('img, script')).toHaveCount(0);
    await expect(reader(panel)).toContainText('Unrecognized documentation links were omitted');
    expect(external).toEqual([]);

    // Delay only the File API in this disposable browser to exercise clear,
    // replacement and unmount races without timers or changing app code.
    await page.evaluate(() => {
      const original = File.prototype.text;
      (window as any).releaseDoctorFile = () => {};
      File.prototype.text = function() {
        const file = this;
        return new Promise<string>((resolve, reject) => {
          (window as any).releaseDoctorFile = () => original.call(file).then(resolve, reject);
        });
      };
      (window as any).restoreDoctorFile = () => { File.prototype.text = original; };
    });
    await importFile(panel, JSON.stringify(syntheticDoctorReport()));
    await expect(reader(panel).getByRole('status')).toContainText('Reading');
    await reader(panel).getByRole('button', { name: 'Clear report' }).click();
    await page.evaluate(() => (window as any).releaseDoctorFile());
    await expect(reader(panel).getByRole('status')).toHaveText('Report cleared.');
    await importFile(panel, JSON.stringify(syntheticDoctorReport()));
    await expect(reader(panel).getByRole('status')).toContainText('Reading');
    await reader(panel).getByRole('button', { name: 'Close report viewer' }).click();
    await opener.click();
    await page.evaluate(() => (window as any).releaseDoctorFile());
    await expect(reader(panel).getByRole('status')).toHaveText('No report selected.');
    await importFile(panel, JSON.stringify(syntheticDoctorReport()));
    await expect(reader(panel).getByRole('status')).toContainText('Reading');
    await page.evaluate(() => { (window as any).releaseOldDoctorFile = (window as any).releaseDoctorFile; (window as any).restoreDoctorFile(); });
    const replacement = syntheticDoctorReport(); replacement.checks[0].summary = 'Replacement snapshot';
    await importFile(panel, JSON.stringify(replacement));
    await expect(reader(panel)).toContainText('Replacement snapshot');
    await page.evaluate(() => (window as any).releaseOldDoctorFile());
    await expect(reader(panel)).toContainText('Replacement snapshot');
    await expect(reader(panel)).not.toContainText('Synthetic Python observation');
    await page.evaluate(() => { (window as any).restoreDoctorFile(); File.prototype.text = () => Promise.reject(new Error('PRIVATE FILE ERROR')); });
    await importFile(panel, JSON.stringify(syntheticDoctorReport()));
    await expect(reader(panel).getByRole('alert')).toContainText('file could not be read');
    await expect(reader(panel)).not.toContainText('PRIVATE FILE ERROR');
  });

test('release upgrades clear imported observations and unreviewed courses never gain a viewer',
  { tag: '@restart-web' }, async ({ page, coachApp }) => {
    install(coachApp.packageRegistryPath, 1);
    await setupOwner(page, coachApp.url);
    const { read, save } = account(page, coachApp.url);
    const ai = (await read('/certifications')).courses.find((c: { certification_id: string }) => c.certification_id === 'ai-103');
    await save('post', '/enrollments', { vendor_id: ai.vendor_id, certification_id: ai.certification_id,
      exam_version: ai.exam_version, package_revision: ai.package_revision, generation: ai.generation });
    install(coachApp.packageRegistryPath, 3);
    await page.getByRole('link', { name: 'Certification catalog', exact: true }).click();
    const panel = await openGuide(page, ai.title);
    await panel.getByRole('button', { name: 'Review a local doctor report', exact: true }).click();
    await importFile(panel, JSON.stringify(syntheticDoctorReport()));
    await expect(reader(panel).locator('time')).toHaveCount(1);
    await expect(panel).toContainText('Live Azure lab requirements are not specified for this pilot release');
    await row(page, ai.title).getByRole('button', { name: 'Use release 3', exact: true }).click();
    await expect(page).toHaveURL(/#enrollments\//);
    await page.getByRole('link', { name: 'Switch course', exact: true }).click();
    const upgraded = (await read('/certifications')).courses.find((c: { certification_id: string }) => c.certification_id === 'ai-103');
    const next = await openGuide(page, upgraded.title);
    await next.getByRole('button', { name: 'Review a local doctor report', exact: true }).click();
    await expect(reader(next).getByRole('status')).toHaveText('No report selected.');
    const courses = (await read('/certifications')).courses;
    // Synthetic API projection only: no unknown course is actually published.
    await page.route('**/api/v1/certifications', route => route.fulfill({ json: { courses: courses.map((course: object) =>
      ({ ...course, package_revision: 999, enrolled_revision: 999 })) } }));
    await page.reload();
    await expect(page.getByRole('heading', { name: 'CloudForge Certification Library' })).toBeVisible();
    await expect(page.getByRole('button', { name: /View setup guide|Review a local doctor report/ })).toHaveCount(0);
    const planned = page.getByRole('article').filter({ has: page.getByText('Planned', { exact: true }) });
    await expect(planned).toHaveCount(3);
    await expect(planned.getByRole('button')).toHaveCount(0);
    const inactive = page.getByRole('article').filter({ has: page.getByText('Inactive here', { exact: true }) });
    await expect(inactive).toHaveCount(1);
    await expect(inactive).toContainText('Terraform Associate');
    await expect(inactive.getByRole('button')).toHaveCount(0);
    await expect(inactive.getByRole('link', { name: 'Course and activation guide' })).toBeVisible();
  });
