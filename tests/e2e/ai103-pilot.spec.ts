import { devices, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import type { EnrollmentAttempt } from '../../apps/web/lib/types';
import { expect, test } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';

const title = 'Microsoft AI-103 · Grounded answers pilot';
const lessonId = 'evaluate-grounded-answers';
const nativeLesson = 'cka-service-selectors';
const bundle = resolve('packages/certifications/microsoft/ai-103/2026-04-16/r1');
type Option = { id: string; text: string };
type Activity = { kind: string; content_sha256: string; private_grading_sha256?: string };

function reviewedQuestions() {
  // Only the Playwright Node runner reads the server's reviewed answer material.
  const { manifest } = JSON.parse(readFileSync(join(bundle, 'descriptor.json'), 'utf8'));
  const readAsset = (digest: string) => JSON.parse(readFileSync(join(bundle, 'blobs', digest), 'utf8'));
  const bank = new Map<string, { correctText: string; explanation: string }>();
  for (const [id, activity] of Object.entries<Activity>(manifest.activities)) {
    if (activity.kind !== 'question') continue;
    const options: Option[] = readAsset(activity.content_sha256).options;
    const grading = readAsset(activity.private_grading_sha256!);
    bank.set(id, {
      correctText: options.find(choice => choice.id === grading.correct_option_id)!.text,
      explanation: grading.explanation,
    });
  }
  return bank;
}

function saved(page: Page, path: string, method: string) {
  return page.waitForResponse(response =>
    new URL(response.url()).pathname === '/api/v1' + path && response.request().method() === method
  ).then(async response => {
    expect(response.ok(), path).toBe(true);
    return response.json();
  });
}

for (const mobile of [false, true]) {
  test.describe(mobile ? 'emulated Pixel 7 AI-103 pilot' : 'desktop AI-103 pilot', () => {
    test.use(mobile
      ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('switches between the reviewed pilot and CKA and resumes both account records after restart',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
        const { url } = coachApp;
        const { read, save } = account(page, url);
        const button = (name: string) => page.getByRole('button', { name, exact: true });
        const link = (name: string) => page.getByRole('link', { name, exact: true });
        const card = (name: string) => page.getByRole('article', { name, exact: true });
        const resume = (course: string) => card(course).getByRole('link', { name: 'Resume course', exact: true }).click();

        await setupOwner(page, url);
        // Retain a result from before the pilot was available in this owner's catalog.
        const old = await save('post', '/attempts', { lesson_id: 'cka-contexts' }, { 'Idempotency-Key': 'old-cka' });
        const oldResult = await save('post', '/attempts/' + old.id + '/submit', {});
        await page.goto(url + '/?course=cka#lesson/' + nativeLesson);
        await expect(page.getByRole('heading', { name: 'Trace a Kubernetes Service to its Pods' })).toBeVisible();
        await button('Open practice').click();
        const creation = saved(page, '/attempts', 'POST');
        await button('Start practice').click();
        const native = await creation as EnrollmentAttempt;
        const first = native.questions[0];
        const nativePath = '/attempts/' + native.id;
        const nativeSave = saved(page, nativePath + '/responses/' + first.id, 'PUT');
        await page.getByRole('radio', { name: first.options[0].text, exact: true }).check();
        const nativeBefore = await nativeSave;

        execFileSync(resolve('.venv/bin/python'), [resolve('scripts/install-ai103-pilot.py'), '--registry', coachApp.packageRegistryPath],
          { env: { ...process.env, PYTHONPATH: resolve('services/api') } });
        await link('Certification catalog').click();
        await expect(card(title)).toContainText(/1 lessons?/);
        await expect(card(title)).toContainText('4 questions');
        const enrollment = saved(page, '/enrollments', 'POST');
        await card(title).getByRole('button', { name: 'Enroll' }).click();
        const root = '/enrollments/' + (await enrollment).enrollment_id;
        await button('Open lesson').click();
        await expect(page).toHaveURL(location => location.origin === url && location.hash === '#' + root.slice(1) + '/lessons/' + lessonId);
        await expect(page.getByRole('heading', { name: 'Evaluate a grounded answer', exact: true })).toBeVisible();
        await expect(page.getByRole('heading', { name: 'Worked example', exact: true })).toBeVisible();
        const reading = await read(root + '/lessons/' + lessonId);
        await expect(page.getByRole('article')).toContainText(reading.worked_example);
        await button('Mark as studied').click();
        await expect(button('Mark as unread')).toBeVisible();
        const start = saved(page, root + '/attempts', 'POST');
        await button('Start practice').click();
        const pilot = await start as EnrollmentAttempt;
        const pilotPath = root + '/attempts/' + pilot.id;
        const expected = reviewedQuestions();
        expect(pilot).toMatchObject({ status: 'in_progress', total: 4, review: null, score: null, pack_revision: 1 });
        expect([...pilot.questions.map(item => item.item_id)].sort()).toEqual([...expected.keys()].sort());
        const publicMaterial = JSON.stringify([pilot, reading, await read(root + '/progress')]);
        expect(publicMaterial).not.toMatch(/"correct_option_id"|"explanation"|"private_grading_sha256"/);
        for (const entry of expected.values()) {
          expect(publicMaterial).not.toContain(entry.explanation);
          await expect(page.getByText(entry.explanation, { exact: true })).toHaveCount(0);
        }

        const chosen = pilot.questions.map((item, index) => {
          const correct = expected.get(item.item_id!)!.correctText;
          // Exercise both successful and missed findings in the original four-question check.
          return index === 3 ? item.options.find(option => option.text !== correct)!.text : correct;
        });
        const radio = (i: number) => page.getByRole('group', { name: pilot.questions[i].prompt, exact: true })
          .getByRole('radio', { name: chosen[i], exact: true });
        await radio(0).check();
        await link('Switch course').click();
        await button('Save and switch').click();
        await expect(page).toHaveURL(url + '/#certifications');
        const pilotBefore = await read(pilotPath);
        expect(pilotBefore.questions[0].selected_option_id).toBeTruthy();
        expect((await read(root + '/progress')).lessons_completed).toBe(1);

        await resume('Certified Kubernetes Administrator');
        const nativeURL = url + '/?course=cka#practice/' + nativeLesson + '/' + native.id;
        await expect(page).toHaveURL(nativeURL);
        await button('Go to question 1, answered').click();
        await expect(page.getByRole('radio', { name: first.options[0].text, exact: true })).toBeChecked();

        await coachApp.restartApp();
        await page.goto(url + '/#certifications');
        await resume(title);
        await expect(page).toHaveURL(location => location.origin === url && location.hash === '#' + pilotPath.slice(1));
        await expect(radio(0)).toBeChecked();
        expect(await read(pilotPath)).toMatchObject({ id: pilot.id, revision: pilotBefore.revision,
          questions: pilotBefore.questions, deadline_at: pilot.deadline_at, status: 'in_progress' });
        for (let i = 1; i < chosen.length; i++) await radio(i).check();
        const submit = saved(page, pilotPath + '/submit', 'POST');
        await button('Submit practice').click();
        const grade = await submit as EnrollmentAttempt;
        expect(grade).toMatchObject({ id: pilot.id, score: 3, total: 4, status: 'submitted' });
        await expect(page.getByRole('heading', { name: '3 / 4', exact: true })).toBeVisible();
        for (const item of pilot.questions) {
          await expect(page.getByRole('group', { name: item.prompt, exact: true })).toContainText(expected.get(item.item_id!)!.explanation);
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

        await coachApp.restartApp();
        await page.reload();
        await expect(page.getByRole('heading', { name: '3 / 4', exact: true })).toBeVisible();
        await link('Switch course').click();
        await resume('Certified Kubernetes Administrator');
        await expect(page).toHaveURL(nativeURL);
        expect(await read(nativePath)).toMatchObject({ id: native.id, questions: nativeBefore.questions,
          revision: nativeBefore.revision, deadline_at: native.deadline_at, status: 'in_progress' });
        await button('Go to question 1, answered').click();
        await expect(page.getByRole('radio', { name: first.options[0].text, exact: true })).toBeChecked();
        await page.goto(url + '/#history/' + old.id + '/' + old.lesson_id);
        await expect(page.getByTestId('archived-attempt-' + old.id)).toContainText(old.questions[0].prompt);
        expect((await read('/attempts/' + old.id)).review).toEqual(oldResult.review);
        await link('Certification catalog').click();
        await resume(title);
        await expect(page).toHaveURL(location => location.origin === url && location.hash === '#' + pilotPath.slice(1));
        await expect(page.getByRole('heading', { name: '3 / 4', exact: true })).toBeVisible();
        expect((await read(pilotPath)).review).toEqual(grade.review);
      });
  });
}
