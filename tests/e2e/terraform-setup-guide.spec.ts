import { devices, type Locator, type Page, type TestInfo } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { test, expect } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';
import { learnerDigest, syntheticDoctorReport } from './doctor-report-fixture';
import { exercisePlanComparison, openFreshComparison } from './terraform-plan-comparison';
import { exerciseModuleTrace, openFreshTrace } from './terraform-module-trace';
import { exerciseSensitiveDisplay, openFreshDisplay } from './terraform-sensitive-display';
import { exerciseSyllabus } from './terraform-lesson-practice';
import type { CertificationCard } from '../../apps/web/lib/types';

const plannedTitle = 'HashiCorp Certified: Terraform Associate (004)';
const reviewedCommit = 'd65f6212a2fa24b35a1d2974f19c14b9828a1407';
const reviewedRoot = 'https://github.com/SillyRbbit/cloudforge-ai/blob/' + reviewedCommit + '/';
const runbooks = ['docs/TERRAFORM_COURSE.md', 'labs/terraform-local/README.md',
  'labs/terraform-local/README.md#cleanup-for-every-fixture'];
const row = (page: Page, title: string) => page.getByRole('article', { name: title, exact: true });
const guide = (page: Page, title: string) => page.getByRole('region', { name: 'Setup guide for ' + title, exact: true });
const opener = (page: Page, title: string) => row(page, title).getByRole('button', { name: 'View setup guide for ' + title, exact: true });
const reader = (panel: Locator) => panel.getByRole('region', { name: 'Imported terminal observations', exact: true });
const notes = (panel: Locator) => panel.getByRole('group', { name: 'My preparation notes', exact: true });

function install(registry: string) {
  execFileSync(resolve('.venv/bin/python'), ['-B', resolve('scripts/install-terraform-course.py'), '--registry', registry, '--activate']);
}

async function capture(page: Page, testInfo: TestInfo, name: string) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.evaluate(() => window.scrollTo(0, 0));
  const path = testInfo.outputPath(name + '.png');
  await page.screenshot({ path, fullPage: true });
  await testInfo.attach(name, { path, contentType: 'image/png' });
}

