import { devices, type Page, type TestInfo } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { expect, test } from './coach-fixture';
import type { EnrollmentStudyPlan } from '../../apps/web/lib/types';
import { learnerDigest } from './doctor-report-fixture';
import { exerciseIacEvidence, openFreshIacEvidence } from './terraform-iac-evidence';
import { calendarAction, downloadStudyCalendar } from './terraform-study-calendar';
import { account, seedPolicyRepair, setupOwner } from './learner-fixture';

// Full Chromium supports native focus when the learner switches tabs.
test.use({ channel: 'chromium' });

const edition = resolve('packages/certifications/hashicorp/terraform-associate/004');
const release = join(edition, 'r1');
const aiRelease = resolve('packages/certifications/microsoft/ai-103/2026-04-16/r3');
const checks = ['check-iac', 'check-fundamentals', 'check-workflow', 'check-configuration',
  'check-modules', 'check-state', 'check-maintenance', 'check-hcp', 'cumulative-check', 'integrated-capstone'];
type Option = { id: string; text: string };
type Item = { id: string; item_id: string; prompt: string; options: Option[]; selected_option_id: string | null };
type Form = {
  id: string; lesson_id: string; revision: number; score: number | null; total: number; status: string;
  pack_id: string; pack_revision: number; questions: Item[]; deadline_at: string; server_now: string;
  review: { item_id: string; correct: boolean; explanation: string; review_lessons?: { id: string; title: string }[] }[] | null;
};
type Asset = { kind: string; private_grading_sha256?: string; content_sha256: string; direct_objective_ids: string[] };
type Manifest = { title: string; study_path: string[]; activities: Record<string, Asset> };
type Lesson = { id: string; title: string; completed: boolean; question_count: number };
type Grade = { correct_option_id: string; explanation?: string; option_explanations?: Record<string, string> };

function manifest(directory = release): Manifest {
  return JSON.parse(readFileSync(join(directory, 'descriptor.json'), 'utf8')).manifest;
}

function blob<T>(digest: string, directory = release): T {
  return JSON.parse(readFileSync(join(directory, 'blobs', digest), 'utf8'));
}

function install(registry: string) {
  // The operator installer refuses missing, stale, or unapproved real review records.
  return JSON.parse(execFileSync(resolve('.venv/bin/python'), [resolve('scripts/install-terraform-course.py'),
    '--registry', registry, '--activate'], { encoding: 'utf8' }));
}

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const link = (page: Page, name: string) => page.getByRole('link', { name, exact: true });
const article = (page: Page, name: string) => page.getByRole('article', { name, exact: true });
const route = (url: string, path: string) => url + '/#' + path.slice(1);
const formPath = (base: string, form: Form) => base + '/attempts/' + form.id;

function saved(page: Page, path: string, method = 'POST') {
  return page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1' + path && r.request().method() === method)
    .then(async r => { expect(r.ok(), path + ' ' + await r.text()).toBe(true); return r.json(); });
}

function frozen(form: Form) {
  const { server_now, ...rest } = form;
  void server_now;
  return rest;
}

async function enroll(page: Page, title: string) {
  const created = saved(page, '/enrollments');
  await article(page, title).getByRole('button', { name: 'Enroll', exact: true }).click();
  const base = '/enrollments/' + (await created).enrollment_id;
  await expect(page).toHaveURL(u => u.hash === '#' + base.slice(1));
  return base;
}

async function openLesson(page: Page, url: string, base: string, lesson: Lesson) {
  await page.goto(route(url, base));
  await article(page, lesson.title).getByRole('button', { name: /^Open (lesson|practice)$/ }).click();
  await expect(page.getByRole('heading', { name: lesson.title, level: 1, exact: true })).toBeVisible();
  await expect(page).toHaveURL(route(url, base + '/lessons/' + lesson.id));
}

async function start(page: Page, base: string, revision = 1): Promise<Form> {
  const created = saved(page, base + '/attempts');
  await button(page, 'Start practice').click();
  const form: Form = await created;
  expect(form).toMatchObject({ status: 'in_progress', pack_revision: revision, score: null, review: null });
  expect(JSON.stringify(form)).not.toMatch(/"correct_option_ids?"|"private_grading_sha256"|"option_explanations"/);
  await expect(page.locator('time')).toHaveAttribute('datetime', form.deadline_at);
  return form;
}

// Private assets are read only by the Node test process. Browser interaction uses
// ordinary, public option labels, never injected grading data or browser globals.
async function answer(page: Page, item: Item, course: Manifest, correct: boolean) {
  const asset = course.activities[item.item_id];
  const key = blob<Grade>(asset.private_grading_sha256!);
  const options = blob<{ options: Option[] }>(asset.content_sha256).options;
  const choice = options.find(option => (option.id === key.correct_option_id) === correct)!;
  expect(Boolean(choice), 'A suitable public choice exists for ' + item.item_id).toBe(true);
  const group = page.getByRole('group', { name: item.prompt, exact: true });
  const text = await group.textContent();
  expect(Boolean(key.explanation && text?.includes(key.explanation)), 'Explanation withheld before submission').toBe(false);
  await group.getByRole('radio', { name: choice.text, exact: true }).check();
  return choice.text;
}

async function submit(page: Page, base: string, form: Form, score: number): Promise<Form> {
  const closed = saved(page, formPath(base, form) + '/submit');
  await button(page, 'Submit practice').click();
  const result: Form = await closed;
  expect(result).toMatchObject({ id: form.id, status: 'submitted', score, total: form.total, deadline_at: form.deadline_at });
  expect(result.review?.filter(item => item.correct)).toHaveLength(score);
  await expect(page.getByRole('heading', { name: score + ' / ' + form.total, exact: true })).toBeVisible();
  return result;
}

async function capture(page: Page, testInfo: TestInfo, name: string) {
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    { message: name + ' fits the viewport without horizontal overflow' }).toBe(true);
  // Capture from the document top so offscreen fixed accessibility links are not
  // composited into the middle of a full-page image after scrolling to Submit.
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: testInfo.outputPath(name + '.png'), fullPage: true });
  await testInfo.attach(name, { path: testInfo.outputPath(name + '.png'), contentType: 'image/png' });
}

async function record(testInfo: TestInfo, name: string, evidence: object) {
  const path = testInfo.outputPath(name + '.json');
  writeFileSync(path, JSON.stringify(evidence, null, 2) + '\n');
  await testInfo.attach(name, { path, contentType: 'application/json' });
}

async function schedule(page: Page, base: string, lesson: string, offset: number) {
  const date = new Date();
  date.setUTCDate(date.getUTCDate() + offset);
  const plan = await saveStudyDate(page, base, lesson, date.toISOString().slice(0, 10));
  expect(plan.entries).toHaveLength(1);
  return plan;
}

async function saveStudyDate(page: Page, base: string, lesson: string, scheduledDate: string) {
  const plan = page.getByRole('region', { name: 'Course study plan', exact: true });
  await plan.getByLabel('Lesson to schedule').selectOption(lesson);
  await plan.getByLabel('Study date', { exact: true }).fill(scheduledDate);
  const stored = saved(page, base + '/study-plan', 'PUT');
  await plan.getByRole('button', { name: 'Save study date', exact: true }).click();
  const result = await stored;
  expect(result.entries).toContainEqual(expect.objectContaining({ lesson_id: lesson, scheduled_date: scheduledDate }));
  return result;
}

async function switchAndSave(page: Page) {
  await link(page, 'Switch course').click();
  const guard = page.getByRole('dialog', { name: 'Save before switching courses?', exact: true });
  await expect(guard).toBeVisible();
  await guard.getByRole('button', { name: 'Stay here', exact: true }).click();
  await expect(guard).toHaveCount(0);
  await link(page, 'Switch course').click();
  await guard.getByRole('button', { name: 'Save and switch', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'CloudForge Certification Library', exact: true })).toBeVisible();
}

