import { execFileSync } from 'node:child_process';
import { devices, type Page } from '@playwright/test';
import type { CertificationCatalog } from '../../apps/web/lib/types';
import { enroll, issueInvitation, recordAttempt, redeemAndSignIn, type Attempt } from './beta-fixture';
import { expect, test } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';

function day(offset: number) {
  const today = new Date();
  today.setDate(today.getDate() + offset);
  return [today.getFullYear(), String(today.getMonth() + 1).padStart(2, '0'),
    String(today.getDate()).padStart(2, '0')].join('-');
}

async function checkForeign(page: Page, url: string, path: string, foreign: Attempt) {
  const first = foreign.questions[0];
  const session = await account(page, url).read('/auth/session');
  const read = await page.request.get(url + '/api/v1' + path);
  expect(read.status()).toBe(404);
  const save = await page.request.put(url + '/api/v1' + path + '/responses/' + first.id, {
    headers: { Origin: url, 'X-CSRF-Token': session.csrf_token },
    data: { option_id: first.options[0].id, revision: foreign.revision },
  });
  expect(save.status()).toBe(404);
}

function retained(attempt: Attempt) {
  return {
    id: attempt.id, score: attempt.score, status: attempt.status, revision: attempt.revision,
    deadline: attempt.deadline_at, answer: attempt.questions[0].selected_option_id,
  };
}

