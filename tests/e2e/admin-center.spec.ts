import { writeFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { test, expect } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';
import { fixtureSql, learnerState } from './learner-database';
import { syntheticDoctorReport } from './doctor-report-fixture';

for (const width of [320, 375, 768, 1440]) {
  test.describe('Admin Center at ' + width + 'px', () => {
    test.use({ viewport: { width, height: 900 } });
    test('checks access, releases and diagnostics without changing learner state',
      { tag: ['@beta-invites', '@restart-web'] }, async ({ page, browser, coachApp }) => {
        test.skip(!process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR, 'Uses an isolated production frontend for server-side session checks.');
        const { url, databasePath, packageRegistryPath } = coachApp;
        await page.goto(url + '/admin');
        await expect(page).toHaveURL(url + '/');
        await expect(page.getByRole('heading', { name: 'Admin Center' })).toHaveCount(0);
        expect((await page.request.get(url + '/api/v1/admin/overview')).status()).toBe(401);

        await setupOwner(page, url);
        await account(page, url).save('post', '/attempts', { lesson_id: 'cka-service-selectors' }, { 'Idempotency-Key': crypto.randomUUID() });
        await account(page, url).save('post', '/live-lab/runs', { lab_type: 'practical' });
        const before = learnerState(databasePath);
        const entry = page.getByRole('link', { name: 'Admin Center' });
        await expect(entry).toBeInViewport({ ratio: 1 });
        await entry.focus();
        const [document] = await Promise.all([
          page.waitForResponse(response => response.url() === url + '/admin' && response.request().isNavigationRequest()),
          page.keyboard.press('Enter'),
        ]);
        await expect(page).toHaveURL(url + '/admin');
        expect(document.headers()['cache-control']).toContain('no-store');
        await expect(page.getByText('No invitation issued')).toBeVisible();
        await expect(page.getByText('No access or release issues found.')).toBeVisible();
        await expect(page.getByText('Available for enrollment', { exact: true })).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        if (width === 768) {
          const ownerEmailLines = await page.getByText('coach@cloudforge.test').evaluate(owner => {
            const email = owner.lastChild!;
            const range = owner.ownerDocument.createRange();
            range.selectNodeContents(email);
            return range.getClientRects().length;
          });
          expect(ownerEmailLines).toBe(1);
        }
        const history = page.locator('summary').filter({ hasText: 'Release history (3)' });
        const inactive = page.getByText('Inactive release', { exact: true });
        await expect(inactive.first()).toBeHidden();
        await history.focus();
        await page.keyboard.press('Enter');
        await expect(inactive).toHaveCount(3);
        await expect(inactive.last()).toBeVisible();
        await page.keyboard.press('Space');
        await expect(inactive.first()).toBeHidden();
        const doctor = page.getByRole('button', { name: 'Review a local doctor report' });
        await doctor.focus();
        await page.keyboard.press('Enter');
        const report = syntheticDoctorReport();
        await page.getByLabel('Doctor JSON file').setInputFiles({ name: 'observations.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(report)) });
        await expect(page.locator('time[datetime]').filter({ hasText: /2026-01-15/ })).toBeVisible();
        await page.reload();
        expect(learnerState(databasePath)).toBe(before);

        const email = 'invited@cloudforge.test';
        const invitation = execFileSync('.venv/bin/python', ['-m', 'cloudforge', 'issue-beta-invite'], {
          input: email + '\n', encoding: 'utf8', env: { ...process.env, PYTHONPATH: 'services/api',
            CLOUDFORGE_BETA_INVITES: 'true', CLOUDFORGE_DATABASE_URL: 'sqlite:///' + databasePath },
        });
        const code = invitation.match(/Invitation code \(expires in 24 hours\): ([A-Za-z0-9_-]{43})/)?.[1];
        expect(code).toBeTruthy();
        // Move only the disposable invitation clock to exercise the attention threshold.
        fixtureSql(databasePath, "db.execute(\"UPDATE beta_invitation SET expires_at = strftime('%s','now') + 1800\"); db.commit()");
        await page.reload();
        await expect(page.getByText('Invitation expires within one hour', { exact: false })).toBeVisible();
        const context = await browser.newContext();
        try {
          const beta = await context.newPage();
          const learner = account(beta, url);
          const password = crypto.randomUUID();
          const session = await learner.read('/auth/session');
          const redeemed = await beta.request.post(url + '/api/v1/auth/beta-invitations/redeem', {
            headers: { Origin: url, 'X-CSRF-Token': session.csrf_token }, data: { email, display_name: 'Beta', password, code },
          });
          expect(redeemed.status()).toBe(204);
          await learner.save('post', '/auth/login', { email, password });
          await beta.goto(url);
          await expect(beta.getByTestId('dashboard-coach')).toBeEnabled();
          await expect(beta.getByRole('link', { name: 'Admin Center' })).toHaveCount(0);
          const denied = await beta.goto(url + '/admin');
          expect(denied?.status()).toBe(404);
          expect(await denied!.text()).not.toContain('coach@cloudforge.test');
          expect((await beta.request.get(url + '/api/v1/admin/overview')).status()).toBe(403);
        } finally { await context.close(); }

        writeFileSync(packageRegistryPath, 'synthetic unreadable registry');
        await page.reload();
        await expect(page.getByText('Registry unavailable. Enrollment availability is unknown.')).toBeVisible();
        await expect(page.getByText('Active · ' + email)).toBeVisible();
        await expect(page.getByText('No access or release issues found.')).toHaveCount(0);
      });
  });
}