async function resume(page: Page, url: string, title: string, expected: string) {
  await page.goto(url + '/#certifications');
  await article(page, title).getByRole('link', { name: 'Resume course', exact: true }).click();
  await expect(page).toHaveURL(expected);
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' Terraform reviewed local course', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('continues from the first submitted result or overview and keeps active practice resumable', async ({ page, coachApp }) => {
      const { url, packageRegistryPath } = coachApp;
      install(packageRegistryPath);
      await setupOwner(page, url);
      const { read } = account(page, url);
      const course = manifest();
      await link(page, 'Certification catalog').click();
      const base = await enroll(page, course.title);
      await button(page, 'Start course').click();
      const firstLesson = 'Describe the system before changing it';
      const domainCheck = 'Infrastructure as code · Domain check';
      await expect(page.getByRole('heading', { name: firstLesson, exact: true })).toBeVisible();
      const form = await start(page, base);
      const resultUrl = route(url, formPath(base, form));
      await link(page, 'Course overview').click();
      await link(page, 'Resume activity').click();
      await expect(page).toHaveURL(resultUrl);
      await expect(page.locator('time')).toHaveAttribute('datetime', form.deadline_at);
      for (const item of form.questions) await answer(page, item, course, true);
      const result = await submit(page, base, form, 3);
      const actions = page.getByRole('navigation', { name: 'Practice result actions' });
      const next = button(page, 'Continue to ' + domainCheck);
      await expect(page.getByRole('heading', { name: 'Practice result', exact: true })).toBeFocused();
      await expect(actions.getByRole('button', { name: 'Continue to ' + domainCheck, exact: true })).toBeInViewport();

      await link(page, 'Review or retry this activity').click();
      await expect(page.getByRole('heading', { name: firstLesson, exact: true })).toBeVisible();
      await expect(button(page, 'Start practice')).toBeVisible();
      expect((await read(base + '/progress')).attempts).toHaveLength(1);
      await page.goto(resultUrl);
      await link(page, 'Course overview').click();
      await expect(link(page, 'Resume activity')).toHaveCount(0);
      await expect(next).toBeVisible();
      await resume(page, url, course.title, route(url, base));
      await expect(next).toBeVisible();
      await link(page, 'Open last practice result').click();
      await expect(page).toHaveURL(resultUrl);
      await expect(page.getByRole('heading', { name: '3 / 3', exact: true })).toBeVisible();

      await next.click();
      await expect(page).toHaveURL(route(url, base + '/lessons/check-iac'));
      await expect(page.getByRole('heading', { name: domainCheck, exact: true })).toBeVisible();
      await expect(button(page, 'Start practice')).toBeVisible();
      const progress = await read(base + '/progress');
      expect(progress.attempts).toHaveLength(1);
      expect(progress.lessons_completed).toBe(0);
      expect(progress.resume).toMatchObject({ kind: 'lesson', lesson_id: 'check-iac' });
      expect(frozen(await read(formPath(base, form)))).toEqual(frozen(result));
      await link(page, 'Course overview').click();
      await link(page, 'Resume activity').click();
      await expect(page).toHaveURL(route(url, base + '/lessons/check-iac'));

      const domainForm = await start(page, base);
      const question = domainForm.questions[0];
      const answerText = question.options[0].text;
      await page.getByRole('group', { name: question.prompt, exact: true })
        .getByRole('radio', { name: answerText, exact: true }).check();
      await link(page, 'CloudForge dashboard').click();
      const guard = page.getByRole('dialog', { name: 'Save before switching courses?', exact: true });
      await expect(guard).toBeVisible();
      await guard.getByRole('button', { name: 'Save and switch', exact: true }).click();
      await expect(page).toHaveURL(url + '/#dashboard');
      await expect(page.getByRole('heading', { name: /^Keep building,/ })).toBeVisible();
      await resume(page, url, course.title, route(url, formPath(base, domainForm)));
      await expect(page.getByRole('group', { name: question.prompt, exact: true })
        .getByRole('radio', { name: answerText, exact: true })).toBeChecked();
      await expect(page.locator('time')).toHaveAttribute('datetime', domainForm.deadline_at);
    });

    test('reads all modules, answers every question, retries domain/cumulative/capstone misses and resumes across both-service restarts',
      { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
        test.setTimeout(300_000);
        expect(Boolean(process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR), 'Both-service restart requires the isolated production build').toBe(true);
        const { url, packageRegistryPath } = coachApp;
        const installed = install(packageRegistryPath);
        const course = manifest();
        const { read } = account(page, url);
        const external: string[] = [];
        page.on('request', request => { if (new URL(request.url()).origin !== url) external.push(request.url()); });
        await setupOwner(page, url);
        await link(page, 'Certification catalog').click();
        const base = await enroll(page, course.title);
        const initial = await read(base + '/progress');
        const lessons = new Map<string, Lesson>(initial.lessons.map((lesson: Lesson) => [lesson.id, lesson]));
        const modules = course.study_path.filter(id => !checks.includes(id));
        expect(lessons.size).toBe(24);
        expect(modules).toHaveLength(14);
        expect(initial.attempts).toEqual([]);
        await capture(page, testInfo, 'course-overview');
        await button(page, 'Start course').click();
        await expect(page).toHaveURL(route(url, base + '/lessons/' + modules[0]));
        for (const [index, id] of modules.entries()) {
          if (index) await openLesson(page, url, base, lessons.get(id)!);
          await expect(page.getByRole('heading', { name: 'Worked example', exact: true })).toBeVisible();
          const reading = await read(base + '/lessons/' + id);
          expect(reading.worked_example.trim().length).toBeGreaterThan(35);
          await button(page, 'Mark as studied').click();
          await expect(button(page, 'Mark as unread')).toBeVisible();
          await capture(page, testInfo, 'module-' + id);
        }
        const studied = await read(base + '/progress');
        expect(studied.attempts).toEqual([]); // Reading alone does not imply scored or executed evidence.
        expect(studied.lessons.filter((lesson: Lesson) => modules.includes(lesson.id) && lesson.completed)).toHaveLength(14);
        const results: Form[] = [];
        const assigned = new Set<string>();
        for (const id of course.study_path) {
          await openLesson(page, url, base, lessons.get(id)!);
          const form = await start(page, base);
          expect(form.lesson_id).toBe(id);
          expect(form.total).toBe(lessons.get(id)!.question_count);
          if (checks.includes(id)) expect(form.total).toBe(id.startsWith('check-') ? 2 : 8);
          for (const [index, item] of form.questions.entries()) {
            assigned.add(item.item_id);
            const selected = await answer(page, item, course, !checks.includes(id) || index > 0);
            if (id === checks[0] && index === 0) {
              await button(page, 'Save answers').click();
              await expect(page.getByRole('status')).toHaveText('Answers saved to your account.');
              const partial = await read(formPath(base, form));
              expect(partial.questions.filter((q: Item) => q.selected_option_id)).toHaveLength(1);
              await capture(page, testInfo, 'saved-partial-before-restart');
              await coachApp.restartApp();
              await resume(page, url, course.title, route(url, formPath(base, form)));
              await expect(page.getByRole('group', { name: item.prompt, exact: true }).getByRole('radio', { name: selected, exact: true })).toBeChecked();
              await expect(page.locator('time')).toHaveAttribute('datetime', form.deadline_at);
              expect(frozen(await read(formPath(base, form)))).toEqual(frozen(partial));
              await capture(page, testInfo, 'saved-partial-after-restart');
            }
          }
          const missed = checks.includes(id);
          const result = await submit(page, base, form, form.total - Number(missed));
          results.push(result);
          if (!missed) continue;
          const group = page.getByRole('group', { name: form.questions[0].prompt, exact: true });
          const feedback = result.review!.find(row => row.item_id === form.questions[0].id)!;
          expect(feedback.correct).toBe(false);
          expect(feedback.review_lessons?.length).toBeGreaterThan(0);
          expect(await group.textContent()).toContain(feedback.explanation);
          await expect(page.getByRole('heading', { name: 'Scored criteria', exact: true })).toBeVisible();
          await expect(group).toContainText('Revisit this criterion');
          await capture(page, testInfo, id + '-miss');
          const reviewLink = group.getByRole('link', { name: /^Review / }).first();
          const destination = await reviewLink.getAttribute('href');
          expect(destination).toBe('#' + base.slice(1) + '/lessons/' + feedback.review_lessons![0].id);
          await reviewLink.click();
          await expect(page).toHaveURL(u => u.hash === destination);
          await expect(page.getByRole('heading', { name: feedback.review_lessons![0].title, level: 1, exact: true })).toBeVisible();
          await openLesson(page, url, base, lessons.get(id)!);
          const retry = await start(page, base);
          expect(retry.id).not.toBe(form.id);
          for (const item of retry.questions) await answer(page, item, course, true);
          results.push(await submit(page, base, retry, retry.total));
          expect(frozen(await read(formPath(base, form)))).toEqual(frozen(result));
          await capture(page, testInfo, id + '-retry');
        }
        const expected = Object.entries(course.activities).filter(([, asset]) => asset.kind === 'question').map(([id]) => id).sort();
        expect(expected).toHaveLength(78);
        expect([...assigned].sort()).toEqual(expected);
        expect(results).toHaveLength(34);
        await coachApp.restartApp();
        for (const result of results) expect(frozen(await read(formPath(base, result)))).toEqual(frozen(result));
        // Reopen exact original and retry bookmarks after the second full restart.
        for (const result of results.filter(item => item.lesson_id === 'integrated-capstone')) {
          await page.goto(route(url, formPath(base, result)));
          await expect(page.getByRole('heading', { name: result.score + ' / ' + result.total, exact: true })).toBeVisible();
          await capture(page, testInfo, 'retained-capstone-' + result.score);
        }
        expect(external).toEqual([]);
        await record(testInfo, 'terraform-course-results', {
          reviewedManifestSha256: JSON.parse(readFileSync(join(edition, 'r1-reviews.json'), 'utf8')).manifest_sha256,
          installed, studiedModules: modules, distinctQuestions: assigned.size,
          results: results.map(({ id, lesson_id, score, total, deadline_at }) => ({ id, lesson_id, score, total, deadline_at })),
          device: mobile ? 'emulated touch Pixel 7 390 × 844' : 'Chromium 1440 × 900',
          fullServiceRestarts: 2, externalBrowserRequests: external.length,
          evidenceKind: 'Browser knowledge practice and self-reported reading; no Terraform command execution is asserted here.',
        });
      });

    test.describe('study agenda', () => {
      test.use({ timezoneId: 'America/Los_Angeles', locale: 'en-US' });

      test('groups saved dates by local day and keeps a draft through the spring clock change',
        { tag: '@restart-web' }, async ({ page, context, coachApp }, info) => {
          const { url, databasePath, packageRegistryPath } = coachApp;
          await page.clock.install();
          install(packageRegistryPath);
          await setupOwner(page, url);
          await link(page, 'Certification catalog').click();
          const course = manifest();
          const base = await enroll(page, course.title);
          const { read } = account(page, url);
          const progress = await read(base + '/progress');
          const lesson = (id: string): Lesson => progress.lessons.find((item: Lesson) => item.id === id);
          const first = lesson('iac-foundations'), domain = lesson('check-iac'), second = lesson('state-model');
          await openLesson(page, url, base, first);
          await button(page, 'Mark as studied').click();
          await expect(button(page, 'Mark as unread')).toBeVisible();
          await openLesson(page, url, base, domain);
          const result = await submit(page, base, await start(page, base), 0);
          await openLesson(page, url, base, second);
          const active = await start(page, base);
          await answer(page, active.questions[0], course, true);
          await button(page, 'Save answers').click();
          await expect(page.getByRole('status')).toHaveText('Answers saved to your account.');
          const partial = await read(formPath(base, active));

          // Los Angeles is still on March 13, although the UTC day is already March 14.
          await page.clock.setSystemTime(new Date('2027-03-13T23:55:00-08:00'));
          await link(page, 'Course overview').click();
          const plan = page.getByRole('region', { name: 'Course study plan', exact: true });
          const group = (name: string) => plan.getByRole('region', { name, exact: true });
          const headings = plan.getByRole('heading', { level: 3 });
          await expect(plan.getByText('No lessons scheduled.')).toBeVisible();
          await expect(headings).toHaveCount(0);
          const providers = lesson('provider-boundaries'), workflow = lesson('review-workflow'), hcp = lesson('hcp-runs');
          const entries = [
            { ...domain, date: '2027-03-13' }, { ...second, date: '2027-03-15' },
            { ...hcp, date: '2027-03-08' }, { ...first, date: '2027-03-13' },
            { ...providers, date: '2027-03-14' },
            { ...workflow, date: '2027-03-12' },
          ];
          for (const item of entries) await saveStudyDate(page, base, item.id, item.date);
          const titles = (name: string) => group(name).getByRole('link');
          await expect(headings).toHaveText(['Today', 'Upcoming', 'Earlier']);
          await expect(titles('Today')).toHaveText([first.title, domain.title]);
          await expect(titles('Upcoming')).toHaveText([providers.title, second.title]);
          await expect(titles('Earlier')).toHaveText([workflow.title, hcp.title]);
          await expect(plan.getByRole('link')).toHaveCount(entries.length);
          await expect(group('Today').getByText('Mar 13, 2027', { exact: true })).toHaveCount(2);
          expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
          await info.attach('agenda-with-six-saved-dates', { body: await plan.screenshot(), contentType: 'image/png' });
          await downloadStudyCalendar(page, info, 'three-agenda-groups', entries, base.split('/').at(-1)!);

          const before = learnerDigest(databasePath);
          const draft = plan.getByLabel('Study date', { exact: true });
          await draft.fill('2027-03-30');
          const apiCalls: string[] = [];
          page.on('request', req => {
            if (new URL(req.url()).pathname.startsWith('/api/')) apiCalls.push(req.method() + ' ' + new URL(req.url()).pathname);
          });
          const otherTab = await context.newPage();
          await otherTab.setContent('<button>Use second tab</button>');
          // Use native tab focus. Playwright normally emulates focus on every page.
          for (const tab of [page, otherTab]) {
            const session = await context.newCDPSession(tab);
            await session.send('Emulation.setFocusEmulationEnabled', { enabled: false });
          }
          // Establish a focused source before switching away from the calendar download.
          await page.bringToFront();
          await expect.poll(() => page.evaluate(() => document.hasFocus())).toBe(true);
          await otherTab.bringToFront();
          await otherTab.getByRole('button', { name: 'Use second tab' }).click();
          await expect.poll(() => page.evaluate(() => document.hasFocus())).toBe(false);
          await page.clock.setSystemTime(new Date('2027-03-14T00:02:00-08:00'));
          await page.bringToFront();
          await expect.poll(() => page.evaluate(() => document.hasFocus())).toBe(true);
          await expect(titles('Today')).toHaveText([providers.title]);
          // This local day lasts 23 hours. A fixed 24-hour timer would miss midnight.
          await page.clock.fastForward(22 * 60 * 60 * 1000 + 59 * 60 * 1000);
          await expect(titles('Today')).toHaveText([second.title]);
          await expect(group('Upcoming')).toHaveCount(0);
          await expect(draft).toHaveValue('2027-03-30');
          expect(apiCalls).toEqual([]);
          expect(learnerDigest(databasePath)).toEqual(before);
          await otherTab.close();

          await saveStudyDate(page, base, domain.id, '2027-03-17');
          await expect(titles('Upcoming')).toHaveText([domain.title]);
          // Removing the only Today entry also removes its heading.
          await plan.getByLabel('Lesson to schedule').selectOption(second.id);
          const removed = saved(page, base + '/study-plan/lessons/' + second.id, 'DELETE');
          await plan.getByRole('button', { name: 'Remove study date' }).press('Enter');
          await removed;
          await expect(headings).toHaveText(['Upcoming', 'Earlier']);
          expect(apiCalls).toEqual(['PUT /api/v1' + base + '/study-plan', 'DELETE /api/v1' + base + '/study-plan/lessons/' + second.id]);
          const assessment = group('Upcoming').getByRole('link', { name: domain.title });
          await assessment.focus();
          await page.keyboard.press('Enter');
          await expect(page).toHaveURL(route(url, base + '/lessons/' + domain.id));
          await expect(page.getByRole('heading', { level: 1, name: domain.title })).toBeFocused();
          const after = await read(base + '/progress');
          expect(after.attempts).toHaveLength(2);
          expect(after.lessons.find((item: Lesson) => item.id === first.id).completed).toBe(true);
          expect(frozen(await read(formPath(base, result)))).toEqual(frozen(result));
          expect(frozen(await read(formPath(base, active)))).toEqual(frozen(partial));
        });
    });

    test.describe('study record calendar dates', () => {
      test.use({ timezoneId: 'America/Los_Angeles', locale: 'en-US' });

      test('shows saved and rescheduled days by lesson and retries just the schedule read',
        { tag: '@restart-web' }, async ({ page, coachApp }) => {
          const { url, databasePath, packageRegistryPath } = coachApp;
          install(packageRegistryPath);
          await setupOwner(page, url);
          await link(page, 'Certification catalog').click();
          const base = await enroll(page, manifest().title);
          const { read } = account(page, url);
          const progress = await read(base + '/progress');
          const first: Lesson = progress.lessons.find((l: Lesson) => l.id === 'iac-foundations');
          const second: Lesson = progress.lessons.find((l: Lesson) => l.id === 'state-model');
          const domain: Lesson = progress.lessons.find((l: Lesson) => l.id === 'check-iac');
          const entry = link(page, 'My Terraform study record');
          const overview = link(page, 'Course overview');
          const plan = page.getByRole('region', { name: 'Course study plan' });
          const rows = page.locator('.study-record > li');
          const row = (lesson: Lesson) => rows.filter({ has: link(page, lesson.title) });
          const planPath = base + '/study-plan';
          const recordHash = '#' + base.slice(1) + '/completion';
          const reads: string[] = [], writes: string[] = [];
          page.on('request', req => {
            if (new URL(page.url()).hash !== recordHash) return;
            const path = new URL(req.url()).pathname;
            if (req.method() !== 'GET' && req.method() !== 'HEAD') writes.push(path);
            if (path === '/api/v1' + planPath || path.startsWith('/api/v1' + base + '/attempts/')) reads.push(path);
          });
          const expectedRead = '/api/v1' + planPath;
          await expect(plan.getByText('No lessons scheduled.')).toBeVisible();
          const emptyRead = saved(page, planPath, 'GET');
          await entry.click();
          expect((await emptyRead).entries).toEqual([]);
          await expect(rows).toHaveCount(24);
          await expect(rows.locator('time')).toHaveCount(0);
          await expect(page.getByRole('main').getByRole('alert')).toHaveCount(0);
          expect(reads).toEqual([expectedRead]);

          await overview.click();
          await saveStudyDate(page, base, first.id, '2027-03-14');
          await saveStudyDate(page, base, second.id, '2027-03-20');
          await openLesson(page, url, base, first);
          await button(page, 'Mark as studied').click();
          await expect(button(page, 'Mark as unread')).toBeVisible();
          await openLesson(page, url, base, domain);
          const result = await submit(page, base, await start(page, base), 0);
          await overview.click();
          await entry.click();
          await expect(row(first)).toContainText('Marked studied · Scheduled for Mar 14, 2027');
          await expect(row(second)).toContainText('No study mark · Scheduled for Mar 20, 2027');
          await expect(rows.filter({ hasText: 'Scheduled for' })).toHaveCount(2);
          expect(reads).toEqual([expectedRead, expectedRead]);

          await overview.click();
          await expect(plan.getByRole('link', { name: first.title })).toBeVisible();
          const changed = await saveStudyDate(page, base, first.id, '2027-11-07');
          const before = learnerDigest(databasePath);
          await test.step('Simulated 503 for the record date read, followed by a real retry', async () => {
            await page.route('**/api/v1' + planPath, r => r.fulfill({ status: 503, json: { detail: 'Simulated outage' } }), { times: 1 });
            await entry.click();
            const alert = page.getByRole('main').getByRole('alert');
            await expect(alert).toHaveCount(1);
            await expect(alert).toContainText('Study dates could not be loaded.');
            await expect(rows).toHaveCount(24);
            await expect(row(first)).toContainText('Marked studied');
            await expect(row(domain).getByRole('link', { name: 'Attempt 1 · Submitted · 0 / 2' })).toHaveAttribute('href',
              '#' + formPath(base, result).slice(1));
            await expect(rows.filter({ hasText: 'Scheduled for' })).toHaveCount(0);
            await alert.getByRole('button', { name: 'Retry study dates' }).press('Enter');
            await expect(row(first)).toContainText('Marked studied · Scheduled for Nov 7, 2027');
            await expect(row(first).locator('time')).toHaveAttribute('datetime', '2027-11-07');
            await expect(row(second)).toContainText('No study mark · Scheduled for Mar 20, 2027');
            await expect(alert).toHaveCount(0);
          });
          expect(reads).toEqual(Array(4).fill(expectedRead));
          expect(writes).toEqual([]);
          expect(learnerDigest(databasePath)).toEqual(before);
          expect(await read(planPath)).toEqual(changed);
          expect(frozen(await read(formPath(base, result)))).toEqual(frozen(result));
        });

      test('removes only explicitly selected dates and refreshes a stale removal from a second real tab',
        { tag: '@restart-web' }, async ({ page, context, coachApp }, info) => {
          test.setTimeout(120_000);
          expect(Boolean(process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR), 'Use the isolated production frontend').toBe(true);
          const { url, databasePath, packageRegistryPath } = coachApp;
          install(packageRegistryPath);
          await setupOwner(page, url);
          await link(page, 'Certification catalog').click();
          const course = manifest();
          const base = await enroll(page, course.title);
          const { read } = account(page, url);
          const progress = await read(base + '/progress');
          const lesson = (id: string): Lesson => progress.lessons.find((item: Lesson) => item.id === id);
          const first = lesson('iac-foundations'), second = lesson('state-model'), domain = lesson('check-iac');
          const firstDate = '2027-03-14', assessmentDate = '2027-03-20', replacementDate = '2027-11-07';
          const planPath = base + '/study-plan';
          const plan = (tab: Page) => tab.getByRole('region', { name: 'Course study plan', exact: true });
          const selectedDate = (tab: Page) => plan(tab).getByRole('region', { name: 'Selected saved study date', exact: true });
          const removeButton = (tab: Page) => plan(tab).getByRole('button', { name: 'Remove study date', exact: true });
          const rows = page.locator('.study-record > li');
          const row = (item: Lesson) => rows.filter({ has: link(page, item.title) });
          const entry = link(page, 'My Terraform study record'), overview = link(page, 'Course overview');
          await expect(plan(page).getByText('No lessons scheduled.', { exact: true })).toBeVisible();
          await expect(calendarAction(page)).toHaveCount(0);
          await saveStudyDate(page, base, first.id, firstDate);
          const initialPlan = await saveStudyDate(page, base, domain.id, assessmentDate);
          expect(initialPlan.entries).toHaveLength(2);
          await openLesson(page, url, base, first);
          await button(page, 'Mark as studied').click();
          await expect(button(page, 'Mark as unread')).toBeVisible();
          await openLesson(page, url, base, domain);
          const result = await submit(page, base, await start(page, base), 0);
          await openLesson(page, url, base, second);
          const active = await start(page, base);
          const chosen = await answer(page, active.questions[0], course, true);
          await button(page, 'Save answers').click();
          await expect(page.getByRole('status')).toHaveText('Answers saved to your account.');
          const partial = await read(formPath(base, active));
          await overview.click();
          await expect(plan(page).getByRole('link', { name: first.title, exact: true })).toBeVisible();
          const originalState = learnerDigest(databasePath);
          const writes: string[] = [];
          page.on('request', request => {
            if (!['GET', 'HEAD'].includes(request.method())) writes.push(request.method() + ' ' + new URL(request.url()).pathname);
          });

          async function viewRecord(dates: Record<string, string>) {
            const before = learnerDigest(databasePath);
            writes.length = 0;
            await entry.click();
            await expect(rows).toHaveCount(24);
            await expect(rows.filter({ hasText: 'Scheduled for' })).toHaveCount(Object.keys(dates).length);
            for (const item of [first, domain]) {
              if (dates[item.id]) await expect(row(item).locator(`time[datetime="${dates[item.id]}"]`)).toBeVisible();
              else await expect(row(item)).not.toContainText('Scheduled for');
            }
            await expect(row(first)).toContainText('Marked studied');
            await expect(row(domain).getByRole('link', { name: 'Attempt 1 · Submitted · 0 / 2' })).toHaveAttribute('href', '#' + formPath(base, result).slice(1));
            await expect(row(second).getByRole('link', { name: 'Resume practice · Attempt 1' })).toHaveAttribute('href', '#' + formPath(base, active).slice(1));
            await expect(row(second).locator(`time[datetime="${active.deadline_at}"]`)).toBeVisible();
            expect(writes).toEqual([]);
            expect(learnerDigest(databasePath)).toEqual(before);
          }

          async function remove(tab: Page, id: string, revision: number, status = 200) {
            await plan(tab).getByLabel('Lesson to schedule').selectOption(id);
            const pending = tab.waitForResponse(response => new URL(response.url()).pathname === '/api/v1' + planPath + '/lessons/' + id
              && response.request().method() === 'DELETE');
            await removeButton(tab).press('Enter');
            const response = await pending;
            expect(response.status()).toBe(status);
            expect(new URL(response.url()).searchParams.get('revision')).toBe(String(revision));
            return response.json();
          }

          const scheduled = (firstDay: string | null) => [
            ...(firstDay ? [{ ...first, date: firstDay }] : []), { ...domain, date: assessmentDate },
          ];
          const enrollmentId = base.split('/').at(-1)!;
          const initialUids = await downloadStudyCalendar(page, info, 'saved-lesson-and-assessment', scheduled(firstDate), enrollmentId);
          const savedEntries: EnrollmentStudyPlan['entries'] = initialPlan.entries;
          expect(initialUids).toEqual(Object.fromEntries(savedEntries.map(entry =>
            [entry.lesson_id, 'cloudforge-study-' + encodeURIComponent(entry.id) + '@cloudforge.local'])));
          expect(learnerDigest(databasePath)).toEqual(originalState);
          await plan(page).getByLabel('Lesson to schedule').selectOption(first.id);
          await plan(page).getByLabel('Study date', { exact: true }).fill(replacementDate);
          await expect(plan(page).getByRole('button', { name: 'Save study date', exact: true })).toBeEnabled();
          await downloadStudyCalendar(page, info, 'calendar-excludes-draft', scheduled(firstDate), enrollmentId, initialUids);
          await expect(plan(page).getByLabel('Study date', { exact: true })).toHaveValue(replacementDate);
          await expect(plan(page).getByRole('button', { name: 'Save study date', exact: true })).toBeEnabled();
          await expect(page.getByRole('dialog')).toHaveCount(0);
          expect(learnerDigest(databasePath)).toEqual(originalState);
          expect(writes).toEqual([]);
          const calendarImage = info.outputPath('study-calendar-with-unsaved-draft.png');
          await plan(page).screenshot({ path: calendarImage });
          await info.attach('study-calendar-with-unsaved-draft', { path: calendarImage, contentType: 'image/png' });
          expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

          // Editing a field, changing selection and navigating never remove a saved date.
          await plan(page).getByLabel('Lesson to schedule').selectOption(first.id);
          await expect(selectedDate(page)).toContainText(first.title);
          await expect(selectedDate(page).locator('time')).toHaveAttribute('datetime', firstDate);
          await plan(page).getByLabel('Study date', { exact: true }).fill('');
          await expect(selectedDate(page).locator('time')).toHaveAttribute('datetime', firstDate);
          await expect(plan(page).getByRole('button', { name: 'Save study date', exact: true })).toBeDisabled();
          await plan(page).getByLabel('Lesson to schedule').selectOption('provider-boundaries');
          await expect(removeButton(page)).toHaveCount(0);
          await plan(page).getByLabel('Lesson to schedule').selectOption(domain.id);
          await expect(selectedDate(page).locator('time')).toHaveAttribute('datetime', assessmentDate);
          await plan(page).getByLabel('Study date', { exact: true }).fill('');
          expect(writes).toEqual([]);
          await viewRecord({ [first.id]: firstDate, [domain.id]: assessmentDate });
          expect(await read(planPath)).toEqual(initialPlan);
          expect(learnerDigest(databasePath)).toEqual(originalState);
          await overview.click();
          await plan(page).getByLabel('Lesson to schedule').selectOption(first.id);
          const dateInput = plan(page).getByLabel('Study date', { exact: true });
          await expect(dateInput).toHaveValue(firstDate);
          await expect(plan(page).getByRole('button', { name: 'Save study date', exact: true })).toBeDisabled();
          await dateInput.focus();
          // Chromium may tab through the native date segments/calendar control
          // before leaving the input. The next outside control must be Remove.
          const removeFocused = () => removeButton(page).evaluate(element => element === document.activeElement);
          for (let tab = 0; tab < 5 && !(await removeFocused()); tab++) {
            await page.keyboard.press('Tab');
            if (!(await removeFocused())) await expect(dateInput).toBeFocused();
          }
          await expect(removeButton(page)).toBeFocused();
          await expect(removeButton(page)).toHaveAccessibleDescription(`Saved study date for ${first.title}: Mar 14, 2027.`);
          const removed = await remove(page, first.id, initialPlan.revision);
          expect(removed).toMatchObject({ revision: initialPlan.revision + 1, entries: [initialPlan.entries.find((item: { lesson_id: string }) => item.lesson_id === domain.id)] });
          await expect(removeButton(page)).toHaveCount(0);
          const afterRemoval = learnerDigest(databasePath);
          await downloadStudyCalendar(page, info, 'calendar-after-removal', scheduled(null), enrollmentId, initialUids);
          expect(learnerDigest(databasePath)).toEqual(afterRemoval);
          await viewRecord({ [domain.id]: assessmentDate });
          await capture(page, info, 'study-record-one-date-removed');
          await overview.click();
          const restored = await saveStudyDate(page, base, first.id, firstDate);
          expect(restored.entries).toEqual(initialPlan.entries);

          const stale = await context.newPage();
          try {
            await stale.goto(route(url, base));
            await plan(stale).getByLabel('Lesson to schedule').selectOption(first.id);
            await expect(selectedDate(stale).locator('time')).toHaveAttribute('datetime', firstDate);
            const changed = await saveStudyDate(page, base, first.id, replacementDate);
            const afterMove = learnerDigest(databasePath);
            await downloadStudyCalendar(page, info, 'calendar-moved-date-stable-uid', scheduled(replacementDate), enrollmentId, initialUids);
            expect(learnerDigest(databasePath)).toEqual(afterMove);
            await expect(selectedDate(stale).locator('time')).toHaveAttribute('datetime', firstDate);
            const deletes: string[] = [];
            stale.on('request', request => { if (request.method() === 'DELETE') deletes.push(request.url()); });
            const refreshed = saved(stale, planPath, 'GET');
            expect(await remove(stale, first.id, restored.revision, 409)).toMatchObject({ code: 'plan_revision' });
            expect(await refreshed).toEqual(changed);
            await expect(plan(stale).getByRole('status')).toHaveText(
              'Study dates changed. Review the updated saved date and select Remove study date again if you still want to remove it.');
            await expect(plan(stale).getByLabel('Study date', { exact: true })).toHaveValue(replacementDate);
            await expect(selectedDate(stale)).toContainText(first.title);
            await expect(selectedDate(stale).locator('time')).toHaveAttribute('datetime', replacementDate);
            expect(deletes).toHaveLength(1); // Conflict refresh must not retry deletion automatically.
            expect(await read(planPath)).toEqual(changed);
            const imagePath = info.outputPath('refreshed-removal-date.png');
            await plan(stale).screenshot({ path: imagePath });
            await info.attach('refreshed-removal-date', { path: imagePath, contentType: 'image/png' });
            expect(await stale.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
            const afterRetry = await remove(stale, first.id, changed.revision);
            expect(afterRetry.entries).toEqual(removed.entries);
            const empty = await remove(stale, domain.id, afterRetry.revision);
            expect(empty).toMatchObject({ revision: afterRetry.revision + 1, entries: [] });
            await expect(plan(stale).getByText('No lessons scheduled.', { exact: true })).toBeVisible();
            await expect(removeButton(stale)).toHaveCount(0);
            await expect(calendarAction(stale)).toHaveCount(0);
          } finally {
            await stale.close();
          }
          await page.reload();
          await expect(plan(page).getByText('No lessons scheduled.', { exact: true })).toBeVisible();
          await expect(calendarAction(page)).toHaveCount(0);
          await viewRecord({});
          expect((await read(planPath)).entries).toEqual([]);
          expect(frozen(await read(formPath(base, result)))).toEqual(frozen(result));
          expect(frozen(await read(formPath(base, active)))).toEqual(frozen(partial));
          const withoutDates = (state: Record<string, string>) => Object.fromEntries(Object.entries(state).filter(([table]) => table !== 'study_plans'));
          expect(withoutDates(learnerDigest(databasePath))).toEqual(withoutDates(originalState));
          await capture(page, info, 'study-record-final-dates-empty');
          await row(second).getByRole('link', { name: 'Resume practice · Attempt 1' }).click();
          await expect(page.getByRole('radio', { name: chosen, exact: true })).toBeChecked();
          await expect(page.locator('time')).toHaveAttribute('datetime', active.deadline_at);
        });
    });

    test('study record opens each equal-score result and resumes the original active attempt',
      { tag: '@restart-web' }, async ({ page, coachApp }, info) => {
        test.setTimeout(120_000);
        const { url, databasePath, packageRegistryPath } = coachApp;
        install(packageRegistryPath);
        await setupOwner(page, url);
        const { read } = account(page, url);
        const course = manifest();
        await link(page, 'Certification catalog').click();
        const base = await enroll(page, course.title);
        const progress = await read(base + '/progress');
        const lessons = new Map<string, Lesson>(progress.lessons.map((lesson: Lesson) => [lesson.id, lesson]));
        const title = 'My Terraform study record';
        const heading = page.getByRole('heading', { level: 1, name: title });
        const entry = link(page, title);
        const rows = page.locator('.study-record > li');
        const row = (id: string) => rows.filter({ has: link(page, lessons.get(id)!.title) });
        const writes: string[] = [], attemptReads: string[] = [];
        page.on('request', req => {
          const path = new URL(req.url()).pathname;
          if (!['GET', 'HEAD'].includes(req.method())) writes.push(path);
          if (req.method() === 'GET' && path.startsWith('/api/v1' + base + '/attempts/')) attemptReads.push(path);
        });
        const empty = learnerDigest(databasePath);
        await entry.press('Enter');
        await expect(heading).toBeFocused();
        await expect(page.getByText('No saved practice attempts yet.')).toBeVisible();
        await expect(rows.locator(':scope > a')).toHaveText(course.study_path.map(id => lessons.get(id)!.title));
        await expect(rows.filter({ hasText: 'No study mark' })).toHaveCount(14);
        for (const id of checks) await expect(row(id)).toContainText('· Assessment');
        await expect(link(page, 'Show my AI-103 evidence by criterion')).toHaveCount(0);
        expect(learnerDigest(databasePath)).toEqual(empty);
        expect(writes).toEqual([]);
        expect(attemptReads).toEqual([]);

        await link(page, 'Course overview').click();
        const plan = await schedule(page, base, 'iac-foundations', 4);
        await openLesson(page, url, base, lessons.get('iac-foundations')!);
        await button(page, 'Mark as studied').click();
        await expect(button(page, 'Mark as unread')).toBeVisible();
        await link(page, 'Course overview').click();
        await entry.click();
        await expect(row('iac-foundations')).toContainText('Marked studied');
        const results: Form[] = [];
        for (let index = 0; index < 2; index++) {
          await openLesson(page, url, base, lessons.get('check-iac')!);
          const form = await start(page, base);
          for (const [i, item] of form.questions.entries()) await answer(page, item, course, i === 1);
          results.push(await submit(page, base, form, 1));
        }
        const [original, retry] = results;
        expect(retry.id).not.toBe(original.id);
        await openLesson(page, url, base, lessons.get('state-model')!);
        const active = await start(page, base);
        const activeChoice = await answer(page, active.questions[0], course, true);
        await button(page, 'Save answers').click();
        await expect(page.getByRole('status')).toHaveText('Answers saved to your account.');
        const partial = await read(formPath(base, active));
        expect(partial.deadline_at).toBe(active.deadline_at);
        expect(partial.questions[0].selected_option_id).toBeTruthy();

        const before = learnerDigest(databasePath);
        writes.length = 0;
        attemptReads.length = 0;
        await link(page, 'Course overview').click();
        await entry.press('Enter');
        await expect(heading).toBeFocused();
        const originalLink = row('check-iac').getByRole('link', { name: 'Attempt 1 · Submitted · 1 / 2' });
        const retryLink = row('check-iac').getByRole('link', { name: 'Attempt 2 · Submitted · 1 / 2' });
        const activeLink = row('state-model').getByRole('link', { name: 'Resume practice · Attempt 1' });
        await expect(originalLink).toHaveAttribute('href', '#' + formPath(base, original).slice(1));
        await expect(retryLink).toHaveAttribute('href', '#' + formPath(base, retry).slice(1));
        await expect(activeLink).toHaveAttribute('href', '#' + formPath(base, active).slice(1));
        await expect(row('state-model').locator('time')).toHaveAttribute('datetime', active.deadline_at);
        await expect(row('state-model')).toContainText('No study mark');
        expect(attemptReads).toEqual([]);
        await capture(page, info, 'terraform-study-record');
        if (mobile) {
          const tops = await rows.evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().top));
          expect(tops).toEqual([...tops].sort((a, b) => a - b));
        }
        await retryLink.focus();
        await page.keyboard.press('Tab');
        await expect(originalLink).toBeFocused();
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL(route(url, formPath(base, original)));
        const missed = page.getByRole('group', { name: original.questions[0].prompt, exact: true });
        const exercise = await openFreshIacEvidence(missed);
        await exercise.getByRole('radio').first().check();
        await exercise.locator('summary').first().press('Enter');
        await expect(exercise.getByRole('heading', { name: 'Read the plan' })).toBeVisible();
        await page.goBack();
        await expect(heading).toBeFocused();
        await retryLink.click();
        await expect(page).toHaveURL(route(url, formPath(base, retry)));
        await expect(page.getByRole('heading', { name: '1 / 2' })).toBeVisible();
        await page.goBack();
        await activeLink.click();
        await expect(page).toHaveURL(route(url, formPath(base, active)));
        await expect(page.getByRole('radio', { name: activeChoice, exact: true })).toBeChecked();
        await expect(page.locator('time')).toHaveAttribute('datetime', active.deadline_at);
        expect(attemptReads).toEqual([original, retry, active].map(form => '/api/v1' + formPath(base, form)));
        expect(writes).toEqual([]);
        expect(learnerDigest(databasePath)).toEqual(before);
        for (const form of [original, retry, partial]) expect(frozen(await read(formPath(base, form)))).toEqual(frozen(form));
        expect(await read(base + '/study-plan')).toEqual(plan);

        await test.step('Synthetic newer offer, expired summary, and future enrollment', async () => {
          const current = await read(base + '/progress');
          const projected = { ...current, course: { ...current.course, package_revision: 99 },
            attempts: current.attempts.map((a: Form) => a.id === active.id ? { ...a, status: 'expired', score: 1 } : a) };
          await page.route('**/api/v1' + base + '/progress', r => r.fulfill({ json: projected }));
          await link(page, 'Course overview').click();
          const overviewPlan = page.getByRole('region', { name: 'Course study plan', exact: true });
          await overviewPlan.getByLabel('Lesson to schedule').selectOption('iac-foundations');
          await expect(overviewPlan.getByLabel('Study date', { exact: true })).toHaveValue(plan.entries[0].scheduled_date);
          await expect(overviewPlan.getByRole('region', { name: 'Selected saved study date', exact: true }).locator('time'))
            .toHaveAttribute('datetime', plan.entries[0].scheduled_date);
          await expect(overviewPlan.getByRole('button', { name: 'Remove study date', exact: true })).toBeVisible();
          await expect(overviewPlan.getByRole('heading', { level: 3, name: /^(Today|Upcoming|Earlier)$/ })).toHaveCount(1);
          const originalUids = await downloadStudyCalendar(page, info, 'calendar-with-synthetic-newer-offer',
            [{ ...lessons.get('iac-foundations')!, date: plan.entries[0].scheduled_date }], base.split('/').at(-1)!);
          await entry.click();
          await expect(row('state-model').getByRole('link', { name: /Attempt 1 · Expired/ })).toHaveAttribute('href',
            '#' + formPath(base, active).slice(1));
          await expect(activeLink).toHaveCount(0);
          await expect(row('iac-foundations').locator('time')).toHaveAttribute('datetime', plan.entries[0].scheduled_date);
          // Only public syllabus display text is projected; the saved plan and all
          // assessment records stay real. Long UTF-8 text must unfold losslessly.
          const syntheticTitle = 'Synthetic title: comma, semicolon; slash\\ and newline\n' + 'é漢字🌱'.repeat(24);
          projected.lessons = current.lessons.map((lesson: Lesson) => lesson.id === 'iac-foundations' ? { ...lesson, title: syntheticTitle } : lesson);
          await link(page, 'Course overview').click();
          await expect(overviewPlan.getByLabel('Study date', { exact: true })).toHaveValue(plan.entries[0].scheduled_date);
          await downloadStudyCalendar(page, info, 'calendar-synthetic-escaped-unicode-title',
            [{ id: 'iac-foundations', title: syntheticTitle, date: plan.entries[0].scheduled_date }], base.split('/').at(-1)!, originalUids);
          await entry.click();
          projected.lessons = current.lessons;
          projected.course.enrolled_revision = 99;
          await page.reload();
          await expect(page.getByRole('heading', { name: 'Course link unavailable' })).toBeVisible();
          await link(page, 'Course overview').click();
          await expect(page.getByRole('heading', { name: course.title, exact: true })).toBeVisible();
          await expect(entry).toHaveCount(0);
          await overviewPlan.getByLabel('Lesson to schedule').selectOption('iac-foundations');
          await expect(overviewPlan.getByLabel('Study date', { exact: true })).toHaveValue(plan.entries[0].scheduled_date);
          await expect(overviewPlan.getByRole('button', { name: 'Remove study date', exact: true })).toHaveCount(0);
          await expect(calendarAction(page)).toHaveCount(0);
          await expect(overviewPlan.getByRole('heading', { level: 3, name: /^(Today|Upcoming|Earlier)$/ })).toHaveCount(0);
          await expect(overviewPlan.getByRole('link', { name: lessons.get('iac-foundations')!.title })).toBeVisible();
          await expect(overviewPlan.getByRole('region', { name: 'Selected saved study date', exact: true })).toHaveCount(0);
          expect(writes).toEqual([]);
          expect(learnerDigest(databasePath)).toEqual(before);
        });
      });

    test('opens optional lesson practice beside a submitted miss and reopens the exact saved result',
      { tag: '@restart-web' }, async ({ page, coachApp }, info) => {
        test.setTimeout(120_000);
        const { url, databasePath, packageRegistryPath } = coachApp;
        install(packageRegistryPath);
        await setupOwner(page, url);
        const { read, save } = account(page, url);
        const course = manifest();
        await link(page, 'Certification catalog').click();
        const base = await enroll(page, course.title);
        const progress = await read(base + '/progress');
        const domain = progress.lessons.find((lesson: Lesson) => lesson.id === 'check-iac');
        const studyPlan = await schedule(page, base, 'iac-foundations', 3);
        await openLesson(page, url, base, domain);
        const form = await start(page, base);
        const title = 'What actually changed at Cedar?';
        await expect(button(page, title)).toHaveCount(0);
        const [miss, hit] = form.questions;
        const selection = await answer(page, miss, course, false);
        await answer(page, hit, course, true);
        const result = await submit(page, base, form, 1);
        const path = formPath(base, result);
        const feedback = result.review!.find(row => row.item_id === miss.id)!;
        const target = feedback.review_lessons!.find(lesson => lesson.id === 'iac-foundations')!;
        expect(target).toBeDefined();
        const missed = page.getByRole('group', { name: miss.prompt, exact: true });
        const correct = page.getByRole('group', { name: hit.prompt, exact: true });
        const trigger = missed.getByRole('button', { name: title, exact: true });
        const reviewLink = missed.getByRole('link', { name: 'Review ' + target.title, exact: true });
        await expect(correct.getByRole('button')).toHaveCount(0);
        await expect(reviewLink).toHaveAttribute('href', '#' + base.slice(1) + '/lessons/iac-foundations');
        const active = await save('post', base + '/attempts', { lesson_id: 'state-model' }, { 'Idempotency-Key': crypto.randomUUID() });
        const activePath = formPath(base, active);
        const partial = await save('put', activePath + '/responses/' + active.questions[0].id,
          { option_id: active.questions[0].options[0].id, revision: active.revision });
        const before = learnerDigest(databasePath);
        const writes: string[] = [];
        page.on('request', req => { if (!['GET', 'HEAD'].includes(req.method())) writes.push(req.method() + ' ' + req.url()); });
        await expect(missed.getByText('Optional, unscored practice on this lesson’s broader topic.')).toBeVisible();
        await exerciseIacEvidence(page, missed, mobile, info, 'submitted-miss');
        await expect(missed.getByText(feedback.explanation, { exact: true })).toBeVisible();
        const originalChoice = missed.getByRole('radio', { name: selection, exact: true });
        await expect(originalChoice).toBeChecked();
        await expect(originalChoice).toBeDisabled();
        await expect(page.getByRole('heading', { name: '1 / 2', exact: true })).toBeVisible();
        await reviewLink.click();
        await expect(page.getByRole('heading', { level: 1, name: target.title })).toBeVisible();
        await link(page, 'Course overview').click();
        await page.getByRole('region', { name: 'Saved practice' }).getByRole('link', { name: 'Open result' }).click();
        await expect(page).toHaveURL(route(url, path));
        await openFreshIacEvidence(missed);
        expect(writes).toEqual([]);
        expect(learnerDigest(databasePath)).toEqual(before);
        expect(frozen(await read(path))).toEqual(frozen(result));
        expect(frozen(await read(activePath))).toEqual(frozen(partial));
        expect(await read(base + '/study-plan')).toEqual(studyPlan);

        await test.step('Synthetic newer offer with the original saved result', async () => {
          const current = await read(base + '/progress');
          await page.route('**/api/v1' + base + '/progress', r => r.fulfill({ json: {
            ...current, course: { ...current.course, package_revision: 99 },
          } }));
          await page.reload();
          await openFreshIacEvidence(missed);
        });
        await test.step('Synthetic duplicate, additional, and unmapped targets across two missed findings', async () => {
          const second = progress.lessons.find((lesson: Lesson) => lesson.id === 'state-model') as Lesson;
          const unknown = { id: 'check-iac', title: domain.title };
          const projected = { ...result, score: 0, review: result.review!.map(row => ({
            ...row, correct: false, review_lessons: row.item_id === miss.id ? [target, target, { id: second.id, title: second.title }, unknown] : [target],
          })) };
          await page.route('**/api/v1' + path, r => r.fulfill({ json: projected }));
          await page.reload();
          await expect(trigger).toHaveCount(1);
          await expect(missed.getByRole('button', { name: 'What does Terraform know about this instance?', exact: true })).toHaveCount(1);
          await expect(missed.getByRole('button')).toHaveCount(2);
          await expect(missed.getByRole('link', { name: 'Review ' + unknown.title })).toHaveAttribute('href',
            '#' + base.slice(1) + '/lessons/check-iac');
          const first = await openFreshIacEvidence(missed);
          await first.getByRole('radio').first().check();
          await first.locator('summary').click();
          await openFreshIacEvidence(correct);
          await expect(first).toBeHidden();
          await openFreshIacEvidence(missed);
        });
        await test.step('Synthetic future saved result with a real revision 1 enrollment', async () => {
          await page.unroute('**/api/v1' + base + '/progress');
          await page.unroute('**/api/v1' + path);
          await page.route('**/api/v1' + path, r => r.fulfill({ json: { ...result, pack_revision: 99 } }));
          await page.reload();
          await expect(reviewLink).toBeVisible();
          await expect(missed.getByText(feedback.explanation, { exact: true })).toBeVisible();
          await expect(missed.getByRole('button')).toHaveCount(0);
        });
        expect(writes).toEqual([]);
      });

    test('explicit switching preserves Terraform, AI-103 and CKA answers, original grades, dates and active attempts',
      { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
        test.setTimeout(150_000);
        expect(Boolean(process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR)).toBe(true);
        const { url, packageRegistryPath } = coachApp;
        install(packageRegistryPath);
        execFileSync(resolve('.venv/bin/python'), [resolve('scripts/install-ai103-pilot.py'), '--registry', packageRegistryPath, '--revision', '3']);
        await setupOwner(page, url);
        const { read, save } = account(page, url);
        const ckaLesson = 'cka-service-selectors';
        const firstCKA = await save('post', '/attempts', { lesson_id: ckaLesson }, { 'Idempotency-Key': crypto.randomUUID() });
        const ckaGrade = await save('post', '/attempts/' + firstCKA.id + '/submit', {});
        const cka = await save('post', '/attempts', { lesson_id: ckaLesson }, { 'Idempotency-Key': crypto.randomUUID() });
        const ckaChoice = cka.questions[0].options[0];
        const ckaDraft = await save('put', '/attempts/' + cka.id + '/responses/' + cka.questions[0].id,
          { revision: cka.revision, option_id: ckaChoice.id });
        await save('put', '/study-plan', { weekly_minutes: 90, start_date: new Date().toISOString().slice(0, 10), revision: null });
        // Create actual saved static-check evidence and an accepted due review through
        // the supported API; no synthetic terminal observation or clock edit is used.
        const repair = await seedPolicyRepair(page, url, false);
        const reviewPath = '/coach/followups/' + repair.repair.id;
        const reviewDay = new Date(Date.parse(repair.offer.suggested_date + 'T12:00:00Z') - 3 * 86_400_000).toISOString().slice(0, 10);
        await save('post', reviewPath, { command: 'accept', revision: repair.offer.revision, scheduled_date: reviewDay });
        const { session: activeCKACoach } = await save('post', '/coach/start', { scope: 'dashboard' });
        expect(activeCKACoach).toMatchObject({ action: 'followup', target_id: repair.repair.id });
        const dueCKAReview = await read(reviewPath);
        const ckaPlan = await read('/study-plan');
        const session = await read('/auth/session');
        const ckaPosition = await page.request.put(url + '/api/v1/course/resume', {
          headers: { Origin: url, 'X-CSRF-Token': session.csrf_token }, data: { kind: 'practice', lesson_id: ckaLesson },
        });
        expect(ckaPosition.status()).toBe(204);
        await link(page, 'Certification catalog').click();

        const ai = await enroll(page, manifest(aiRelease).title);
        const aiPlan = await schedule(page, ai, 'check-plan', 3);
        const aiLesson = (await read(ai + '/progress')).lessons.find((lesson: Lesson) => lesson.id === 'check-plan');
        await openLesson(page, url, ai, aiLesson);
        const aiInitial = await start(page, ai, 3);
        const aiGrade = await submit(page, ai, aiInitial, 0);
        await openLesson(page, url, ai, aiLesson);
        const aiActive = await start(page, ai, 3);
        const aiChoice = aiActive.questions[0].options[0];
        await page.getByRole('group', { name: aiActive.questions[0].prompt, exact: true }).getByRole('radio', { name: aiChoice.text, exact: true }).check();
        await switchAndSave(page);
        const aiDraft = await read(formPath(ai, aiActive));
        expect(aiDraft.questions.filter((q: Item) => q.selected_option_id)).toHaveLength(1);

        const course = manifest();
        const terraform = await enroll(page, course.title);
        const terraformPlan = await schedule(page, terraform, course.study_path[0], 5);
        const tfLesson = (await read(terraform + '/progress')).lessons.find((lesson: Lesson) => lesson.id === course.study_path[0]);
        await openLesson(page, url, terraform, tfLesson);
        const tfInitial = await start(page, terraform);
        const terraformGrade = await submit(page, terraform, tfInitial, 0);
        await openLesson(page, url, terraform, tfLesson);
        const terraformActive = await start(page, terraform);
        const terraformChoice = await answer(page, terraformActive.questions[0], course, true);
        await switchAndSave(page);
        const terraformDraft = await read(formPath(terraform, terraformActive));
        expect(terraformDraft.questions.filter((q: Item) => q.selected_option_id)).toHaveLength(1);
        const ckaTitle = (await read('/certifications')).courses.find((entry: { is_cka: boolean }) => entry.is_cka).title;

        const verify = async () => {
          await page.goto(url + '/#certifications');
          await article(page, ckaTitle).getByRole('link', { name: 'Resume course', exact: true }).click();
          await expect(button(page, 'Go to question 1, answered')).toBeVisible();
          await button(page, 'Go to question 1, answered').click();
          await expect(page.getByRole('radio', { name: ckaChoice.text, exact: true })).toBeChecked();
          expect(frozen(await read('/attempts/' + cka.id))).toEqual(frozen(ckaDraft));
          await link(page, 'Certification catalog').click();
          await article(page, manifest(aiRelease).title).getByRole('link', { name: 'Resume course', exact: true }).click();
          await expect(page).toHaveURL(u => u.origin === url && u.hash === '#' + formPath(ai, aiActive).slice(1));
          await expect(page.getByRole('radio', { name: aiChoice.text, exact: true })).toBeChecked();
          await expect(page.locator('time')).toHaveAttribute('datetime', aiActive.deadline_at);
          await link(page, 'Switch course').click();
          await article(page, course.title).getByRole('link', { name: 'Resume course', exact: true }).click();
          await expect(page).toHaveURL(u => u.origin === url && u.hash === '#' + formPath(terraform, terraformActive).slice(1));
          await expect(page.getByRole('radio', { name: terraformChoice, exact: true })).toBeChecked();
          await expect(page.locator('time')).toHaveAttribute('datetime', terraformActive.deadline_at);
          expect(frozen(await read(formPath(ai, aiActive)))).toEqual(frozen(aiDraft));
          expect(frozen(await read(formPath(terraform, terraformActive)))).toEqual(frozen(terraformDraft));
          expect(frozen(await read('/attempts/' + firstCKA.id))).toEqual(frozen(ckaGrade));
          expect(frozen(await read(formPath(ai, aiInitial)))).toEqual(frozen(aiGrade));
          expect(frozen(await read(formPath(terraform, tfInitial)))).toEqual(frozen(terraformGrade));
          expect(await read('/study-plan')).toEqual(ckaPlan);
          expect((await read('/coach?scope=dashboard')).session).toEqual(activeCKACoach);
          expect(await read(reviewPath)).toEqual(dueCKAReview);
          expect(await read(ai + '/study-plan')).toEqual(aiPlan);
          expect(await read(terraform + '/study-plan')).toEqual(terraformPlan);
          expect((await read(ai + '/progress')).resume).toMatchObject({ kind: 'practice', target_id: aiActive.id });
          expect((await read(terraform + '/progress')).resume).toMatchObject({ kind: 'practice', target_id: terraformActive.id });
        };
        await verify();
        await capture(page, testInfo, 'three-course-switch-before-restart');
        await coachApp.restartApp();
        await verify();
        await capture(page, testInfo, 'three-course-switch-after-restart');
        expect((await page.request.get(url + '/api/v1' + ai + '/attempts/' + terraformActive.id)).status()).toBe(404);
        expect((await page.request.get(url + '/api/v1' + terraform + '/attempts/' + aiActive.id)).status()).toBe(404);
        await record(testInfo, 'preserved-course-state', {
          cka: { attempt: cka.id, originalGrade: firstCKA.id, deadline: ckaDraft.deadline_at, plan: ckaPlan,
            activeCoachSession: activeCKACoach.id, dueReview: dueCKAReview.id, dueReviewDate: dueCKAReview.scheduled_date },
          ai103: { attempt: aiActive.id, originalGrade: aiInitial.id, deadline: aiDraft.deadline_at, plan: aiPlan },
          terraform: { attempt: terraformActive.id, originalGrade: tfInitial.id, deadline: terraformDraft.deadline_at, plan: terraformPlan },
          fullServiceRestarts: 1,
        });
      });
  });
}

