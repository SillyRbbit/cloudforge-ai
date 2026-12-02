import { execFileSync } from 'node:child_process';
import { devices, type Page } from '@playwright/test';
import { test, expect } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';

const email = 'recover-beta@cloudforge.test';

function operatorCode(databasePath: string, command: 'issue-beta-invite' | 'issue-beta-recovery') {
  const output = execFileSync('.venv/bin/python', ['-m', 'cloudforge', command], {
    encoding: 'utf8', input: email + '\n',
    env: { ...process.env, PYTHONPATH: 'services/api', CLOUDFORGE_BETA_INVITES: 'true',
      CLOUDFORGE_DATABASE_URL: 'sqlite:///' + databasePath },
  });
  const code = output.match(/code \(expires in (?:24 hours|30 minutes)\): ([A-Za-z0-9_-]{43})/)?.[1];
  if (!code) throw new Error('Expected a disposable operator code.');
  return code;
}

async function signIn(page: Page, password: string) {
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByTestId('dashboard-coach')).toBeEnabled();
}

for (const mobile of [false, true]) {
  test.describe(mobile ? 'mobile beta recovery' : 'desktop beta recovery', () => {
    const viewport = mobile
      ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } };
    test.use(viewport);
    test('uses a terminal code to regain the same saved attempt', { tag: '@beta-invites' },
      async ({ page: recoveryPage, browser, coachApp }) => {
        const { url, databasePath } = coachApp;
        const owner = await browser.newContext();
        const existing = await browser.newContext(viewport);
        const oldPassword = crypto.randomUUID();
        const newPassword = crypto.randomUUID();
        try {
          await setupOwner(await owner.newPage(), url);
          const learner = await existing.newPage();
          await learner.goto(url);
          await learner.getByRole('button', { name: 'Use an invitation' }).click();
          await learner.getByLabel('Display name').fill('Recovery fixture');
          await learner.getByLabel('Email').fill(email);
          await learner.getByLabel('Invitation code').fill(operatorCode(databasePath, 'issue-beta-invite'));
          await learner.getByLabel('Password', { exact: true }).fill(oldPassword);
          await learner.getByRole('button', { name: 'Redeem invitation', exact: true }).click();
          await expect(learner.getByText('Your learner account is ready.', { exact: false })).toBeVisible();
          await signIn(learner, oldPassword);

          const { read, save } = account(learner, url);
          const learnerId = (await read('/auth/session')).user.id;
          const attempt = await save('post', '/attempts', {}, { 'Idempotency-Key': crypto.randomUUID() });
          const path = '/attempts/' + attempt.id;
          const first = attempt.questions[0];
          const selected = first.options[0].id;
          const saved = await save('put', path + '/responses/' + first.id,
            { option_id: selected, revision: attempt.revision });

          const code = operatorCode(databasePath, 'issue-beta-recovery');
          await recoveryPage.goto(url);
          await recoveryPage.getByRole('button', { name: 'Use a recovery code' }).click();
          await expect(recoveryPage.getByRole('heading', { name: 'Reset your beta password' })).toBeVisible();
          expect(await recoveryPage.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
          await recoveryPage.getByLabel('Email').fill(email);
          await recoveryPage.getByLabel('Recovery code').fill('invalid fixture code');
          await recoveryPage.getByLabel('New password').fill(newPassword);
          const submit = recoveryPage.getByRole('button', { name: 'Reset password', exact: true });
          await submit.click();
          await expect(recoveryPage.getByText('This recovery code could not be used.', { exact: false })).toBeVisible();
          await recoveryPage.getByLabel('Recovery code').fill(code);
          await submit.click();
          await expect(recoveryPage.getByText('Your password was reset.', { exact: false })).toBeVisible();
          await expect(recoveryPage.getByLabel('Password', { exact: true })).toHaveValue('');
          expect((await learner.request.get(url + '/api/v1' + path)).status()).toBe(401);

          await signIn(recoveryPage, newPassword);
          const recovered = account(recoveryPage, url);
          expect((await recovered.read('/auth/session')).user.id).toBe(learnerId);
          const resumed = await recovered.read(path);
          expect(resumed).toMatchObject({ id: attempt.id, revision: saved.revision, deadline_at: saved.deadline_at });
          expect(resumed.questions[0].selected_option_id).toBe(selected);
        } finally {
          await existing.close();
          await owner.close();
        }
      });
  });
}
