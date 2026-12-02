import { devices, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { test, expect } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';

function install(registry: string, revision: number) {
  execFileSync(resolve('.venv/bin/python'), [resolve('scripts/install-ai103-pilot.py'), '--registry', registry, '--revision', String(revision)]);
}

// Compare all learner tables without printing their private snapshots or answers.
function learnerDigest(database: string) {
  const script = `import hashlib, json, sqlite3, sys
from pathlib import Path
db = sqlite3.connect(Path(sys.argv[1]).as_uri() + '?mode=ro', uri=True)
tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
result = {}
for name in tables:
    if name in ('users', 'auth_sessions', 'login_limits'):
        continue
    rows = db.execute('SELECT * FROM "' + name.replace('"', '""') + '"').fetchall()
    result[name] = hashlib.sha256(repr(sorted(rows, key=repr)).encode()).hexdigest()
print(json.dumps(result, sort_keys=True))
db.close()`;
  return JSON.parse(execFileSync(resolve('.venv/bin/python'), ['-c', script, database], { encoding: 'utf8' }));
}

const row = (page: Page, title: string) => page.getByRole('article', { name: title, exact: true });
const guide = (page: Page, title: string) => page.getByRole('region', { name: 'Setup guide for ' + title, exact: true });

for (const mobile of [false, true]) {
  test.describe(mobile ? 'mobile lab setup' : 'desktop lab setup', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 1000 } });

    test('guidance and self-reports preserve learner state and never verify an environment',
      { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
        install(coachApp.packageRegistryPath, 3);
        await setupOwner(page, coachApp.url);
        const { read, save } = account(page, coachApp.url);
        const attempt = await save('post', '/attempts', { lesson_id: 'cka-service-selectors' }, { 'Idempotency-Key': 'setup-guide-active' });
        const saved = await save('put', '/attempts/' + attempt.id + '/responses/' + attempt.questions[0].id,
          { option_id: attempt.questions[0].options[0].id, revision: attempt.revision });
        const courses = (await read('/certifications')).courses;
        const cka = courses.find((course: {is_cka: boolean}) => course.is_cka);
        const ai = courses.find((course: {certification_id: string}) => course.certification_id === 'ai-103');
        const before = learnerDigest(coachApp.databasePath);
        const mutations: string[] = [], external: string[] = [];
        page.on('request', request => {
          if (request.url().includes('/api/v1/') && !['GET', 'HEAD'].includes(request.method())) mutations.push(request.method() + ' ' + request.url());
          if (/^https?:/.test(request.url()) && new URL(request.url()).origin !== coachApp.url) external.push(request.url());
        });
        await page.goto(coachApp.url + '/#certifications');
        const opener = row(page, cka.title).getByRole('button', { name: 'View setup guide for ' + cka.title, exact: true });
        await expect(opener).toHaveAttribute('aria-expanded', 'false');
        const panelId = await opener.getAttribute('aria-controls');
        expect(await page.evaluate(id => document.getElementById(id!)?.hidden, panelId)).toBe(true);
        await opener.focus();
        await page.keyboard.press('Enter');
        await expect(opener).toBeFocused();
        await expect(opener).toHaveAttribute('aria-expanded', 'true');
        const ckaGuide = guide(page, cka.title);
        await expect(ckaGuide).toContainText('Static exercises do not require a live cluster');
        await expect(ckaGuide).toContainText('separately approved disposable Kubernetes cluster');
        await expect(ckaGuide).toContainText('No GPU is required');
        await expect(ckaGuide).toContainText('StorageClass');
        await page.keyboard.press('Tab');
        await expect(ckaGuide.getByRole('button', { name: 'Close setup guide' })).toBeFocused();
        await page.keyboard.press('Tab');
        await expect(ckaGuide.getByRole('checkbox').first()).toBeFocused();
        await page.keyboard.press('Space');
        await expect(ckaGuide.getByRole('status')).toHaveText('1 of 4 items reported by you · not verified');
        for (const checkbox of await ckaGuide.getByRole('checkbox').all()) await checkbox.check();
        await expect(ckaGuide.getByRole('status')).toHaveText('4 of 4 items reported by you · not verified');
        await expect(ckaGuide.getByText('Environment not checked by this guide', { exact: true })).toBeVisible();
        await page.keyboard.press('Escape');
        await expect(opener).toBeFocused();
        await expect(ckaGuide).toBeHidden();
        await opener.click();
        await expect(ckaGuide.getByRole('status')).toHaveText('0 of 4 items reported by you · not verified');
        const ckaLinks = await ckaGuide.getByRole('link').evaluateAll(links => links.map(link => (link as HTMLAnchorElement).href));
        await ckaGuide.getByRole('button', { name: 'Close setup guide' }).click();

        await row(page, ai.title).getByRole('button', { name: 'View setup guide for ' + ai.title }).click();
        const aiGuide = guide(page, ai.title);
        await expect(aiGuide).toContainText('Azure subscription is not required for this coursework');
        await expect(aiGuide).toContainText('Optional');
        await expect(aiGuide).toContainText('simulated cleanup, not Azure observations');
        await expect(aiGuide).toContainText('CloudForge cannot cap the Azure invoice');
        await expect(aiGuide).toContainText('a preparation checkbox', { ignoreCase: true });
        await expect(aiGuide).toContainText('a pending or failed cleanup remains unresolved');
        const aiLinks = await aiGuide.getByRole('link').evaluateAll(links => links.map(link => (link as HTMLAnchorElement).href));
        // Check pinned link paths/headings against checked-in runbooks; this also works in shallow CI checkouts.
        for (const href of [...ckaLinks, ...aiLinks]) {
          const match = href.match(/^https:\/\/github\.com\/SillyRbbit\/cloudforge-ai\/blob\/([0-9a-f]{40})\/([^#]+)(?:#(.+))?$/);
          expect(match).not.toBeNull();
          const [, commit, path, anchor] = match!;
          expect(commit).toBe('8005482b61ca2e6d68655ec7b3ea96b0d99a6696');
          expect(path).toMatch(/^(docs|labs\/cka-local)\//);
          const markdown = readFileSync(resolve(path), 'utf8');
          if (anchor) expect(markdown.split('\n').filter(line => line.startsWith('#'))
            .map(line => line.replace(/^#+\s*/, '').toLowerCase().replace(/[^\w\s-]/g, '').replace(/\s/g, '-'))).toContain(anchor);
        }
        for (const link of await aiGuide.getByRole('link').all()) {
          await expect(link).toHaveAttribute('target', '_blank');
          await expect(link).toHaveAttribute('rel', 'noopener noreferrer');
        }
        await aiGuide.getByRole('checkbox').first().check();
        // Capture from the page origin so fixed off-screen skip links stay outside the image on mobile.
        await page.evaluate(() => window.scrollTo(0, 0));
        await page.screenshot({ path: testInfo.outputPath('setup-guide.png'), fullPage: true });
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.getByRole('button', { name: 'CNCF', exact: true }).click();
        await expect(aiGuide).toHaveCount(0);
        await page.getByRole('button', { name: 'All providers', exact: true }).click();
        await row(page, ai.title).getByRole('button', { name: 'View setup guide for ' + ai.title }).click();
        await expect(aiGuide.getByRole('status')).toHaveText('0 of 4 items reported by you · not verified');
        await aiGuide.getByRole('checkbox').first().check();
        await coachApp.restartApp();
        await page.reload();
        await expect(row(page, ai.title).getByRole('button', { name: 'View setup guide for ' + ai.title })).toHaveAttribute('aria-expanded', 'false');
        await row(page, ai.title).getByRole('button', { name: 'View setup guide for ' + ai.title }).click();
        await expect(aiGuide.getByRole('status')).toHaveText('0 of 4 items reported by you · not verified');
        expect(mutations).toEqual([]);
        expect(external).toEqual([]);
        expect(learnerDigest(coachApp.databasePath)).toEqual(before);
        expect(await read('/attempts/' + attempt.id)).toMatchObject({ id: saved.id, questions: saved.questions,
          revision: saved.revision, deadline_at: saved.deadline_at, status: saved.status, score: saved.score });
      });
  });
}

for (const revision of [1, 2]) {
  test(`enrolled AI-103 release ${revision} keeps pilot guidance until an explicit upgrade`,
    { tag: '@restart-web' }, async ({ page, coachApp }) => {
      install(coachApp.packageRegistryPath, revision);
      await setupOwner(page, coachApp.url);
      const { read, save } = account(page, coachApp.url);
      const course = (await read('/certifications')).courses.find((c: {certification_id: string}) => c.certification_id === 'ai-103');
      const enrollment = await save('post', '/enrollments', { vendor_id: course.vendor_id, certification_id: course.certification_id,
        exam_version: course.exam_version, package_revision: course.package_revision, generation: course.generation });
      install(coachApp.packageRegistryPath, 3);
      await page.goto(coachApp.url + '/#certifications');
      await row(page, course.title).getByRole('button', { name: 'View setup guide for ' + course.title }).click();
      const pilot = guide(page, course.title);
      await expect(pilot).toContainText('Release ' + revision);
      await expect(pilot).toContainText('Live Azure lab requirements are not specified for this pilot release');
      await expect(pilot.getByRole('link', { name: /Live preflight/ })).toHaveCount(0);
      await expect(pilot.getByRole('checkbox')).toHaveCount(2);
      await pilot.getByRole('checkbox').first().check();
      await expect(pilot.getByRole('status')).toHaveText('1 of 2 items reported by you · not verified');
      await row(page, course.title).getByRole('button', { name: 'Use release 3', exact: true }).click();
      await expect(page).toHaveURL(coachApp.url + '/#enrollments/' + enrollment.enrollment_id);
      await page.goto(coachApp.url + '/#certifications');
      const upgraded = (await read('/certifications')).courses.find((c: {certification_id: string}) => c.certification_id === 'ai-103');
      await row(page, upgraded.title).getByRole('button', { name: 'View setup guide for ' + upgraded.title }).click();
      await expect(guide(page, upgraded.title)).toContainText('Release 3');
      await expect(guide(page, upgraded.title).getByRole('link', { name: /Live preflight instructions/ })).toBeVisible();
      await expect(guide(page, upgraded.title).getByRole('status')).toHaveText('0 of 4 items reported by you · not verified');
    });
}

test('planned and unreviewed editions offer no invented setup; guidance never bypasses an unavailable course',
  { tag: '@restart-web' }, async ({ page, coachApp }) => {
    install(coachApp.packageRegistryPath, 3);
    await setupOwner(page, coachApp.url);
    const { read } = account(page, coachApp.url);
    const courses = (await read('/certifications')).courses;
    const cka = courses.find((c: {is_cka: boolean}) => c.is_cka);
    const ai = courses.find((c: {certification_id: string}) => c.certification_id === 'ai-103');
    // Synthetic catalog rows test release/vendor boundaries, without publishing a course.
    await page.route('**/api/v1/certifications', route => route.fulfill({ json: { courses: [
      { ...cka, title: 'Unreviewed CKA release', package_revision: 99, enrolled_revision: 99 },
      { ...ai, title: 'Unreviewed AI-103 edition', exam_version: '2099' },
      { ...ai, title: 'Unreviewed vendor', vendor_id: 'unknown' },
      { ...ai, title: 'Unavailable reviewed AI-103 course', unavailable_reason: 'Unsupported course capability' },
    ] } }));
    await page.goto(coachApp.url + '/#certifications');
    for (const title of ['Unreviewed CKA release', 'Unreviewed AI-103 edition', 'Unreviewed vendor']) {
      const course = row(page, title);
      await expect(course.getByRole('button', { name: /View setup guide/ })).toHaveCount(0);
      await course.getByText('Lab requirements', { exact: true }).click();
      await expect(course).toContainText('GPU requirements are not specified');
      await expect(course.getByRole('checkbox')).toHaveCount(0);
    }
    const planned = page.getByRole('article').filter({ has: page.getByText('Planned', { exact: true }) });
    await expect(planned).toHaveCount(3);
    await expect(planned.getByRole('button')).toHaveCount(0);
    const inactive = page.getByRole('article').filter({ has: page.getByText('Inactive here', { exact: true }) });
    await expect(inactive).toHaveCount(1);
    await expect(inactive).toContainText('Terraform Associate');
    await expect(inactive.getByRole('button')).toHaveCount(0);
    await expect(inactive.getByRole('link', { name: 'Course and activation guide' })).toBeVisible();
    const unavailable = row(page, 'Unavailable reviewed AI-103 course');
    await unavailable.getByRole('button', { name: /View setup guide/ }).click();
    for (const checkbox of await unavailable.getByRole('checkbox').all()) await checkbox.check();
    await expect(unavailable.getByRole('button', { name: 'Enroll', exact: true })).toBeDisabled();
    await expect(unavailable).toContainText('Unsupported course capability');
    await expect(unavailable.getByRole('status')).toHaveText('4 of 4 items reported by you · not verified');
  });