test('every one of the 78 assigned questions keeps all private grading out of API projections and built JavaScript',
  { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
    test.setTimeout(120_000);
    const build = process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR;
    expect(Boolean(build), 'A real production JS scan is required').toBe(true);
    const { url, packageRegistryPath } = coachApp;
    install(packageRegistryPath);
    const course = manifest();
    const { read, save } = account(page, url);
    await setupOwner(page, url);
    await link(page, 'Certification catalog').click();
    const base = await enroll(page, course.title);
    const progress = await read(base + '/progress');
    const questions = Object.entries(course.activities).filter(([, asset]) => asset.kind === 'question');
    const privateValues: string[] = [];
    for (const [, asset] of questions) {
      privateValues.push(asset.private_grading_sha256!);
      const key = blob<Grade>(asset.private_grading_sha256!);
      if (key.explanation) privateValues.push(key.explanation);
      privateValues.push(...Object.values(key.option_explanations ?? {}));
    }
    const publicViews = [progress, await read('/certifications'), await read('/certifications/releases'), await read(base + '/study-plan')];
    const assigned = new Set<string>();
    const forms: Form[] = [];
    for (const lesson of progress.lessons as Lesson[]) {
      publicViews.push(await read(base + '/lessons/' + lesson.id));
      const form: Form = await save('post', base + '/attempts', { lesson_id: lesson.id }, { 'Idempotency-Key': crypto.randomUUID() });
      expect(form).toMatchObject({ pack_revision: 1, score: null, review: null, status: 'in_progress' });
      const reopened = await read(formPath(base, form));
      expect(frozen(reopened)).toEqual(frozen(form));
      publicViews.push(form, reopened);
      forms.push(form);
      form.questions.forEach(item => assigned.add(item.item_id));
    }
    publicViews.push(await read(base + '/progress'));
    expect(forms).toHaveLength(24);
    expect(questions).toHaveLength(78);
    expect([...assigned].sort()).toEqual(questions.map(([id]) => id).sort());
    const projected = JSON.stringify(publicViews);
    expect(projected).not.toMatch(/"correct_option_ids?"|"private_grading_sha256"|"option_explanations"|"review_lessons"/);
    for (const value of privateValues) {
      expect(projected.includes(JSON.stringify(value)), 'Private grading absent from learner API projections').toBe(false);
    }
    await page.goto(route(url, formPath(base, forms.find(form => form.lesson_id === 'integrated-capstone')!)));
    await expect(page.getByRole('heading', { name: 'Knowledge practice', exact: true })).toBeVisible();
    const html = await page.content();
    for (const value of privateValues) expect(html.includes(value), 'Private grading absent from pre-submit DOM').toBe(false);
    const folder = join(build!, '.next', 'static');
    const files = readdirSync(folder, { recursive: true, encoding: 'utf8' }).filter(name => name.endsWith('.js'));
    expect(files.length).toBeGreaterThan(0);
    for (const file of files) {
      const script = readFileSync(join(folder, file), 'utf8');
      for (const value of privateValues) {
        expect(script.includes(value) || script.includes(JSON.stringify(value).slice(1, -1)), 'Private grading absent from ' + file).toBe(false);
      }
    }
    await record(testInfo, 'privacy-coverage', {
      unsubmittedForms: forms.length, distinctAssignedQuestions: assigned.size,
      privateDigestsAndExplanationsChecked: privateValues.length, staticJavaScriptFiles: files.length,
      allPreSubmitScoresAndReviewsWithheld: true,
    });
  });

