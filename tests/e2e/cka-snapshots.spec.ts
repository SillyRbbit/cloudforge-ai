import { devices } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFileSync, readdirSync } from 'node:fs';
import { test, expect } from './coach-fixture';
import { setupOwner, account } from './learner-fixture';
import { learnerState } from './learner-database';

// Headed browser profiles use the same OS clipboard for the copy-and-read check.
test.describe.configure({ mode: 'default' });

const labs = [
  ['third-replica', 'troubleshooting-02', 'cka-component-triage'],
  ['pod-startup', 'cluster-07', 'cka-extension-interfaces'],
  ['nodeport-local', 'networking-03', 'cka-service-selectors'],
  ['volume-reclaim', 'storage-02', 'cka-storage'],
  ['node-heartbeats', 'troubleshooting-01', 'cka-node-triage'],
  ['cpu-samples', 'troubleshooting-03', 'cka-resource-metrics'],
] as const;

for (const mobile of [false, true]) {
  test.describe(mobile ? 'emulated Pixel 7 snapshot entries' : 'desktop snapshot entries', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });
    test('twelve read-only entry points launch their documented cases', async ({ page, context, coachApp }) => {
      const { url, databasePath } = coachApp;
      const walkthrough = url + '/api/v1/cka/snapshots/';
      expect((await page.request.get(walkthrough + 'third-replica/walkthrough')).status()).toBe(401);
      await setupOwner(page, url);
      await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: url });
      expect((await page.request.get(walkthrough + 'unknown/walkthrough')).status()).toBe(404);

      const { save } = account(page, url);
      const startQuiz = (lesson_id: string) => save('post', '/attempts', { lesson_id }, { 'Idempotency-Key': crypto.randomUUID() });
      const quiz = await startQuiz('cka-network-policy');
      await save('post', '/attempts/' + quiz.id + '/submit', {});
      const date = new Date().toISOString().slice(0, 10);
      const { plan } = await save('put', '/study-plan', { weekly_minutes: 120, start_date: date, revision: null });
      await save('post', '/study-plan/reviews', { attempt_id: quiz.id, scheduled_date: date, revision: plan.revision });
      await startQuiz('cka-extension-interfaces');
      await save('post', '/coach/start', { scope: 'workloads-02' });
      const saved = learnerState(databasePath);

      for (const [slug, objective, lesson] of labs) {
        const dir = 'labs/cka-local/' + slug;
        const readme = readFileSync(dir + '/README.md', 'utf8');
        const title = readme.split('\n')[0].slice(2);
        const end = slug === 'volume-reclaim' ? 'Case review'
          : slug === 'node-heartbeats' ? 'Fixture review and verification' : 'Fixture review';
        const [instructions, review] = readme.split('\n## Walkthrough\n')[1].split('\n## ' + end + '\n');
        expect(review).toBeTruthy();
        const guide = instructions.trim();
        const cases = readdirSync(dir + '/fixtures').filter(name => name.endsWith('-v1.json'));
        const ticket = JSON.parse(readFileSync(dir + '/fixtures/a-v1.json', 'utf8')).ticket;
        for (const surface of ['lesson', 'objective'] as const) {
          const origin = surface === 'lesson' ? '/?course=cka#lesson/' + lesson : '/#objectives';
          await page.goto(url + origin);
          const source = surface === 'lesson' ? page.getByRole('article') : page.getByTestId('objective-' + objective);
          const entry = source.getByRole('button', { name: 'Practice this CKA objective · ' + title });
          await expect(entry).toHaveCount(1);
          if (slug === 'volume-reclaim') {
            await expect(page.getByRole('button', { name: 'Practice this CKA objective · ' + title })).toHaveCount(1);
            const storage = surface === 'lesson' ? source : page.getByTestId('objective-storage-03');
            await expect(storage.getByRole('button', { name: 'Open live storage lab' })).toBeVisible();
          }
          await entry.click();
          const dialog = page.getByRole('dialog', { name: title });
          await expect(dialog).toBeVisible();
          await expect(dialog).toContainText(ticket);
          await expect(dialog).toContainText('snapshot exercise · ' + cases.length + ' cases');
          await expect(dialog).toContainText('On your Mac, open Terminal in the CloudForge AI repository root');
          expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
          await dialog.getByRole('button', { name: 'Copy command' }).click();
          await expect(dialog.getByRole('status')).toHaveText('Command copied.');
          const copied = await page.evaluate(() => navigator.clipboard.readText());
          expect(copied).toBe('python3 ' + dir + '/exercise.py');
          expect(guide).toContain(copied);
          const [python, script] = copied.split(' ');
          const firstPacket = slug === 'volume-reclaim' ? '1' : 'a';
          const transcript = execFileSync(python, [script], { encoding: 'utf8', input: firstPacket + '\nq\n', timeout: 5000 });
          expect(transcript).toContain(ticket);
          expect(transcript).toContain('[snapshot exercise]');
          const popup = page.waitForEvent('popup');
          await dialog.getByRole('link', { name: /Read the walkthrough/ }).click();
          const instructions = await popup;
          await expect(instructions).toHaveURL(walkthrough + slug + '/walkthrough');
          expect((await instructions.locator('body').innerText()).trim()).toBe(title + '\n\n' + guide);
          await instructions.close();

          if (surface === 'lesson') await dialog.getByRole('button', { name: 'Back to lesson' }).click();
          else await page.goBack();
          await expect(dialog).toBeHidden();
          await expect(entry).toBeFocused();
          await expect(page).toHaveURL(url + origin);
          expect(learnerState(databasePath)).toBe(saved);
        }
      }
    });
  });
}
