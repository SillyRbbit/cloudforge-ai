import { execFileSync } from 'node:child_process';
import { devices, type Page } from '@playwright/test';
import type { CertificationCatalog } from '../../apps/web/lib/types';
import { expect, test } from './coach-fixture';
import { fixtureSql } from './learner-database';
import { account, setupOwner } from './learner-fixture';

const email = 'revoke-learner@cloudforge.test';
type Account = ReturnType<typeof account>;

async function signIn(page: Page, password: string) {
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
}

async function quiz({ save }: Account, base: string, lesson: string, submit: boolean) {
  const attempts = base + '/attempts';
  const initial = await save('post', attempts, { lesson_id: lesson }, { 'Idempotency-Key': crypto.randomUUID() });
  const path = attempts + '/' + initial.id;
  const question = initial.questions[0];
  const draft = await save('put', path + '/responses/' + question.id, {
    option_id: question.options[0].id, revision: initial.revision,
  });
  return submit ? save('post', path + '/submit', base ? { revision: draft.revision } : {}) : draft;
}

function learningSnapshot(database: string) {
  return fixtureSql(database, [
    'db.execute("PRAGMA query_only=ON")',
    'digest=hashlib.sha256()',
    'for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type=\'table\' ORDER BY name"):',
    '    if name in ("auth_sessions", "login_limits", "beta_invitation"): continue',
    '    rows = db.execute(\'SELECT * FROM "\' + name + \'" ORDER BY rowid\').fetchall()',
    '    digest.update(json.dumps([name, rows], default=str).encode())',
    'print(digest.hexdigest())',
  ].join('\n'));
}

