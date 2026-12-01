import { execFileSync } from 'node:child_process';
import { devices, type Page } from '@playwright/test';
import type { CertificationCard, CertificationCatalog } from '../../apps/web/lib/types';
import { expect, test } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';

const email = 'beta-learner@cloudforge.test';
type Account = ReturnType<typeof account>;
type Attempt = {
  id: string; revision: number; server_now: string; deadline_at: string; score: number | null; total: number; status: string; lesson_id: string;
  questions: { id: string; prompt: string; options: { id: string; text: string }[]; selected_option_id: string | null }[];
};

async function redeemAndSignIn(learner: Page, url: string, token: string) {
  await learner.goto(url);
  await learner.getByRole('button', { name: 'Use an invitation' }).click();
  await expect(learner.getByRole('heading', { name: 'Redeem your invitation' })).toBeVisible();
  expect(await learner.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(learner.url()).toBe(url + '/');
  await learner.getByLabel('Display name').fill('Beta Learner');
  await learner.getByLabel('Email').fill(email);
  await learner.getByLabel('Invitation code').fill(token);
  const password = crypto.randomUUID();
  await learner.getByLabel('Password', { exact: true }).fill(password);
  await learner.getByRole('button', { name: 'Redeem invitation', exact: true }).click();
  await expect(learner.getByText('Your learner account is ready.', { exact: false })).toBeVisible();
  const learnerAccount = account(learner, url);
  expect((await learnerAccount.read('/auth/session')).user).toBeNull();
  await learner.getByLabel('Email').fill(email);
  await learner.getByLabel('Password', { exact: true }).fill(password);
  await learner.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(learner.getByTestId('dashboard-coach')).toBeEnabled();
  const learnerSession = await learnerAccount.read('/auth/session');
  expect(learnerSession.user.beta_learner).toBe(true);
  return { learnerAccount, learnerSession };
}

function day(offset: number) {
  const today = new Date();
  today.setDate(today.getDate() + offset);
  return [today.getFullYear(), String(today.getMonth() + 1).padStart(2, '0'),
    String(today.getDate()).padStart(2, '0')].join('-');
}

async function enroll({ save }: Account, card: CertificationCard) {
  const { vendor_id, certification_id, exam_version, package_revision, generation } = card;
  const result = await save('post', '/enrollments', { vendor_id, certification_id, exam_version, package_revision, generation });
  return '/enrollments/' + result.enrollment_id;
}

async function recordAttempt({ save }: Account, base: string, lesson_id: string, option: number, submit: boolean) {
  const attempts = base + '/attempts';
  const initial: Attempt = await save('post', attempts, { lesson_id }, { 'Idempotency-Key': crypto.randomUUID() });
  const path = attempts + '/' + initial.id;
  const first = initial.questions[0];
  const selected = first.options[option].id;
  const saved: Attempt = await save('put', path + '/responses/' + first.id, { option_id: selected, revision: initial.revision });
  expect(saved.questions[0].selected_option_id).toBe(selected);
  const attempt: Attempt = submit
    ? await save('post', path + '/submit', base ? { revision: saved.revision } : {})
    : saved;
  return { path, attempt, selected };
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
        const { url, packageRegistryPath } = coachApp;
        execFileSync('.venv/bin/python', ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
        execFileSync('.venv/bin/python', ['scripts/install-terraform-course.py', '--registry', packageRegistryPath, '--activate']);
        await setupOwner(owner, url);
        const ownerAccount = account(owner, url);
        const ownerSession = await ownerAccount.read('/auth/session');

        const token = coachApp.issueBetaInvite(email);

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
          const { learnerAccount, learnerSession } = await redeemAndSignIn(learner, url, token);
          expect(learnerSession.user.id).not.toBe(ownerSession.user.id);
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

async function captureBookmarks(page: Page, url: string, ckaLesson: string, aiCheck: string) {
  const signedIn = account(page, url);
  const catalog: CertificationCatalog = await signedIn.read('/certifications');
  const ai103 = catalog.courses.find(course => course.certification_id === 'ai-103')!;
  const base = await enroll(signedIn, ai103);
  const cka = await recordAttempt(signedIn, '', ckaLesson, 0, true);
  const ai = await recordAttempt(signedIn, base, aiCheck, 1, false);

  await page.goto(url + '/#history');
  await page.getByTestId('history-attempt-' + cka.attempt.id).getByRole('button', { name: 'Open result', exact: true }).click();
  await expect(page.getByTestId('archived-attempt-' + cka.attempt.id)).toBeVisible();
  const result = page.url();
  // The trailing lesson is the learner's navigation context. The result ID identifies the saved record.
  expect(new URL(result).hash.split('/').slice(0, 2)).toEqual(['#history', cka.attempt.id]);

  await page.goto(url + '/#' + base.slice(1));
  const resume = page.getByRole('region', { name: 'Saved practice' }).getByRole('link', { name: 'Resume practice', exact: true });
  await expect(resume).toHaveAttribute('href', '#' + ai.path.slice(1));
  await resume.click();
  await expect(page.getByRole('heading', { name: 'Knowledge practice', exact: true })).toBeVisible();
  const draft = page.url();
  await expect(page).toHaveURL(url + '/#' + ai.path.slice(1));
  return { cka: { ...cka, bookmark: result }, ai: { ...ai, bookmark: draft } };
}

type Bookmarks = Awaited<ReturnType<typeof captureBookmarks>>;

function savedAnswer(attempt: Attempt) {
  const question = attempt.questions[0];
  return question.options.find(option => option.id === question.selected_option_id)!.text;
}

function visibleScore(attempt: Attempt) {
  return `Score: ${attempt.score} out of ${attempt.total}`;
}

async function checkOwnBookmarks(page: Page, { cka, ai }: Bookmarks) {
  await page.goto(cka.bookmark);
  const result = page.getByTestId('archived-attempt-' + cka.attempt.id);
  for (const reload of [false, true]) {
    if (reload) await page.reload();
    await expect(page).toHaveURL(cka.bookmark);
    await expect(result.getByLabel(visibleScore(cka.attempt), { exact: true })).toBeVisible();
    const question = result.getByTestId('saved-question-' + cka.attempt.questions[0].id);
    await expect(question.getByRole('definition').first()).toHaveText(savedAnswer(cka.attempt));
  }

  await page.goto(ai.bookmark);
  const practice = page.getByRole('region', { name: 'Course practice', exact: true });
  for (const reload of [false, true]) {
    if (reload) await page.reload();
    await expect(page).toHaveURL(ai.bookmark);
    await expect(practice.getByRole('heading', { name: 'Knowledge practice', exact: true })).toBeVisible();
    const question = practice.getByRole('group', { name: ai.attempt.questions[0].prompt, exact: true });
    await expect(question.getByRole('radio', { name: savedAnswer(ai.attempt), exact: true })).toBeChecked();
    await expect(practice.locator('time')).toHaveAttribute('datetime', ai.attempt.deadline_at);
  }
}

async function checkForeignBookmarks(page: Page, { cka, ai }: Bookmarks) {
  for (const navigate of [() => page.goto(cka.bookmark), () => page.reload()]) {
    const read = page.waitForResponse(response => new URL(response.url()).pathname === '/api/v1' + cka.path);
    await navigate();
    expect((await read).status()).toBe(404);
    await expect(page.getByRole('heading', { name: 'Saved result unavailable', exact: true })).toBeVisible();
    await expect(page.getByRole('region', { name: 'Saved answer review' })).toHaveCount(0);
    await expect(page.getByLabel(visibleScore(cka.attempt), { exact: true })).toHaveCount(0);
    await expect(page.getByText(savedAnswer(cka.attempt), { exact: true })).toHaveCount(0);
  }

  const progressPath = '/api/v1' + ai.path.split('/attempts/')[0] + '/progress';
  for (const navigate of [() => page.goto(ai.bookmark), () => page.reload()]) {
    const read = page.waitForResponse(response => new URL(response.url()).pathname === progressPath);
    await navigate();
    expect((await read).status()).toBe(404);
    await expect(page.getByRole('main').getByRole('alert')).toContainText('Course enrollment not found.');
    await expect(page.getByRole('region', { name: 'Course practice', exact: true })).toHaveCount(0);
    await expect(page.getByText(ai.attempt.questions[0].prompt, { exact: true })).toHaveCount(0);
    await expect(page.getByRole('radio', { name: savedAnswer(ai.attempt), exact: true })).toHaveCount(0);
  }
}

test('reopens private CKA result and AI-103 draft bookmarks in both accounts',
  { tag: ['@beta-invites', '@beta-bookmarks'] }, async ({ page: owner, browser, coachApp, viewport }) => {
    const { url, packageRegistryPath } = coachApp;
    execFileSync('.venv/bin/python', ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
    await setupOwner(owner, url);
    const token = coachApp.issueBetaInvite(email);
    const context = await browser.newContext({ viewport });
    try {
      const beta = await context.newPage();
      const { learnerAccount, learnerSession } = await redeemAndSignIn(beta, url, token);
      const ownerAccount = account(owner, url);
      expect(learnerSession.user.id).not.toBe((await ownerAccount.read('/auth/session')).user.id);
      const ownerBookmarks = await captureBookmarks(owner, url, 'cka-service-selectors', 'check-plan');
      const betaBookmarks = await captureBookmarks(beta, url, 'cka-network-policy', 'check-vision');
      expect(ownerBookmarks.cka.bookmark).not.toBe(betaBookmarks.cka.bookmark);
      expect(ownerBookmarks.ai.bookmark).not.toBe(betaBookmarks.ai.bookmark);
      expect(savedAnswer(ownerBookmarks.cka.attempt)).not.toBe(savedAnswer(betaBookmarks.cka.attempt));
      expect(savedAnswer(ownerBookmarks.ai.attempt)).not.toBe(savedAnswer(betaBookmarks.ai.attempt));

      await checkOwnBookmarks(owner, ownerBookmarks);
      await checkOwnBookmarks(beta, betaBookmarks);
      await checkForeignBookmarks(owner, betaBookmarks);
      await checkForeignBookmarks(beta, ownerBookmarks);
      await checkOwnBookmarks(owner, ownerBookmarks);
      await checkOwnBookmarks(beta, betaBookmarks);

      for (const [signedIn, bookmarks] of [[ownerAccount, ownerBookmarks], [learnerAccount, betaBookmarks]] as const) {
        for (const { path, attempt } of [bookmarks.cka, bookmarks.ai]) {
          const { server_now: _previousClock, ...saved } = attempt;
          const { server_now: _currentClock, ...reopened } = await signedIn.read(path);
          expect(reopened).toEqual(saved);
        }
      }
    } finally {
      await context.close();
    }
  });
