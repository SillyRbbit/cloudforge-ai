import { devices, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { test, expect } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';

function install(registry: string, revision: number) {
  execFileSync(resolve('.venv/bin/python'), [resolve('scripts/install-ai103-pilot.py'), '--registry', registry, '--revision', String(revision)]);
}

const article = (page: Page, title: string) => page.getByRole('article', { name: title, exact: true });
const heading = (page: Page) => page.getByRole('heading', { name: 'CloudForge Certification Library', exact: true });

test('library heading keeps focus across a pending dashboard frame and a return visit', { tag: '@restart-web' }, async ({ page, coachApp }) => {
  // Hold the post-sign-in dashboard frame until the library has claimed focus.
  await page.clock.install({ time: new Date('2026-09-14T12:00:00Z') });
  await page.clock.pauseAt(new Date('2026-09-14T12:00:05Z'));
  await setupOwner(page, coachApp.url);
  await page.getByRole('link', { name: 'Certification catalog', exact: true }).press('Enter');
  await expect(heading(page)).toBeFocused();
  await page.clock.runFor(32);
  await expect(heading(page)).toBeFocused();
  await page.clock.resume();

  await page.getByRole('link', { name: 'Course overview', exact: true }).press('Enter');
  await expect(page).toHaveURL(/#enrollments\//);
  await page.goBack();
  await expect(heading(page)).toBeFocused();
  // The heading is focusable while the catalog loads. Wait for the search
  // box to be in the tab order before checking keyboard navigation.
  const search = page.getByRole('searchbox', { name: 'Search certifications' });
  await expect(search).toBeVisible();
  await expect(heading(page)).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(search).toBeFocused();
});

for (const mobile of [false, true]) {
  test.describe(mobile ? 'mobile certification library' : 'desktop certification library', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 1000 } });

    test('search and provider filters are read-only; planned courses cannot enroll; real work resumes',
      { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
        install(coachApp.packageRegistryPath, 3);
        await setupOwner(page, coachApp.url);
        const { read, save } = account(page, coachApp.url);
        const attempt = await save('post', '/attempts', { lesson_id: 'cka-service-selectors' }, { 'Idempotency-Key': 'catalog-active' });
        const saved = await save('put', '/attempts/' + attempt.id + '/responses/' + attempt.questions[0].id,
          { option_id: attempt.questions[0].options[0].id, revision: attempt.revision });
        const courses = (await read('/certifications')).courses;
        const cka = courses.find((c: {is_cka: boolean}) => c.is_cka);
        const ai = courses.find((c: {certification_id: string}) => c.certification_id === 'ai-103');
        const requests: string[] = [];
        page.on('request', request => {
          if (request.url().includes('/api/v1/') && !['GET', 'HEAD'].includes(request.method())) requests.push(request.method() + ' ' + request.url());
        });
        await page.goto(coachApp.url + '/#certifications');
        try {
          await expect(heading(page)).toBeFocused();
        } catch (error) {
          // The trace marks the assertion target even when a different element holds focus.
          const focus = await page.evaluate(() => ({
            tag: document.activeElement?.tagName, id: document.activeElement?.id, documentFocused: document.hasFocus(),
          }));
          await testInfo.attach('catalog-focus', { body: JSON.stringify(focus), contentType: 'application/json' });
          throw error;
        }
        await expect(page.getByRole('article')).toHaveCount(6);
        await expect(page.getByRole('status')).toHaveText('6 of 6 certifications');
        const dashboardLink = page.getByRole('link', { name: 'CloudForge dashboard', exact: true });
        if (mobile) await dashboardLink.locator('.brand-mark').tap();
        else await dashboardLink.press('Enter');
        await expect(page).toHaveURL(coachApp.url + '/#dashboard');
        await expect(page.getByRole('heading', { name: /^Keep building,/ })).toBeVisible();
        const navigation = page.getByRole('navigation', { name: 'Main navigation' });
        const catalog = page.getByRole('link', { name: 'Certification catalog', exact: true });
        await expect(catalog).toHaveCount(1);
        await expect(navigation.locator(':scope > *').nth(1)).toHaveText('Certification catalog');
        await expect(navigation.getByRole('link', { name: 'Certification catalog', exact: true })).toBeInViewport();
        await catalog.click();
        await expect(article(page, cka.title).getByText('Enrolled', { exact: true })).toBeVisible();
        await expect(article(page, ai.title).getByText('Available', { exact: true })).toBeVisible();
        await article(page, ai.title).getByText('Lab requirements', { exact: true }).click();
        await expect(article(page, ai.title)).toContainText('Azure subscription is not required for this coursework');
        await expect(article(page, ai.title)).toContainText('separate approval for its scope, spending and cleanup');
        await expect(article(page, ai.title)).toContainText('No rented GPU is required');
        await article(page, ai.title).getByText('Lab requirements', { exact: true }).click();
        await page.evaluate(() => window.scrollTo(0, 0));
        await page.screenshot({ path: testInfo.outputPath('library.png'), fullPage: true });
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

        const search = page.getByRole('searchbox', { name: 'Search certifications' });
        await search.focus();
        await search.fill('  aI103  ');
        await expect(page.getByRole('article')).toHaveCount(1);
        await expect(article(page, ai.title)).toBeVisible();
        await page.keyboard.press('Tab');
        await expect(page.getByRole('button', { name: 'Clear search', exact: true })).toBeFocused();
        await page.keyboard.press('Enter');
        await expect(search).toBeFocused();
        await page.getByRole('button', { name: 'Microsoft', exact: true }).click();
        await expect(page.getByRole('article')).toHaveCount(2);
        await expect(page.getByRole('button', { name: 'Microsoft', exact: true })).toHaveAttribute('aria-pressed', 'true');
        await search.fill('DevOps');
        await expect(page.getByRole('article')).toHaveCount(1);
        await expect(page.getByRole('article')).toContainText('AZ-401');
        await expect(page.getByRole('article').getByText('Planned', { exact: true })).toBeVisible();
        await expect(page.getByRole('article').getByRole('button')).toHaveCount(0);
        await expect(page.getByRole('article').getByRole('link', { name: /Enroll|Resume/ })).toHaveCount(0);
        await page.getByRole('article').getByText('Lab requirements', { exact: true }).click();
        await expect(page.getByRole('article')).toContainText('GPU requirements are not specified');
        await page.getByRole('button', { name: 'CNCF', exact: true }).click();
        await expect(page.getByRole('heading', { name: 'No certifications match your search' })).toBeVisible();
        await expect(page.getByRole('status')).toHaveText('0 of 6 certifications');
        await page.getByRole('button', { name: 'Reset search and filters' }).click();
        await expect(search).toBeFocused();
        await expect(page.getByRole('button', { name: 'All providers', exact: true })).toHaveAttribute('aria-pressed', 'true');
        await search.fill('amazon web services');
        await expect(page.getByRole('article')).toHaveCount(1);
        await expect(page.getByRole('article')).toContainText('SAA-C03');
        await page.getByRole('button', { name: 'Clear search' }).click();
        await page.getByRole('button', { name: 'HashiCorp', exact: true }).click();
        await expect(page.getByRole('article')).toContainText('004');
        await expect(page.getByRole('article')).toContainText('Inactive here');
        await expect(page.getByRole('link', { name: 'Course and activation guide' })).toBeVisible();
        await expect(page.getByRole('article').getByRole('button', { name: 'Enroll' })).toHaveCount(0);
        await page.getByRole('button', { name: 'All providers', exact: true }).click();
        expect(requests).toEqual([]);
        const unchanged = await read('/attempts/' + attempt.id);
        expect(unchanged).toMatchObject({ id: saved.id, revision: saved.revision, status: saved.status,
          deadline_at: saved.deadline_at, questions: saved.questions, score: saved.score });
        await article(page, cka.title).getByRole('link', { name: 'Resume course', exact: true }).click();
        await expect(page).toHaveURL(new RegExp(attempt.id + '$'));
        await expect(page.getByRole('radio').filter({ visible: true }).first()).toBeVisible();
      });

    test('enrollment and release upgrades preserve saved answers and deadlines across service restarts',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
        install(coachApp.packageRegistryPath, 1);
        await setupOwner(page, coachApp.url);
        const { read, save } = account(page, coachApp.url);
        // Follow the learner's navigation after sign-in instead of racing a hash-only goto with dashboard routing.
        await page.getByRole('link', { name: 'Certification catalog', exact: true }).click();
        await expect(heading(page)).toBeVisible();
        const oldTitle = 'Microsoft AI-103 · Grounded answers pilot';
        const [enrolled] = await Promise.all([
          page.waitForResponse(r => r.url().endsWith('/api/v1/enrollments') && r.request().method() === 'POST'),
          article(page, oldTitle).getByRole('button', { name: 'Enroll', exact: true }).click(),
        ]);
        expect(enrolled.ok()).toBe(true);
        const { enrollment_id: id } = await enrolled.json();
        const path = '/enrollments/' + id;
        const created = await save('post', path + '/attempts', { lesson_id: 'evaluate-grounded-answers' }, { 'Idempotency-Key': 'catalog-upgrade' });
        const saved = await save('put', path + '/attempts/' + created.id + '/responses/' + created.questions[0].id,
          { option_id: created.questions[0].options[0].id, revision: created.revision });
        install(coachApp.packageRegistryPath, 3);
        await page.goto(coachApp.url + '/#certifications');
        await expect(article(page, oldTitle)).toContainText('Release 1');
        await expect(article(page, oldTitle)).toContainText('Enrolled');
        await expect(article(page, oldTitle).getByText('Optional Azure lab', { exact: true })).toHaveCount(0);
        await article(page, oldTitle).getByRole('button', { name: 'Use release 3', exact: true }).click();
        await expect(page).toHaveURL(coachApp.url + '/#enrollments/' + id);
        const upgraded = await read(path + '/progress');
        expect(upgraded.course.enrolled_revision).toBe(3);
        const after = await read(path + '/attempts/' + created.id);
        expect(after).toMatchObject({ id: saved.id, questions: saved.questions, deadline_at: saved.deadline_at, revision: saved.revision });
        await coachApp.restartApp();
        await page.goto(coachApp.url + '/#certifications');
        const row = article(page, upgraded.course.title);
        await expect(row).toContainText('Optional Azure lab');
        await expect(row.getByRole('button', { name: 'Use release 3' })).toHaveCount(0);
        await row.getByRole('link', { name: 'Course overview', exact: true }).click();
        await expect(page).toHaveURL(coachApp.url + '/#enrollments/' + id);
        const reopened = await read(path + '/attempts/' + created.id);
        expect(reopened).toMatchObject({ id: saved.id, questions: saved.questions, deadline_at: saved.deadline_at, revision: saved.revision });
      });
  });
}