for (const mobile of [false, true]) {
  test.describe(mobile ? 'emulated Pixel 7 private beta' : 'desktop private beta', () => {
    const viewport = mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } };
    test.use(viewport);
    test('redeems an operator invitation and keeps all three course records private', { tag: '@beta-invites' },
      async ({ page: owner, browser, coachApp }) => {
        const { url, databasePath, packageRegistryPath } = coachApp;
        execFileSync('.venv/bin/python', ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
        execFileSync('.venv/bin/python', ['scripts/install-terraform-course.py', '--registry', packageRegistryPath, '--activate']);
        await setupOwner(owner, url);
        const ownerAccount = account(owner, url);
        const ownerSession = await ownerAccount.read('/auth/session');

        const token = issueInvitation(databasePath);

        const ownerCatalog: CertificationCatalog = await ownerAccount.read('/certifications');
        const ckaLesson = 'cka-service-selectors';
        const ownerDate = day(0);
        const betaDate = day(2);
        const ownerRecords = [{ base: '', ...(await recordAttempt(ownerAccount, '', ckaLesson, 0, true)) }];
        await ownerAccount.save('put', '/study-plan', { start_date: ownerDate, weekly_minutes: 120, revision: null });
        const portable = [
          { certification: 'ai-103', lesson: 'group-01', check: 'check-plan' },
          { certification: 'terraform-associate', lesson: 'iac-foundations', check: 'iac-foundations' },
        ];
        for (const course of portable) {
          const base = await enroll(ownerAccount, ownerCatalog.courses.find(c => c.certification_id === course.certification)!);
          await ownerAccount.save('put', base + '/study-plan', { lesson_id: course.lesson, scheduled_date: ownerDate, revision: 0 });
          ownerRecords.push({ base, ...(await recordAttempt(ownerAccount, base, course.check, 0, true)) });
        }

        const context = await browser.newContext(viewport);
        try {
          const learner = await context.newPage();
          const learnerAccount = await redeemAndSignIn(learner, url, token);
          const learnerSession = await learnerAccount.read('/auth/session');
          expect(learnerSession.user.id).not.toBe(ownerSession.user.id);
          expect(learnerSession.user.beta_learner).toBe(true);
          expect((await learnerAccount.read('/practice-history')).attempts).toEqual([]);
          expect((await learnerAccount.read('/study-plan')).plan).toBeNull();

          const learnerCatalog: CertificationCatalog = await learnerAccount.read('/certifications');
          expect(learnerCatalog.courses.filter(course => course.enrollment_id).map(course => course.certification_id)).toEqual(['cka']);
          const learnerRecords = [{ base: '', ...(await recordAttempt(learnerAccount, '', ckaLesson, 1, false)) }];
          await learnerAccount.save('put', '/study-plan', { start_date: betaDate, weekly_minutes: 120, revision: null });
          for (const course of portable) {
            const base = await enroll(learnerAccount, learnerCatalog.courses.find(c => c.certification_id === course.certification)!);
            expect((await learnerAccount.read(base + '/progress')).attempts).toEqual([]);
            await learnerAccount.save('put', base + '/study-plan', { lesson_id: course.lesson, scheduled_date: betaDate, revision: 0 });
            learnerRecords.push({ base, ...(await recordAttempt(learnerAccount, base, course.check, 1, false)) });
          }

          for (const [index, ownerRecord] of ownerRecords.entries()) {
            const learnerRecord = learnerRecords[index];
            expect(learnerRecord.attempt.id).not.toBe(ownerRecord.attempt.id);
            await checkForeign(learner, url, ownerRecord.path, ownerRecord.attempt);
            await checkForeign(owner, url, learnerRecord.path, learnerRecord.attempt);
            if (learnerRecord.base) {
              expect(learnerRecord.base).not.toBe(ownerRecord.base);
              await checkForeign(learner, url, learnerRecord.base + '/attempts/' + ownerRecord.attempt.id, ownerRecord.attempt);
              await checkForeign(owner, url, ownerRecord.base + '/attempts/' + learnerRecord.attempt.id, learnerRecord.attempt);
              expect((await learnerAccount.read(learnerRecord.base + '/study-plan')).entries[0].scheduled_date).toBe(betaDate);
              expect((await ownerAccount.read(ownerRecord.base + '/study-plan')).entries[0].scheduled_date).toBe(ownerDate);
            }
            expect(retained(await ownerAccount.read(ownerRecord.path))).toEqual(retained(ownerRecord.attempt));
            expect(retained(await learnerAccount.read(learnerRecord.path))).toEqual(retained(learnerRecord.attempt));
          }
          expect((await ownerAccount.read('/study-plan')).plan.start_date).toBe(ownerDate);
          expect((await learnerAccount.read('/study-plan')).plan.start_date).toBe(betaDate);
          expect((await learnerAccount.read('/practice-history')).attempts).toEqual([]);
          expect((await ownerAccount.read('/practice-history')).attempts.map((attempt: Attempt) => attempt.id))
            .toEqual([ownerRecords[0].attempt.id]);

          const ckaRecord = ownerRecords[0].attempt;
          const ownerBookmark = url + '/#history/' + ckaRecord.id + '/' + ckaRecord.lesson_id;
          await owner.goto(ownerBookmark);
          await expect(owner.getByTestId('archived-attempt-' + ckaRecord.id)).toBeVisible();
          await learner.goto(ownerBookmark);
          await expect(learner.getByRole('heading', { name: 'Saved result unavailable' })).toBeVisible();
          const learnerAi = learnerRecords[1];
          const learnerBookmark = url + '/#' + learnerAi.path.slice(1);
          await learner.goto(learnerBookmark);
          await expect(learner.getByRole('heading', { name: 'Knowledge practice' })).toBeVisible();
          await expect(learner.locator('time')).toHaveAttribute('datetime', learnerAi.attempt.deadline_at);
          await owner.goto(learnerBookmark);
          await expect(owner.getByRole('main').getByRole('alert')).toContainText('Course enrollment not found.');

          await learner.goto(url + '/#study-agenda');
          await expect(learner.getByRole('region', { name: 'Due today', exact: true })).toContainText('No saved activities due today.');
          await expect(learner.getByRole('region', { name: 'Upcoming', exact: true }).getByText('AI-103 · Lesson')).toBeVisible();
          await learner.goto(url + '/#cka-mock');
          await expect(learner.getByRole('heading', { name: 'Operator access required' })).toBeVisible();
          const foundry = url + '/api/v1' + learnerAi.base + '/foundry-lab/attempts';
          expect((await learner.request.get(foundry)).status()).toBe(403);
        } finally {
          await context.close();
        }
      });
  });
}

test('personal mode offers first-owner setup then ordinary sign-in', async ({ page, coachApp }) => {
  await page.goto(coachApp.url);
  await expect(page.getByRole('button', { name: 'Create account', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Use an invitation' })).toHaveCount(0);
  await setupOwner(page, coachApp.url);
  await page.getByRole('button', { name: 'Sign out', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Use an invitation' })).toHaveCount(0);
});