async function exerciseGuide(page: Page, title: string, testInfo: TestInfo, name: string, mobile: boolean) {
  const trigger = opener(page, title);
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await trigger.focus();
  await page.keyboard.press('Enter');
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');
  const panel = guide(page, title);
  await expect(panel).toContainText('Release 1');
  await expect(panel).toContainText('without installing Terraform or creating a cloud account');
  await expect(panel).toContainText('fresh disposable directory');
  await expect(panel).toContainText('1.6.6');
  await expect(panel).toContainText('1.12.2');
  await expect(panel).toContainText('No GPU');
  await expect(panel).toContainText('fictional token');
  await expect(panel.getByText('Environment not checked by this guide', { exact: true })).toBeVisible();

  const links = panel.getByRole('link');
  expect(await links.evaluateAll(nodes => nodes.map(node => (node as HTMLAnchorElement).href)))
    .toEqual(runbooks.map(path => reviewedRoot + path));
  for (const target of runbooks) {
    const [path, anchor] = target.split('#');
    const markdown = readFileSync(resolve(path), 'utf8');
    if (anchor) {
      const headings = markdown.split('\n').filter(line => line.startsWith('#')).map(line =>
        line.replace(/^#+\s*/, '').toLowerCase().replace(/[^\w\s-]/g, '').replace(/\s/g, '-'));
      expect(headings, target).toContain(anchor);
    }
  }
  for (const link of await links.all()) {
    await expect(link).toHaveAttribute('target', '_blank');
    await expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  }
  await page.keyboard.press('Tab');
  await expect(panel.getByRole('button', { name: 'Close setup guide', exact: true })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(notes(panel).getByRole('checkbox').first()).toBeFocused();
  await page.keyboard.press('Space');
  await expect(notes(panel).getByRole('checkbox')).toHaveCount(2);
  await expect(notes(panel).getByRole('status')).toHaveText('1 of 2 items reported by you · not verified');

  await panel.getByRole('button', { name: 'Review a local doctor report', exact: true }).click();
  // Explicitly synthetic parser/viewer regression input, not a Terraform CLI observation.
  const source = JSON.stringify(syntheticDoctorReport());
  await reader(panel).getByLabel('Doctor JSON file', { exact: true }).setInputFiles({
    name: 'synthetic-guide-regression.json', mimeType: 'application/json', buffer: Buffer.from(source),
  });
  await expect(reader(panel).getByRole('status')).toContainText('2 imported observations loaded');
  await expect(reader(panel)).toContainText('cannot authenticate this report');
  await expect(reader(panel)).toContainText('not tied to this course release');
  await expect(reader(panel)).toContainText('does not verify lab readiness or grant execution approval');
  await expect(notes(panel).getByRole('status')).toHaveText('1 of 2 items reported by you · not verified');
  await expect(panel.getByText('Environment not checked by this guide', { exact: true })).toBeVisible();
  await capture(page, testInfo, name);
  await expect(panel.getByRole('button', { name: /^(Which plan actually ran|What will the next plan propose|Which provider will Terraform use|What did the import change)\?$/ })).toHaveCount(0);
  await exercisePlanComparison(page, panel, mobile, testInfo, name);
  await expect(notes(panel).getByRole('status')).toHaveText('1 of 2 items reported by you · not verified');
  await exerciseModuleTrace(page, panel, mobile, testInfo, name);
  await exerciseSensitiveDisplay(page, panel, mobile, testInfo, name);
  await expect(reader(panel).getByRole('status')).toContainText('2 imported observations loaded');

  await panel.getByRole('button', { name: 'Close setup guide', exact: true }).click();
  await expect(trigger).toBeFocused();
  await expect(panel).toBeHidden();
  await trigger.click();
  await expect(notes(panel).getByRole('status')).toHaveText('0 of 2 items reported by you · not verified');
  await openFreshTrace(panel);
  await openFreshDisplay(panel);
  const resetComparison = await openFreshComparison(panel);
  await resetComparison.getByRole('radio').first().check();
  await panel.getByRole('button', { name: 'Review a local doctor report', exact: true }).click();
  await expect(reader(panel).getByRole('status')).toHaveText('No report selected.');
  await reader(panel).getByRole('button', { name: 'Close report viewer', exact: true }).click();
  await notes(panel).getByRole('checkbox').first().check();
  await page.getByRole('button', { name: 'CNCF', exact: true }).click();
  await expect(panel).toHaveCount(0);
  await page.getByRole('button', { name: 'HashiCorp', exact: true }).click();
  await trigger.click();
  await expect(notes(panel).getByRole('status')).toHaveText('0 of 2 items reported by you · not verified');
  await openFreshComparison(panel);
  await panel.getByRole('button', { name: 'Close setup guide', exact: true }).click();
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' Terraform setup guide', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 1000 } });

    test('real planned, available and enrolled states preserve work while checklist and report remain transient',
      { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
        test.setTimeout(90_000);
        const { url, databasePath, packageRegistryPath } = coachApp;
        await setupOwner(page, url);
        const { read, save } = account(page, url);
        const cka = await save('post', '/attempts', { lesson_id: 'cka-service-selectors' }, { 'Idempotency-Key': crypto.randomUUID() });
        const ckaSaved = await save('put', '/attempts/' + cka.id + '/responses/' + cka.questions[0].id,
          { revision: cka.revision, option_id: cka.questions[0].options[0].id });
        await save('put', '/study-plan', { weekly_minutes: 90, start_date: new Date().toISOString().slice(0, 10), revision: null });
        const heldCoach = await save('post', '/coach/start', { scope: 'dashboard' });
        await page.getByRole('link', { name: 'Certification catalog', exact: true }).click();
        const planned = row(page, plannedTitle);
        await expect(planned.getByText('Planned', { exact: true })).toBeVisible();
        await expect(planned.getByRole('button')).toHaveCount(0);
        await expect(planned.getByRole('checkbox')).toHaveCount(0);
        await planned.getByText('Lab requirements', { exact: true }).click();
        await expect(planned).toContainText('Requirements have not been specified');
        await expect(planned.getByRole('link', { name: 'Official credential details', exact: true })).toHaveAttribute('href',
          'https://docs.hashicorp.com/certifications/terraform-associate');

        install(packageRegistryPath);
        await page.reload();
        const course: CertificationCard = (await read('/certifications')).courses.find((candidate: CertificationCard) =>
          candidate.vendor_id === 'hashicorp' && candidate.certification_id === 'terraform-associate');
        expect(course).toMatchObject({ exam_version: '004', package_revision: 1, enrollment_id: null, enrolled_revision: null });
        await expect(row(page, plannedTitle)).toHaveCount(0);
        await expect(row(page, course.title).getByText('Available', { exact: true })).toBeVisible();
        const mutations: string[] = [], external: string[] = [];
        page.on('request', request => {
          if (!['GET', 'HEAD'].includes(request.method())) mutations.push(request.method() + ' ' + new URL(request.url()).pathname);
          if (/^https?:/.test(request.url()) && new URL(request.url()).origin !== url) external.push(request.url());
        });
        const beforeEnrollment = learnerDigest(databasePath);
        const beforeStorage = await page.evaluate(() => [JSON.stringify(localStorage), JSON.stringify(sessionStorage)]);
        await exerciseGuide(page, course.title, testInfo, 'terraform-guide-before-enrollment', mobile);
        expect(learnerDigest(databasePath)).toEqual(beforeEnrollment);
        expect(await page.evaluate(() => [JSON.stringify(localStorage), JSON.stringify(sessionStorage)])).toEqual(beforeStorage);
        expect(mutations).toEqual([]);

        const enrolled = page.waitForResponse(response => new URL(response.url()).pathname === '/api/v1/enrollments' && response.request().method() === 'POST');
        await row(page, course.title).getByRole('button', { name: 'Enroll', exact: true }).click();
        const response = await enrolled;
        expect(response.ok()).toBe(true);
        const base = '/enrollments/' + (await response.json()).enrollment_id;
        await expect(page).toHaveURL(url + '/#' + base.slice(1));
        expect(mutations).toEqual(['POST /api/v1/enrollments']);
        const gradedAttempt = await save('post', base + '/attempts', { lesson_id: 'iac-foundations' }, { 'Idempotency-Key': crypto.randomUUID() });
        const gradedAnswer = await save('put', base + '/attempts/' + gradedAttempt.id + '/responses/' + gradedAttempt.questions[0].id,
          { revision: gradedAttempt.revision, option_id: gradedAttempt.questions[0].options[0].id });
        const originalGrade = await save('post', base + '/attempts/' + gradedAttempt.id + '/submit', { revision: gradedAnswer.revision });
        expect(originalGrade.status).toBe('submitted');
        expect(typeof originalGrade.score).toBe('number');
        expect(originalGrade.review).toHaveLength(gradedAttempt.total);
        const attempt = await save('post', base + '/attempts', { lesson_id: 'iac-foundations' }, { 'Idempotency-Key': crypto.randomUUID() });
        const partial = await save('put', base + '/attempts/' + attempt.id + '/responses/' + attempt.questions[0].id,
          { revision: attempt.revision, option_id: attempt.questions[0].options[0].id });
        const plan = await read(base + '/study-plan');
        const savedPlan = await save('put', base + '/study-plan', { revision: plan.revision, lesson_id: 'iac-foundations',
          scheduled_date: new Date().toISOString().slice(0, 10) });
        mutations.length = 0;
        await exerciseSyllabus(page, databasePath, mobile, testInfo, mutations);
        expect(mutations.every(request => request === 'PUT /api/v1' + base + '/position')).toBe(true);
        await page.getByRole('link', { name: 'Switch course', exact: true }).click();
        await expect(row(page, course.title).getByText('Enrolled', { exact: true })).toBeVisible();
        await expect(row(page, course.title).getByRole('link', { name: 'Resume course', exact: true })).toHaveAttribute('href', '#' + base.slice(1) + '/resume');
        const afterEnrollment = learnerDigest(databasePath);
        const afterStorage = await page.evaluate(() => [JSON.stringify(localStorage), JSON.stringify(sessionStorage)]);
        mutations.length = 0;
        await exerciseGuide(page, course.title, testInfo, 'terraform-guide-after-enrollment', mobile);
        await page.reload();
        await expect(opener(page, course.title)).toHaveAttribute('aria-expanded', 'false');
        await opener(page, course.title).click();
        await openFreshComparison(guide(page, course.title));
        expect(mutations).toEqual([]);
        expect(external).toEqual([]);
        expect(learnerDigest(databasePath)).toEqual(afterEnrollment);
        expect(await page.evaluate(() => [JSON.stringify(localStorage), JSON.stringify(sessionStorage)])).toEqual(afterStorage);
        expect(await read(base + '/attempts/' + attempt.id)).toMatchObject({ questions: partial.questions, revision: partial.revision,
          deadline_at: partial.deadline_at, status: 'in_progress', score: null, review: null });
        expect(await read(base + '/attempts/' + gradedAttempt.id)).toMatchObject({ id: originalGrade.id,
          score: originalGrade.score, total: originalGrade.total, status: originalGrade.status, review: originalGrade.review,
          questions: originalGrade.questions, revision: originalGrade.revision, deadline_at: originalGrade.deadline_at });
        expect(await read('/attempts/' + cka.id)).toMatchObject({ questions: ckaSaved.questions, revision: ckaSaved.revision,
          deadline_at: ckaSaved.deadline_at, status: ckaSaved.status });
        expect(await read(base + '/study-plan')).toEqual(savedPlan);
        expect((await read('/coach?scope=dashboard')).session).toEqual(heldCoach.session);
      });
  });
}