for (const mobile of [false, true]) {
  test.describe(mobile ? 'emulated Pixel 7 beta revocation' : 'desktop beta revocation', () => {
    const viewport = mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } };
    test.use(viewport);

    test('closes two beta sessions across restart and preserves both accounts’ records',
      { tag: ['@beta-invites', '@restart-web'] }, async ({ page: owner, browser, coachApp }) => {
        const { url, databasePath, packageRegistryPath } = coachApp;
        execFileSync('.venv/bin/python', ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
        execFileSync('.venv/bin/python', ['scripts/install-terraform-course.py', '--registry', packageRegistryPath, '--activate']);
        await setupOwner(owner, url);
        const ownerAccount = account(owner, url);
        const ownerId = (await ownerAccount.read('/auth/session')).user.id;
        const ownerResult = await quiz(ownerAccount, '', 'cka-service-selectors', true);
        const ownerBookmark = url + '/#history/' + ownerResult.id + '/' + ownerResult.lesson_id;
        await owner.goto(ownerBookmark);
        await expect(owner.getByTestId('archived-attempt-' + ownerResult.id)).toBeVisible();

        function operate(command: 'issue-beta-invite' | 'revoke-beta-learner', enabled: boolean) {
          return execFileSync('.venv/bin/python', ['-m', 'cloudforge', command], {
            encoding: 'utf8', input: email + '\n', env: {
              ...process.env, PYTHONPATH: 'services/api', CLOUDFORGE_BETA_INVITES: String(enabled),
              CLOUDFORGE_DATABASE_URL: 'sqlite:///' + databasePath,
            },
          });
        }
        const invite = operate('issue-beta-invite', true).match(/Invitation code \(expires in 24 hours\): ([A-Za-z0-9_-]{43})/)?.[1];
        if (!invite) throw new Error('The terminal did not issue a disposable invitation.');
        const firstContext = await browser.newContext(viewport);
        const secondContext = await browser.newContext(viewport);
        try {
          const first = await firstContext.newPage();
          const second = await secondContext.newPage();
          await first.goto(url);
          await first.getByRole('button', { name: 'Use an invitation' }).click();
          await first.getByLabel('Display name').fill('Beta learner');
          await first.getByLabel('Email').fill(email);
          await first.getByLabel('Invitation code').fill(invite);
          const password = crypto.randomUUID();
          await first.getByLabel('Password', { exact: true }).fill(password);
          await first.getByRole('button', { name: 'Redeem invitation', exact: true }).click();
          await expect(first.getByText('Your learner account is ready.', { exact: false })).toBeVisible();
          await second.goto(url);
          for (const learner of [first, second]) {
            await signIn(learner, password);
            await expect(learner.getByTestId('dashboard-coach')).toBeEnabled();
          }
          const learnerAccount = account(first, url);
          const learnerId = (await learnerAccount.read('/auth/session')).user.id;
          expect((await account(second, url).read('/auth/session')).user.id).toBe(learnerId);
          const firstCookie = (await firstContext.cookies(url)).find(cookie => cookie.name === 'cf_session');
          const secondCookie = (await secondContext.cookies(url)).find(cookie => cookie.name === 'cf_session');
          expect(firstCookie?.value).toBeTruthy();
          expect(secondCookie?.value).toBeTruthy();
          expect(firstCookie!.value === secondCookie!.value).toBe(false);

          const date = '2026-12-01';
          await learnerAccount.save('put', '/study-plan', { start_date: date, weekly_minutes: 120, revision: null });
          const betaResult = await quiz(learnerAccount, '', 'cka-service-selectors', true);
          const resultPath = '/api/v1/attempts/' + betaResult.id;
          const resultBookmark = url + '/#history/' + betaResult.id + '/' + betaResult.lesson_id;
          const { courses }: CertificationCatalog = await learnerAccount.read('/certifications');
          const portable = [
            { certification: 'ai-103', lesson: 'group-01', check: 'check-plan', submit: false },
            { certification: 'terraform-associate', lesson: 'iac-foundations', check: 'iac-foundations', submit: true },
          ];
          const savedPaths = [];
          for (const course of portable) {
            const card = courses.find(c => c.certification_id === course.certification)!;
            const { vendor_id, certification_id, exam_version, package_revision, generation } = card;
            const created = await learnerAccount.save('post', '/enrollments',
              { vendor_id, certification_id, exam_version, package_revision, generation });
            const base = '/enrollments/' + created.enrollment_id;
            await learnerAccount.save('put', base + '/study-plan', { lesson_id: course.lesson, scheduled_date: date, revision: 0 });
            const attempt = await quiz(learnerAccount, base, course.check, course.submit);
            savedPaths.push({ path: base + '/attempts/' + attempt.id, deadline: attempt.deadline_at });
          }
          const draftBookmark = url + '/#' + savedPaths[0].path.slice(1);
          await first.goto(resultBookmark);
          await expect(first.getByTestId('archived-attempt-' + betaResult.id)).toBeVisible();
          await second.goto(draftBookmark);
          await expect(second.getByRole('heading', { name: 'Knowledge practice' })).toBeVisible();
          await expect(second.locator('time')).toHaveAttribute('datetime', savedPaths[0].deadline);
          const before = learningSnapshot(databasePath);

          expect(operate('revoke-beta-learner', false)).toContain('Beta access revoked.');
          for (const learner of [first, second]) {
            for (const path of ['/api/v1/dashboard/courses', resultPath, ...savedPaths.map(saved => '/api/v1' + saved.path)]) {
              expect((await learner.request.get(url + path)).status()).toBe(401);
            }
          }
          expect((await ownerAccount.read('/auth/session')).user.id).toBe(ownerId);
          expect(learningSnapshot(databasePath)).toBe(before);

          await coachApp.restartApp();
          for (const learner of [first, second]) {
            expect((await learner.request.get(url + resultPath)).status()).toBe(401);
            await learner.reload();
            await expect(learner.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
            await expect(learner.getByRole('heading', { name: 'Knowledge practice' })).toHaveCount(0);
          }
          await signIn(second, password);
          await expect(second.getByRole('main').getByRole('alert')).toHaveText('Email or password is incorrect.');
          await owner.reload();
          await expect(owner.getByTestId('archived-attempt-' + ownerResult.id)).toBeVisible();
          expect((await ownerAccount.read('/auth/session')).user.id).toBe(ownerId);
          expect(operate('revoke-beta-learner', true)).toContain('Beta access was already revoked.');
          expect(learningSnapshot(databasePath)).toBe(before);
        } finally {
          await Promise.all([firstContext.close(), secondContext.close()]);
        }
      });
  });
}
