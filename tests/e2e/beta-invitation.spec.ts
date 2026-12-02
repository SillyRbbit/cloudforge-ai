import { execFileSync } from 'node:child_process';
import { devices, type Page } from '@playwright/test';
import type { CertificationCard, CertificationCatalog, DashboardCourse } from '../../apps/web/lib/types';
import { expect, test } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';

const email = 'beta-learner@cloudforge.test';
type Account = ReturnType<typeof account>;
type Attempt = {
  id: string; revision: number; deadline_at: string; score: number | null; status: string; lesson_id: string;
  questions: { id: string; options: { id: string }[]; selected_option_id: string | null }[];
};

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
        const { url, databasePath, packageRegistryPath } = coachApp;
        execFileSync('.venv/bin/python', ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
        execFileSync('.venv/bin/python', ['scripts/install-terraform-course.py', '--registry', packageRegistryPath, '--activate']);
        await setupOwner(owner, url);
        const ownerAccount = account(owner, url);
        const ownerSession = await ownerAccount.read('/auth/session');

        const invitation = execFileSync('.venv/bin/python', ['-m', 'cloudforge', 'issue-beta-invite'], {
          encoding: 'utf8', input: email + '\n', env: {
            ...process.env, PYTHONPATH: 'services/api', CLOUDFORGE_BETA_INVITES: 'true',
            CLOUDFORGE_DATABASE_URL: 'sqlite:///' + databasePath,
          },
        });
        const token = invitation.match(/Invitation code \(expires in 24 hours\): ([A-Za-z0-9_-]{43})/)?.[1];
        if (!token) throw new Error('The terminal did not issue a disposable invitation.');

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
          expect(learnerSession.user.id).not.toBe(ownerSession.user.id);
          expect(learnerSession.user.beta_learner).toBe(true);
          expect((await learnerAccount.read('/practice-history')).attempts).toEqual([]);
          expect((await learnerAccount.read('/study-plan')).plan).toBeNull();

          const learnerCatalog: CertificationCatalog = await learnerAccount.read('/certifications');
          expect(learnerCatalog.courses.filter(course => course.enrollment_id).map(course => course.certification_id)).toEqual(['cka']);
          const learnerRecords = [{ base: '', ...(await recordAttempt(learnerAccount, '', ckaLesson, 1, false)) }];
          await learnerAccount.save('put', '/study-plan', { start_date: betaDate, weekly_minutes: 120, revision: null });
          for (const course of portable) {
            const card = learnerCatalog.courses.find(c => c.certification_id === course.certification)!;
            await learner.getByRole('navigation', { name: 'Main navigation' })
              .getByRole('link', { name: 'Certification catalog', exact: true }).click();
            await expect(learner.getByRole('heading', { name: 'CloudForge Certification Library' })).toBeVisible();
            await learner.getByRole('searchbox', { name: 'Search certifications' }).fill(card.certification_id === 'ai-103' ? 'AI-103' : 'Terraform');
            const courseCard = learner.getByRole('article', { name: card.title, exact: true });
            await expect(courseCard).toBeVisible();
            const enrolling = learner.waitForResponse(response =>
              new URL(response.url()).pathname === '/api/v1/enrollments' && response.request().method() === 'POST');
            await courseCard.getByRole('button', { name: 'Enroll', exact: true }).click();
            const enrolled = await enrolling;
            expect(enrolled.ok()).toBe(true);
            const base = '/enrollments/' + (await enrolled.json()).enrollment_id;
            await expect(learner.getByRole('heading', { name: card.title, level: 1, exact: true })).toBeVisible();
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
          for (const [signedInAccount, ownRecords] of [[ownerAccount, ownerRecords], [learnerAccount, learnerRecords]] as const) {
            const dashboard: DashboardCourse[] = await signedInAccount.read('/dashboard/courses');
            expect(dashboard.flatMap(course => course.attempts.map(attempt => attempt.id)).sort())
              .toEqual(ownRecords.map(record => record.attempt.id).sort());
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
          await learner.goto(url + '/#course');
          await expect(learner.getByRole('heading', { name: 'Course syllabus', exact: true })).toBeVisible();
          await expect(learner.getByRole('region', { name: '30-minute CKA mock', exact: true })).toHaveCount(0);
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
