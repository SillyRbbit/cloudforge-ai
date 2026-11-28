import { devices, type Page } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { account, setupOwner, seedPolicyRepair } from './learner-fixture';
import type { components } from '../../packages/contracts/schema';
import { fixtureSql, learnerState } from './learner-database';
import { rehearsePodIncidents, rehearseRollout } from './live-lab-operator';

const collection = '/live-lab/runs';
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const title = 'Did my container restart, or was my Pod replaced?';

async function predict(page: Page, label: string) {
  await page.getByRole('radio', { name: label, exact: true }).check();
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith('/prediction')),
    button(page, 'Save prediction').click(),
  ]);
  expect(response.ok(), await response.text()).toBe(true);
  return response.json();
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' Pod incident investigation', () => {
    test.use(mobile
      ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });
    test('compares three incidents and reopens the original prediction, blocked check, recovery and cleanup',
      {tag: '@restart-web'}, async ({ page, browser, coachApp }, testInfo) => {
        test.setTimeout(120000);
        const { url, databasePath } = coachApp;
        const { read, save } = account(page, url);
        await setupOwner(page, url);
        const other = coachApp.seedSecondOwner();

        const rollout = await save('post', collection, { lab_type: 'workloads-01' });
        const rolloutPath = collection + '/' + rollout.id;
        rehearseRollout(databasePath, rollout.id, ['preflight', 'deploy', 'baseline', 'fault']);
        const beforeRepair = await read(rolloutPath);
        await save('post', rolloutPath + '/diagnosis', { revision: beforeRepair.revision, choice: 'rollback_previous' });
        rehearseRollout(databasePath, rollout.id, ['repair', 'recovery', 'cleanup']);
        const oldRun = await read(rolloutPath);
        const { offer, repair } = await seedPolicyRepair(page, url, true);
        const schedule = await save('post', '/coach/followups/' + offer.id,
          {command: 'accept', scheduled_date: offer.suggested_date, revision: offer.revision});
        await save('post', '/coach/start', { scope: 'networking-02' });
        function preservedWork() {
          return fixtureSql(databasePath, [
            'db.execute("PRAGMA query_only=ON")',
            'tables=["coach_sessions","followup_reviews","exercise_results","exercise_drafts"]',
            'print(json.dumps([db.execute("SELECT * FROM "+table+" ORDER BY rowid").fetchall() for table in tables]))',
          ].join('\n'));
        }
        const otherWork = preservedWork();

        await page.goto(url + '/#lesson/cka-deployments');
        await button(page, 'Open Pod incident lab').click();
        await expect(page.getByRole('heading', { name: title })).toBeVisible();
        expect((await read(collection + '?lab_type=workloads-04')).runs).toEqual([]);
        await page.goto(url + '/#objectives');
        await button(page, 'Open Pod incident lab').click();
        await button(page, 'Start live lab').click();
        await expect(page).toHaveURL(/#pod-lab\/[a-f0-9-]{36}$/);
        const runUrl = page.url();
        const id = runUrl.split('/').at(-1)!;
        const path = collection + '/' + id;
        async function advance(...stages: string[]) {
          await expect(button(page, 'Refresh observations')).toBeVisible();
          rehearsePodIncidents(databasePath, id, stages);
          await button(page, 'Refresh observations').click();
        }
        await advance('preflight', 'deploy', 'baseline');
        await button(page, 'Show one hint').click();
        await page.getByText(/Hint used|Hint requested/i).first().waitFor();
        // A missed prediction must remain inspectable alongside the measured outcome.
        const first = await predict(page, 'A replacement Pod gets a different UID');
        expect(first.next_stage).toBe('unready');
        await advance('unready', 'rejoin');
        await predict(page, 'The container restarts in the same Pod');
        await advance('blocked_restart');
        const blocked = await read(path);
        const failed = blocked.events.at(-1);
        expect(failed).toMatchObject({ stage: 'restart', status: 'blocked' });
        await button(page, 'Open observation ' + blocked.events.length).click();
        await expect(page).toHaveURL(runUrl + '/' + failed.id);
        await coachApp.restartApp();
        await page.reload();
        const record = page.getByRole('article', { name: 'Saved lab record' });
        await expect(record).toContainText('Blocked check');
        expect(await read(path)).toEqual(blocked);
        await page.goto(runUrl);
        await advance('restart');
        await predict(page, 'A replacement Pod gets a different UID');
        await advance('replace', 'cleanup');
        const finished = await read(path);
        expect(finished).toMatchObject({status: 'rehearsed', evidence_origin: 'synthetic'});
        type Event = components['schemas']['LiveLabEventView'];
        const events: Event[] = finished.events;
        function verified(stage: string) {
          return events.find(event => event.stage === stage && event.status === 'verified')!;
        }
        const base = verified('baseline').fields;
        const off = verified('unready').fields;
        const on = verified('rejoin').fields;
        const restarted = verified('restart').fields;
        const replaced = verified('replace').fields;
        expect(off).toMatchObject({pod_uid:base.pod_uid, restart_count:base.restart_count, ready_targets:[base.peer_name]});
        expect(on).toMatchObject({pod_uid:base.pod_uid, restart_count:base.restart_count});
        expect(restarted).toMatchObject({pod_uid:base.pod_uid, restart_count:base.restart_count! + 1});
        expect(replaced.pod_uid).not.toBe(base.pod_uid);
        for (const f of [base, off, on, restarted, replaced]) {
          expect(f).toMatchObject({replicaset_uid: base.replicaset_uid, peer_uid: base.peer_uid, client_response:'summary'});
          if (f !== off) expect(f.ready_targets).toHaveLength(2);
        }
        expect(verified('cleanup').fields).toMatchObject({namespace_retained:true, owned_objects_remaining:0});
        expect(events.filter(e => e.status === 'answered')).toHaveLength(3);
        expect(events.filter(e => e.stage === 'hint')).toHaveLength(1);
        expect((await read('/coach/followups/' + offer.id)).scheduled_date).toBe(schedule.scheduled_date);
        expect(await read('/exercise-results/' + repair.id)).toEqual(repair);

        const frozen = learnerState(databasePath);
        await coachApp.restartApp();
        await page.reload();
        for (const stage of ['unready', 'rejoin', 'restart', 'replace']) {
          const selected = verified(stage);
          await page.goto(runUrl + '/' + selected.id);
          await expect(record).toContainText('Synthetic test evidence');
          const comparison = page.getByRole('region', {name: 'Pod evidence comparison'});
          await expect(comparison).toContainText(base.pod_uid!);
          await expect(comparison).toContainText(selected.fields.pod_uid!);
          await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        }
        await page.screenshot({path:testInfo.outputPath('replacement-evidence.png')});
        for (const saved of [events.find(e => e.stage === 'expect_ready')!, failed, verified('cleanup')]) {
          await page.goto(runUrl + '/' + saved.id);
          await expect(record).toBeVisible();
          await expect(page).toHaveURL(runUrl + '/' + saved.id);
        }
        expect(await read(path)).toEqual(finished);
        expect(await read(rolloutPath)).toEqual(oldRun);
        expect(learnerState(databasePath)).toBe(frozen);
        expect(preservedWork()).toBe(otherWork);
        const ctx = await browser.newContext();
        try {
          const foreign = await ctx.newPage();
          await foreign.goto(url);
          await foreign.getByLabel('Email',{exact:true}).fill(other.email);
          await foreign.getByLabel('Password',{exact:true}).fill(other.password);
          await button(foreign,'Sign in').click();
          await expect(foreign.getByTestId('dashboard-coach')).toBeVisible();
          expect((await foreign.request.get(url+'/api/v1'+path)).status()).toBe(404);
          expect((await account(foreign,url).read(collection+'?lab_type=workloads-04')).runs).toEqual([]);
        } finally { await ctx.close(); }
      });
  });
}

test('a native objective bookmark wins over a pending lab navigation', async ({ page, coachApp }) => {
  await setupOwner(page, coachApp.url);
  await page.goto(coachApp.url + '/#lesson/cka-deployments');
  await button(page, 'Open Pod incident lab').evaluate(element => {
    // Follow the bookmark before React commits the preceding history update.
    (element as HTMLButtonElement).click();
    window.location.hash = 'objectives';
  });
  await expect(page).toHaveURL(coachApp.url + '/#objectives');
  await expect(page.getByRole('heading', { name: 'Pinned CKA curriculum', exact: true })).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(coachApp.url + '/#pod-lab');
  await expect(page.getByRole('heading', { name: title })).toBeVisible();
});
