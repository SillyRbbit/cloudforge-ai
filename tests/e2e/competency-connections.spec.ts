import { devices } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { expect, test } from './coach-fixture';
import { fixtureSql, learnerState } from './learner-database';
import { account, setupOwner } from './learner-fixture';

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' cross-course practice', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('reopens the mapped finding and preserves both learner records until explicit practice', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      const { url, databasePath, packageRegistryPath } = coachApp;
      const { read, save } = account(page, url);
      await setupOwner(page, url);
      execFileSync(resolve('.venv/bin/python'), [resolve('scripts/install-ai103-pilot.py'), '--registry', packageRegistryPath, '--revision', '2']);
      const pilot = (await read('/certifications')).courses.find((course: {certification_id: string}) => course.certification_id === 'ai-103');
      const { vendor_id, certification_id, exam_version, package_revision, generation } = pilot;
      const { enrollment_id } = await save('post', '/enrollments', {vendor_id, certification_id, exam_version, package_revision, generation});
      const api = '/enrollments/' + enrollment_id;
      const overview = url + '/#enrollments/' + enrollment_id;
      const section = page.getByRole('region', { name: 'Related practice from another course' });
      const closed = await save('post', api + '/attempts', { lesson_id: 'evaluate-grounded-answers' }, { 'Idempotency-Key': crypto.randomUUID() });
      await save('post', api + '/attempts/' + closed.id + '/submit', { revision: closed.revision });
      expect((await read(api + '/competency-connections')).connections).toEqual([]);

      const run = await save('post', '/checkpoints/outage/start', {});
      expect(run.case_id).toBe('outage-01');
      const runPath = '/checkpoints/outage/' + run.id;
      const inspected = await save('post', runPath + '/inspect', { snapshot_id: 'endpointslice' });
      const draft = await save('put', runPath + '/draft', {...inspected.draft, diagnosis: 'service', observation: 'endpoints',
        resource: 'service', manifest: run.starters.service});
      const first = await save('post', runPath + '/check', { draft_revision: draft.draft.revision });
      expect(first).toMatchObject({score: 2, outcome: 'miss'});
      await page.goto(overview);
      await expect(section).toContainText('Supporting observation met');
      await expect(section).toContainText('No hint used');
      await expect(section.getByRole('link', {name:'Open original checkpoint result'})).toHaveAttribute('href', new RegExp(first.id + '$'));
      // A newer, hinted 2/3 misses the observation but corrects the repair. Both overall scores are identical.
      const hinted = await save('post', runPath + '/hint', { result_id: first.id });
      const newerDraft = await save('put', runPath + '/draft', {...hinted.draft, observation: 'ingress',
        manifest: run.starters.service.replace('app: worker', 'app: api')});
      const latest = await save('post', runPath + '/check', { draft_revision: newerDraft.draft.revision });
      expect(latest).toMatchObject({score: 2, outcome: 'miss'});
      const checked = await read(runPath + '/results/' + latest.id);
      expect(checked.feedback.find((finding: {id:string}) => finding.id === 'evidence').passed).toBe(false);

      const cka = await save('post', '/attempts', {lesson_id: 'cka-network-policy'}, {'Idempotency-Key': crypto.randomUUID()});
      // An expired but unsettled CKA quiz catches accidental workspace reads that would write a grade.
      fixtureSql(databasePath, 'db.execute("UPDATE attempts SET deadline_at=started_at-1 WHERE id=?", (sys.argv[2],))\ndb.commit()', cka.id);
      const before = learnerState(databasePath);
      await page.reload();
      await expect(section).toContainText('Supporting observation missed');
      await expect(section).toContainText('2 / 3 overall');
      await expect(section).toContainText('Hint used');
      await section.getByText('Mapping and evidence versions').click();
      await expect(section).toContainText('troubleshooting-05');
      await expect(section).toContainText('outage-01');
      await expect(section).toContainText('Package release 2');
      await expect(section.locator('time')).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      const source = section.getByRole('link', {name:'Open original checkpoint result'});
      await source.click();
      const sourceUrl = page.url();
      expect(new URL(sourceUrl).hash).toBe('#checkpoint/' + run.id + '/result/' + latest.id);
      await expect(page.getByTestId('checkpoint-feedback-evidence')).toContainText('Needs attention');
      await expect(page.getByTestId('checkpoint-result-hints')).not.toHaveText('None');
      await expect(page.getByTestId('checkpoint-feedback-repair')).toContainText('Met');
      await coachApp.restartApp();
      await page.reload();
      await expect(page).toHaveURL(sourceUrl);
      await expect(page.getByTestId('checkpoint-feedback-evidence')).toContainText('Needs attention');
      expect(await read(runPath + '/results/' + latest.id)).toEqual(checked);
      await page.getByRole('link', { name:'Return to course overview' }).click();
      await expect(page).toHaveURL(overview);
      await section.getByRole('link', { name:'Preview related practice' }).click();
      await expect(page.getByRole('heading', {name:'Which claims does the evidence support?', level: 1})).toBeVisible();
      expect(learnerState(databasePath)).toBe(before);

      const created = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith(api + '/attempts'));
      await page.getByRole('button', { name:'Start practice' }).click();
      const active = await (await created).json();
      const bookmark = url + '/#enrollments/' + enrollment_id + '/attempts/' + active.id;
      await expect(page).toHaveURL(bookmark);
      const choice = page.getByRole('checkbox').first();
      await choice.check();
      await page.getByRole('button', { name:'Save answers' }).click();
      await expect(page.getByRole('status')).toHaveText('Answers saved to your account.');
      const afterStart = learnerState(databasePath);
      await page.getByRole('link', {name:'Course overview'}).click();
      await expect(section).toContainText('Supporting observation missed');
      await coachApp.restartApp();
      await page.reload();
      await page.getByRole('link', {name:'Resume activity'}).click();
      await expect(page).toHaveURL(bookmark);
      await expect(choice).toBeChecked();
      await expect(page.locator('time')).toHaveAttribute('datetime', active.deadline_at);
      expect((await read(api + '/attempts/' + closed.id)).score).toBe(0);
      expect(await read(runPath + '/results/' + latest.id)).toEqual(checked);
      expect(learnerState(databasePath)).toBe(afterStart);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    });
  });
}