test('a second signed-in owner cannot read or mutate Terraform enrollment evidence or inherit its answers',
  { tag: '@restart-web' }, async ({ page, browser, coachApp }, testInfo) => {
    test.setTimeout(90_000);
    const { url, packageRegistryPath } = coachApp;
    install(packageRegistryPath);
    const course = manifest();
    await setupOwner(page, url);
    const { read, save } = account(page, url);
    await link(page, 'Certification catalog').click();
    const base = await enroll(page, course.title);
    const beforePlan = await schedule(page, base, 'iac-foundations', 2);
    const original: Form = await save('post', base + '/attempts', { lesson_id: 'check-iac' }, { 'Idempotency-Key': crypto.randomUUID() });
    const result: Form = await save('post', formPath(base, original) + '/submit', { revision: original.revision });
    const active: Form = await save('post', base + '/attempts', { lesson_id: 'iac-foundations' }, { 'Idempotency-Key': crypto.randomUUID() });
    const item = active.questions[0];
    const partial: Form = await save('put', formPath(base, active) + '/responses/' + item.id, { revision: active.revision, option_id: item.options[0].id });
    const before = await read(base + '/progress');
    const credentials = coachApp.seedSecondOwner();
    const otherContext = await browser.newContext();
    try {
      const other = await otherContext.newPage();
      await other.goto(url);
      await other.getByLabel('Email', { exact: true }).fill(credentials.email);
      await other.getByLabel('Password', { exact: true }).fill(credentials.password);
      await button(other, 'Sign in').click();
      await expect(other.getByTestId('dashboard-coach')).toBeEnabled();
      const foreign = account(other, url);
      const denied: string[] = [];
      for (const path of [base + '/progress', base + '/study-plan', base + '/lessons/iac-foundations', formPath(base, active), formPath(base, original)]) {
        const response = await other.request.get(url + '/api/v1' + path);
        expect(response.status(), path).toBe(404);
        const text = await response.text();
        expect(text).not.toContain(item.prompt);
        denied.push(path);
      }
      const session = await foreign.read('/auth/session');
      const headers = { Origin: url, 'X-CSRF-Token': session.csrf_token };
      const mutations = [
        await other.request.put(url + '/api/v1' + formPath(base, active) + '/responses/' + item.id,
          { headers, data: { revision: partial.revision, option_id: item.options[1].id } }),
        await other.request.post(url + '/api/v1' + formPath(base, active) + '/submit', { headers, data: { revision: partial.revision } }),
        await other.request.put(url + '/api/v1' + base + '/study-plan',
          { headers, data: { revision: beforePlan.revision, lesson_id: 'iac-foundations', scheduled_date: '2027-01-01' } }),
      ];
      for (const response of mutations) expect(response.status()).toBe(404);
      await other.goto(route(url, formPath(base, original)));
      await expect(other.getByRole('alert').filter({ hasText: 'Course enrollment not found' })).toBeVisible();
      expect(await other.locator('body').textContent()).not.toContain(original.questions[0].prompt);
      await other.goto(url + '/#certifications');
      const ownBase = await enroll(other, course.title);
      expect(ownBase).not.toBe(base);
      const own = await foreign.read(ownBase + '/progress');
      expect(own.attempts).toEqual([]);
      expect((await foreign.read(ownBase + '/study-plan')).entries).toEqual([]);
      await button(other, 'Start course').click();
      const ownForm = await start(other, ownBase);
      expect(ownForm.questions.every(question => question.selected_option_id === null)).toBe(true);
      expect((await other.request.get(url + '/api/v1' + ownBase + '/attempts/' + active.id)).status()).toBe(404);
      expect(frozen(await read(formPath(base, active)))).toEqual(frozen(partial));
      expect(frozen(await read(formPath(base, original)))).toEqual(frozen(result));
      expect(await read(base + '/study-plan')).toEqual(beforePlan);
      expect(await read(base + '/progress')).toEqual(before);
      await record(testInfo, 'owner-isolation', {
        deniedReads: denied.length, deniedMutations: mutations.length, separateEnrollment: true,
        originalPartialAnswerGradeDeadlineAndStudyDatePreserved: true,
      });
    } finally {
      await otherContext.close();
    }
  });