test('unavailable and unfamiliar releases remain honest; activating a planned identity removes its placeholder',
  { tag: '@restart-web' }, async ({ page, coachApp }) => {
    await setupOwner(page, coachApp.url);
    const { read } = account(page, coachApp.url);
    const cka = (await read('/certifications')).courses[0];
    // Synthetic catalog response tests display boundaries only, never publishes a package.
    await page.route('**/api/v1/certifications', route => route.fulfill({ json: { courses: [cka,
      { ...cka, vendor_id: 'training', certification_id: 'gpu-course', exam_version: '2099', title: 'Unreviewed GPU course',
        enrollment_id: null, enrolled_revision: null, is_cka: false, unavailable_reason: 'Unsupported course capability' },
      { ...cka, vendor_id: 'aws', certification_id: 'saa-c03', exam_version: 'synthetic', title: 'Synthetic activated AWS course',
        enrollment_id: null, enrolled_revision: null, is_cka: false, unavailable_reason: null },
    ] } }));
    await page.goto(coachApp.url + '/#certifications');
    const row = article(page, 'Unreviewed GPU course');
    await expect(row.getByText('Unavailable', { exact: true })).toBeVisible();
    await expect(row.getByRole('button', { name: 'Enroll', exact: true })).toBeDisabled();
    await expect(row).toContainText('Unsupported course capability');
    await row.getByText('Lab requirements', { exact: true }).click();
    await expect(row).toContainText('GPU requirements are not specified');
    await page.getByRole('button', { name: 'Amazon Web Services', exact: true }).click();
    await expect(page.getByRole('article')).toHaveCount(1);
    await expect(page.getByRole('article')).toContainText('Synthetic activated AWS course');
    await expect(page.getByRole('article').getByText('Available', { exact: true })).toBeVisible();
  });
