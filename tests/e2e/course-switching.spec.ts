import { devices, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { delimiter, resolve } from 'node:path';
import { test, expect } from './coach-fixture';
import { account, setupOwner, validPolicy } from './learner-fixture';

function seedCatalog(registryPath: string) {
  execFileSync(resolve('.venv/bin/python'), [resolve('tests/e2e/course-packages.py'), registryPath], {
    env: { ...process.env, PYTHONPATH: ['services/api', 'services/api/tests'].map(p => resolve(p)).join(delimiter) },
  });
}

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const link = (page: Page, name: string) => page.getByRole('link', { name, exact: true });
const card = (page: Page, name: string) => page.getByRole('article', { name, exact: true });
const catalogHeading = (page: Page) => page.getByRole('heading', { name: 'CloudForge Certification Library', exact: true });

function mutation(page: Page, path: string, method: string) {
  return page.waitForResponse(response =>
    new URL(response.url()).pathname === '/api/v1' + path && response.request().method() === method
  ).then(async response => {
    expect(response.ok(), await response.text()).toBe(true);
    return response.json();
  });
}

async function enrollAndStart(page: Page, title: string) {
  const enrollment = mutation(page, '/enrollments', 'POST');
  await card(page, title + ' practice').getByRole('button', { name: 'Enroll', exact: true }).click();
  const { enrollment_id: id } = await enrollment;
  const root = '/enrollments/' + id;
  const plan = page.getByRole('region', { name: 'Course study plan' });
  const date = new Date();
  date.setUTCDate(date.getUTCDate() + (title === 'North' ? 2 : 5));
  const scheduledDate = date.toISOString().slice(0, 10);
  await plan.getByLabel('Lesson to schedule').selectOption('intro');
  await plan.getByLabel('Study date', { exact: true }).fill(scheduledDate);
  const stored = mutation(page, root + '/study-plan', 'PUT');
  await plan.getByRole('button', { name: 'Save study date' }).click();
  const savedPlan = await stored;
  expect(savedPlan.entries).toEqual([expect.objectContaining({ lesson_id: 'intro', scheduled_date: scheduledDate })]);
  if (title === 'North') {
    const position = mutation(page, root + '/position', 'PUT');
    await plan.getByRole('link', { name: 'North reading', exact: true }).click();
    expect(await position).toEqual({ lesson_id: 'intro' });
    const progress = await page.request.get(new URL('/api/v1' + root + '/progress', page.url()).href);
    expect(progress.ok()).toBe(true);
    expect((await progress.json()).resume).toEqual({ kind: 'lesson', target_id: 'intro', lesson_id: 'intro' });
  } else {
    await button(page, 'Open lesson').click();
  }
  await expect(page).toHaveURL(new RegExp('#' + root.slice(1) + '/lessons/intro$'));
  await expect(page.getByRole('heading', { name: title + ' reading', exact: true })).toBeVisible();
  if (title === 'North') await button(page, 'Mark as studied').click();
  const creation = mutation(page, root + '/attempts', 'POST');
  await button(page, 'Start practice').click();
  const attempt = await creation;
  expect(attempt.status).toBe('in_progress');
  expect(JSON.stringify(attempt)).not.toMatch(/correct_option_id|private_grading_sha256|The (North|South) example printed/);
  const bookmark = '#' + root.slice(1) + '/attempts/' + attempt.id;
  await expect(page).toHaveURL(new RegExp(bookmark + '$'));
  await expect(page.getByText('Which value was printed for ' + title + '?', { exact: true })).toBeVisible();
  return { root, id, attempt, bookmark, savedPlan, endpoint: root + '/attempts/' + attempt.id };
}

async function resume(page: Page, url: string, course: string, hash: string) {
  await page.goto(url + '/#certifications');
  await card(page, course + ' practice').getByRole('link', { name: 'Resume course', exact: true }).click();
  await expect(page).toHaveURL(url + '/' + hash);
}

for (const device of ['desktop', 'emulated Pixel 7'] as const) {
  test.describe(device + ' certification workspaces', () => {
    test.use(device === 'desktop' ? { viewport: { width: 1440, height: 900 } }
      : { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent });

    test('two tabs save and resume their own course; CKA lesson and result bookmarks survive restart',
      { tag: '@restart-web' }, async ({ page, context, coachApp }) => {
        test.setTimeout(100_000);
        const url = coachApp.url;
        seedCatalog(coachApp.packageRegistryPath);
        await setupOwner(page, url);
        const { read, save } = account(page, url);
        const ckaLesson = 'cka-service-selectors';
        const legacy = await save('post', '/attempts', { lesson_id: ckaLesson }, { 'Idempotency-Key': 'before-switch' });
        const grade = await save('post', '/attempts/' + legacy.id + '/submit', {});
        const oldResult = url + '/#history/' + grade.id + '/' + ckaLesson;
        const oldLesson = url + '/#lesson/' + ckaLesson;

        await link(page, 'Certification catalog').click();
        await expect(catalogHeading(page)).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
        const north = await enrollAndStart(page, 'North');
        const same = await save('post', '/enrollments', {
          vendor_id: 'training', certification_id: 'north', exam_version: '2026.1', package_revision: 1, generation: 1,
        });
        expect(same.enrollment_id).toBe(north.id);

        const northAnswer = page.getByRole('radio', { name: '4', exact: true });
        await northAnswer.check();
        await link(page, 'Switch course').click();
        const decision = page.getByRole('dialog', { name: 'Save before switching courses?' });
        await expect(decision).toBeVisible();
        await decision.getByRole('button', { name: 'Stay here', exact: true }).click();
        await expect(northAnswer).toBeChecked();
        await expect(page).toHaveURL(url + '/' + north.bookmark);

        const second = await context.newPage();
        await second.goto(url + '/#certifications');
        const south = await enrollAndStart(second, 'South');
        expect(south.id).not.toBe(north.id);
        expect(south.attempt.id).not.toBe(north.attempt.id);
        const southAnswer = second.getByRole('radio', { name: '2', exact: true });
        await southAnswer.check();
        await link(second, 'Switch course').click();
        await button(second, 'Save and switch').click();
        await expect(catalogHeading(second)).toBeVisible();

        // Tab A is still editing North even though the same account just switched in tab B.
        await button(page, 'Save answers').click();
        const submitted = mutation(page, north.endpoint + '/submit', 'POST');
        await button(page, 'Submit practice').click();
        const northResult = await submitted;
        expect(northResult).toMatchObject({ id: north.attempt.id, score: 1, total: 1, status: 'submitted' });
        await expect(page.getByRole('group', { name: 'Which value was printed for North?' })).toContainText('The North example printed 4.');

        const before = await read(south.endpoint);
        expect(before).toMatchObject({ id: south.attempt.id, status: 'in_progress', score: null, deadline_at: south.attempt.deadline_at });
        expect(before.questions[0].selected_option_id).toBe(before.questions[0].options.find((o: { text: string }) => o.text === '2').id);
        for (const [course, completed] of [[north, 1], [south, 0]] as const) {
          const progress = await read(course.root + '/progress');
          expect(progress.lessons_completed).toBe(completed);
          expect(progress.attempts.map((row: { id: string }) => row.id)).toEqual([course.attempt.id]);
          expect(progress.resume).toMatchObject({ target_id: course.attempt.id, lesson_id: 'intro' });
        }
        expect((await page.request.get(url + '/api/v1' + south.root + '/attempts/' + north.attempt.id)).status()).toBe(404);

        await coachApp.restartApp();
        await resume(page, url, 'North', north.bookmark);
        await expect(page.getByRole('group', { name: 'Which value was printed for North?' })).toContainText('The North example printed 4.');
        await resume(second, url, 'South', south.bookmark);
        await expect(southAnswer).toBeChecked();
        const reopened = await read(south.endpoint);
        expect(reopened.questions).toEqual(before.questions);
        expect(reopened.revision).toBe(before.revision);
        expect(reopened.deadline_at).toBe(before.deadline_at);
        expect(reopened.status).toBe('in_progress');
        for (const course of [north, south]) {
          expect(await read(course.root + '/study-plan')).toEqual(course.savedPlan);
        }
        for (const tab of [page, second]) {
          expect(await tab.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
        }

        await second.goto(oldLesson);
        await expect(second.getByRole('heading', { name: 'Trace a Kubernetes Service to its Pods', exact: true })).toBeVisible();
        await second.goto(oldResult);
        const bookmarked = second.getByTestId('archived-attempt-' + grade.id);
        await expect(bookmarked.getByLabel('Score: 0 out of 5', { exact: true })).toBeVisible();
        await expect(bookmarked).toContainText(grade.questions[0].prompt);
        const verified = await read('/attempts/' + grade.id);
        expect(verified.review).toEqual(grade.review);
        expect(verified.deadline_at).toEqual(grade.deadline_at);
        await second.close();
      });

    test('switching away from an edited CKA manifest preserves the draft and exact active CKA attempt',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
        const { url } = coachApp;
        await setupOwner(page, url);
        const { read, save } = account(page, url);
        const lesson = 'cka-service-selectors';
        const quiz = await save('post', '/attempts', { lesson_id: lesson }, { 'Idempotency-Key': 'native-cka' });
        const first = quiz.questions[0];
        const active = await save('put', '/attempts/' + quiz.id + '/responses/' + first.id, {
          option_id: first.options[0].id, revision: quiz.revision,
        });
        const session = await read('/auth/session');
        const position = await page.request.put(url + '/api/v1/course/resume', {
          headers: { Origin: url, 'X-CSRF-Token': session.csrf_token }, data: { kind: 'practice', lesson_id: lesson },
        });
        expect(position.status()).toBe(204);
        const exercise = '/exercises/cka-network-policy-ingress';
        const bookmark = url + '/#exercise/cka-network-policy-ingress';
        await page.goto(bookmark);
        const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
        const draft = validPolicy + '# Retain this unsubmitted native draft.\n';
        await editor.fill(draft);
        await link(page, 'Certification catalog').click();
        const guard = page.getByRole('dialog', { name: 'Save before switching courses?' });
        await expect(guard).toBeVisible();
        await guard.getByRole('button', { name: 'Stay here' }).click();
        await expect(editor).toHaveValue(draft);
        expect((await read(exercise)).draft).toBeNull();
        await link(page, 'Certification catalog').click();
        await guard.getByRole('button', { name: 'Save and switch' }).click();
        await expect(catalogHeading(page)).toBeVisible();
        expect((await read(exercise)).draft.manifest).toBe(draft);
        const catalog = await read('/certifications');
        const cka = catalog.courses.find((entry: { is_cka: boolean }) => entry.is_cka);
        await coachApp.restartApp();
        await page.reload();
        await card(page, cka.title).getByRole('link', { name: 'Resume course', exact: true }).click();
        await expect(button(page, 'Go to question 1, answered')).toBeVisible();
        await button(page, 'Go to question 1, answered').click();
        await expect(page.getByRole('radio', { name: first.options[0].text, exact: true })).toBeChecked();
        const reopened = await read('/attempts/' + quiz.id);
        expect(reopened.questions).toEqual(active.questions);
        expect(reopened.deadline_at).toBe(quiz.deadline_at);
        await page.goto(bookmark);
        await expect(editor).toHaveValue(draft);
        expect((await read(exercise)).results).toEqual([]);
      });
  });
}