test('Terraform setup follows the selected reviewed revision and never invents future-release guidance',
  { tag: '@restart-web' }, async ({ page, coachApp }) => {
    const { url, packageRegistryPath, databasePath } = coachApp;
    install(packageRegistryPath);
    await setupOwner(page, url);
    const { read, save } = account(page, url);
    const original: CertificationCard = (await read('/certifications')).courses.find((course: CertificationCard) => course.vendor_id === 'hashicorp');
    await save('post', '/enrollments', { vendor_id: original.vendor_id, certification_id: original.certification_id,
      exam_version: original.exam_version, package_revision: original.package_revision, generation: original.generation });
    const enrolled: CertificationCard = (await read('/certifications')).courses.find((course: CertificationCard) => course.vendor_id === 'hashicorp');
    const before = learnerDigest(databasePath);
    const mutations: string[] = [];
    page.on('request', request => { if (!['GET', 'HEAD'].includes(request.method())) mutations.push(request.url()); });
    // Synthetic API projections only: the real registry and enrollment remain r1.
    let projected: CertificationCard = { ...enrolled, title: 'Selected Terraform release 1', package_revision: 99 };
    await page.route('**/api/v1/certifications', route => route.fulfill({ json: { courses: [projected] } }));
    await page.goto(url + '/#certifications');
    await opener(page, projected.title).click();
    await expect(guide(page, projected.title)).toContainText('Release 1');
    await expect(guide(page, projected.title)).not.toContainText('Release 99');
    await expect(row(page, projected.title).getByRole('button', { name: 'Use release 99', exact: true })).toBeEnabled();
    await openFreshComparison(guide(page, projected.title));
    await openFreshTrace(guide(page, projected.title));
    await openFreshDisplay(guide(page, projected.title));

    const unknown: CertificationCard[] = [
      { ...enrolled, title: 'Unreviewed enrolled Terraform release', enrolled_revision: 99, package_revision: 1 },
      { ...original, title: 'Unreviewed available Terraform release', package_revision: 99 },
      { ...original, title: 'Unreviewed Terraform exam edition', exam_version: '999' },
      { ...original, title: 'Unreviewed Terraform provider', vendor_id: 'unknown' },
    ];
    for (const course of unknown) {
      projected = course;
      await page.reload();
      const card = row(page, course.title);
      await expect(card.getByRole('button', { name: /View setup guide|Review a local doctor report|Compare Terraform plans|Trace a Terraform module|Where does the sensitive value go/ })).toHaveCount(0);
      await card.getByText('Lab requirements', { exact: true }).click();
      await expect(card).toContainText('Requirements have not been specified');
      await expect(card.getByRole('checkbox')).toHaveCount(0);
      await expect(card.getByRole('radio')).toHaveCount(0);
      await expect(card.getByRole('link', { name: /CLI exercises|Clean up each exercise/ })).toHaveCount(0);
    }
    projected = { ...original, title: 'Unavailable reviewed Terraform release', unavailable_reason: 'Synthetic unsupported course capability' };
    await page.reload();
    await opener(page, projected.title).click();
    for (const checkbox of await notes(guide(page, projected.title)).getByRole('checkbox').all()) await checkbox.check();
    await expect(notes(guide(page, projected.title)).getByRole('status')).toHaveText('2 of 2 items reported by you · not verified');
    await expect(row(page, projected.title).getByRole('button', { name: 'Enroll', exact: true })).toBeDisabled();
    projected = (await read('/certifications')).courses.find((course: CertificationCard) => course.is_cka);
    await page.reload();
    await opener(page, projected.title).click();
    await expect(guide(page, projected.title).getByRole('button', { name: /Compare Terraform plans|Trace a Terraform module|Where does the sensitive value go/ })).toHaveCount(0);
    expect(mutations).toEqual([]);
    expect(learnerDigest(databasePath)).toEqual(before);
  });