test('owner and invited learner keep separate Terraform study dates and saved IaC results',
  { tag: '@beta-invites' }, async ({ page: owner, browser, coachApp }) => {
    const { url, databasePath, packageRegistryPath } = coachApp;
    install(packageRegistryPath);
    const course = manifest();
    const lesson = 'iac-foundations';
    await setupOwner(owner, url);

    const email = 'terraform-learner@cloudforge.test';
    const invitation = execFileSync('.venv/bin/python', ['-m', 'cloudforge', 'issue-beta-invite'], {
      input: email + '\n', encoding: 'utf8', env: {
        ...process.env, CLOUDFORGE_BETA_INVITES: 'true', CLOUDFORGE_DATABASE_URL: 'sqlite:///' + databasePath,
      },
    });
    const code = invitation.match(/Invitation code \(expires in 24 hours\): ([A-Za-z0-9_-]{43})/)?.[1];
    if (!code) throw new Error('Expected an invitation for the disposable learner.');
    const context = await browser.newContext();
    try {
      const beta = await context.newPage();
      const api = account(beta, url);
      const password = crypto.randomUUID();
      const session = await api.read('/auth/session');
      const claim = await beta.request.post(url + '/api/v1/auth/beta-invitations/redeem', {
        headers: { Origin: url, 'X-CSRF-Token': session.csrf_token },
        data: { email, code, password, display_name: 'Terraform learner' },
      });
      expect(claim.status()).toBe(204);
      expect((await api.save('post', '/auth/login', { email, password })).user.beta_learner).toBe(true);

      async function prepare(page: Page, date: string, secondCorrect: boolean) {
        await page.goto(url + '/#certifications');
        const base = await enroll(page, course.title);
        const plan = await saveStudyDate(page, base, lesson, date);
        const progress = await account(page, url).read(base + '/progress');
        await openLesson(page, url, base, progress.lessons.find((item: Lesson) => item.id === 'check-iac'));
        const form = await start(page, base);
        const [miss, second] = form.questions;
        const selected = await answer(page, miss, course, false);
        await answer(page, second, course, secondCorrect);
        const result = await submit(page, base, form, secondCorrect ? 1 : 0);
        return { page, base, date, plan, miss, selected, result, path: formPath(base, result) };
      }

      const first = await prepare(owner, '2027-03-12', true);
      const second = await prepare(beta, '2027-03-15', false);
      expect(first.base).not.toBe(second.base);
      expect(first.result.id).not.toBe(second.result.id);
      const before = learnerDigest(databasePath);
      for (const [own, peer] of [[first, second], [second, first]]) {
        const { page } = own;
        await page.goto(route(url, own.base));
        const plan = page.getByRole('region', { name: 'Course study plan', exact: true });
        await plan.getByLabel('Lesson to schedule').selectOption(lesson);
        const selectedDate = plan.getByRole('region', { name: 'Selected saved study date' });
        await expect(selectedDate.locator('time')).toHaveAttribute('datetime', own.date);
        await expect(plan.locator('time[datetime="' + peer.date + '"]')).toHaveCount(0);
        await page.getByRole('region', { name: 'Saved practice' }).getByRole('link', { name: 'Open result' }).click();
        await expect(page).toHaveURL(route(url, own.path));
        await expect(page.getByRole('heading', { name: own.result.score + ' / 2', exact: true })).toBeVisible();
        const missed = page.getByRole('group', { name: own.miss.prompt, exact: true });
        await expect(missed.getByRole('radio', { name: own.selected, exact: true })).toBeChecked();
        const cedar = await openFreshIacEvidence(missed);
        await expect(cedar.getByRole('heading', { name: 'Read the commit' })).toBeVisible();

        const missingEnrollment = { code: 'enrollment_not_found', message: 'Course enrollment not found.' };
        const missingAttempt = { code: 'attempt_not_found', message: 'Practice attempt not found in this course.' };
        const mixed = formPath(own.base, peer.result);
        for (const [bookmark, error] of [[peer.base, missingEnrollment], [peer.path, missingEnrollment], [mixed, missingAttempt]] as const) {
          await page.goto(route(url, bookmark));
          await expect(page.getByRole('main').getByRole('alert').filter({ hasText: error.message })).toBeVisible();
          await expect(page.getByRole('group', { name: peer.miss.prompt, exact: true })).toHaveCount(0);
        }
        const target = url + '/api/v1';
        for (const [path, error] of [[peer.base + '/study-plan', missingEnrollment], [peer.path, missingEnrollment], [mixed, missingAttempt]] as const) {
          const denied = await page.request.get(target + path);
          expect(denied.status(), path).toBe(404);
          expect(await denied.json()).toEqual(error);
        }
        const { csrf_token } = await account(page, url).read('/auth/session');
        const edit = await page.request.put(target + peer.base + '/study-plan', {
          headers: { Origin: url, 'X-CSRF-Token': csrf_token },
          data: { lesson_id: lesson, revision: peer.plan.revision, scheduled_date: '2027-03-25' },
        });
        expect(edit.status()).toBe(404);
        expect(await edit.json()).toEqual(missingEnrollment);
      }
      for (const own of [first, second]) {
        const { read } = account(own.page, url);
        expect(await read(own.base + '/study-plan')).toEqual(own.plan);
        expect(frozen(await read(own.path))).toEqual(frozen(own.result));
      }
      expect(learnerDigest(databasePath)).toEqual(before);
    } finally {
      await context.close();
    }
  });