// Synthetic progress projections test the lesson selector while the installed
// package, learner and lesson content come from the real disposable release.
test('lesson exercise follows the enrolled identity when the offered release changes',
  { tag: '@restart-web' }, async ({ page, coachApp }) => {
    const { url, packageRegistryPath } = coachApp;
    install(packageRegistryPath);
    await setupOwner(page, url);
    const { read, save } = account(page, url);
    const course: CertificationCard = (await read('/certifications')).courses.find((c: CertificationCard) => c.vendor_id === 'hashicorp');
    const enrolled = await save('post', '/enrollments', { vendor_id: course.vendor_id, certification_id: course.certification_id,
      exam_version: course.exam_version, package_revision: course.package_revision, generation: course.generation });
    const base = '/enrollments/' + enrolled.enrollment_id;
    const progress = await read(base + '/progress');
    let selected = { ...progress.course, package_revision: 99 };
    await page.route('**/api/v1' + base + '/progress', route => route.fulfill({ json: { ...progress, course: selected } }));
    for (const [lesson, action] of [['review-workflow', 'Compare Terraform plans'], ['apply-cleanup', 'Which plan actually ran?'],
      ['drift-decisions', 'What will the next plan propose?'], ['provider-boundaries', 'Which provider will Terraform use?'],
      ['import-diagnose', 'What did the import change?'], ['backend-locking', 'Who holds the lock, and where is the state?']]) {
      selected = { ...progress.course, package_revision: 99 };
      await page.goto(url + '/#' + base.slice(1) + '/lessons/' + lesson);
      const trigger = page.getByRole('button', { name: action, exact: true });
      await expect(trigger).toHaveAttribute('aria-expanded', 'false');
      for (const override of [{ enrolled_revision: 99 }, { enrolled_revision: null }, { exam_version: '999' },
        { certification_id: 'other' }, { vendor_id: 'other' }]) {
        selected = { ...progress.course, package_revision: 1, ...override };
        await page.reload();
        await expect(page.getByRole('button', { name: 'Start practice', exact: true })).toBeVisible();
        await expect(trigger).toHaveCount(0);
      }
    }
  });
