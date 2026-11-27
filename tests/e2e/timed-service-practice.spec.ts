import { devices, type Page } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { account, gradedPractical, seedPolicyRepair, setupOwner } from './learner-fixture';
import { fixtureSql, learnerState } from './learner-database';
import { seedPracticalObservations, seedSyntheticObservations } from './live-lab-operator';

const runs = '/live-lab/runs';
const action = 'Practice this Service routing miss, then retry';
const button = (page: Page, name: string) => page.getByRole('button', {name, exact: true});

function coachAndReviews(database: string) {
  return fixtureSql(database, [
    'db.execute("PRAGMA query_only=ON")',
    'print(json.dumps([list(db.execute("SELECT * FROM coach_sessions ORDER BY id")),list(db.execute("SELECT * FROM followup_reviews ORDER BY id"))]))',
  ].join('\n'));
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' timed Service routing practice', () => {
    test.use(mobile ? {viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent}
      : {viewport: {width: 1440, height: 900}});

    test('reopens an exact Service finding when the historical submission lacks its score, outcome and check time',
      {tag: '@restart-web'}, async ({page, coachApp}) => {
        const {url, databasePath} = coachApp;
        await setupOwner(page, url);
        const miss = await gradedPractical(page, coachApp, ['service'], undefined, true);
        const finding = miss.result.requirements.find((r: {id: string}) => r.id === 'service');
        expect(finding).toMatchObject({passed: false, feedback: expect.any(String)});
        fixtureSql(databasePath, [
          "sql = \"UPDATE live_practicals SET result = json_remove(result, '$.checked_at', '$.score', '$.total', '$.outcome') WHERE run_id = ? AND json_extract(result, '$.event_id') = ?\"",
          'assert db.execute(sql, sys.argv[2:4]).rowcount == 1',
          'db.commit()',
        ].join('\n'), miss.id, miss.result.event_id);
        const frozen = learnerState(databasePath);
        await coachApp.restartApp();
        await page.goto(miss.url);
        const grade = page.getByRole('region', {name: 'Practical assessment result'});
        await expect(grade.getByRole('heading')).toHaveText('Recorded practical findings');
        await expect(grade.getByText('Score unavailable', {exact: true})).toBeVisible();
        await expect(grade).not.toContainText(/Checked |1969|1970|Invalid Date|NaN|\d+ \/ \d+/);
        const row = grade.getByRole('listitem').filter({hasText: 'Reporting client access · Missed'});
        await expect(row.getByText(finding.feedback, {exact: true})).toBeVisible();
        await page.getByRole('link', {name: action, exact: true}).click();
        await expect(page).toHaveURL(miss.url + '/service-practice');
        const panel = page.getByRole('region', {name: 'Linked Service practice'});
        await expect(panel).toContainText(/0 ready endpoints/i);
        await expect(panel).toContainText(/client access failed/i);
        const source = panel.getByRole('link', {name: 'Open source practical result'});
        await expect(source).toHaveAttribute('href', miss.hash);
        await source.click();
        await expect(page).toHaveURL(miss.url);
        await expect(grade.getByRole('heading')).toHaveText('Recorded practical findings');
        expect(learnerState(databasePath)).toBe(frozen);
      });

    test('resumes a linked Service run and reopens the exact guided, timed and portable evidence after restart',
      {tag: '@restart-web'}, async ({page, browser, coachApp}) => {
        test.setTimeout(120_000);
        const {url, databasePath} = coachApp;
        const {read, save} = account(page, url);
        await setupOwner(page, url);
        const other = coachApp.seedSecondOwner();
        const {offer} = await seedPolicyRepair(page, url, true);
        const date = new Date(offer.suggested_date + 'T12:00:00Z');
        date.setUTCDate(date.getUTCDate() - 3);
        const review = await save('post', '/coach/followups/' + offer.id,
          {command: 'accept', scheduled_date: date.toISOString().slice(0, 10), revision: offer.revision});
        const {session} = await save('post', '/coach/start', {scope: 'dashboard'});
        expect(session).toMatchObject({action: 'followup', target_id: review.id});
        const preserved = coachAndReviews(databasePath);

        const source = await gradedPractical(page, coachApp, ['service'], undefined, true);
        const timed = await read(runs + '/' + source.id);
        const path = runs + '/' + source.id + '/results/' + source.result.event_id + '/service-practice';
        const bookmark = source.url + '/service-practice';
        const guided = await save('post', runs, {lab_type: 'service'});
        const guidedHash = '#live-lab/' + guided.id;
        seedSyntheticObservations(databasePath, guided.id, ['preflight', 'deploy', 'baseline', 'fault']);
        const before = learnerState(databasePath);
        await page.goto(source.url);
        await page.getByRole('link', {name: action, exact: true}).click();
        await expect(page).toHaveURL(bookmark);
        const panel = page.getByRole('region', {name: 'Linked Service practice', exact: true});
        const preview = await read(path);
        expect(preview).toMatchObject({service_run_id: null, resolving_result: null, source: {score: 2, assisted: true}});
        expect(preview.observation).toMatch(/0 ready|zero ready/i);
        expect(preview.observation).toMatch(/failed|could not reach|did not reach/i);
        await expect(panel).toContainText(preview.observation);
        await button(page, 'Link and resume Service practice').click();
        await button(page, 'Keep my current work').click();
        expect(learnerState(databasePath)).toBe(before);
        await button(page, 'Link and resume Service practice').click();
        const [accepted] = await Promise.all([
          page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/v1' + path),
          button(page, 'Switch activity').click(),
        ]);
        expect(accepted.ok(), await accepted.text()).toBe(true);
        await expect(page).toHaveURL(url + '/' + guidedHash);
        const body = accepted.request().postDataJSON();
        const duplicates = await Promise.all([save('post', path, body), save('post', path, body)]);
        expect(duplicates[0]).toEqual(duplicates[1]);
        expect(duplicates[0]).toMatchObject({service_run_id: guided.id, state: 'resume'});
        expect((await read(runs + '?lab_type=service')).runs.map((r: {id:string}) => r.id)).toEqual([guided.id]);

        await coachApp.restartApp();
        await page.reload();
        await expect(page.getByRole('radio', {name: 'Service selector mismatch'})).toBeVisible();
        await expect(page.locator('a[href="' + source.hash + '/service-practice"]')).toBeVisible();
        await page.getByRole('radio', {name: 'Service selector mismatch'}).check();
        const [diagnosis] = await Promise.all([
          page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith('/' + guided.id + '/diagnosis')),
          button(page, 'Save diagnosis').click(),
        ]);
        expect(diagnosis.ok()).toBe(true);
        seedSyntheticObservations(databasePath, guided.id, ['repair', 'recovery', 'cleanup']);
        const result = await read(runs + '/' + guided.id);
        expect(result.status).toBe('passed');
        await page.goto(bookmark);
        const completed = await read(path);
        expect(completed).toMatchObject({state: 'complete', service_run_id: guided.id, resolving_result: null});
        expect((await read(runs + '?lab_type=practical')).runs).toHaveLength(1);
        await button(page, 'View timed practical attempts').click();
        await button(page, 'Switch activity').click();
        await expect(page).toHaveURL(url + '/#live-practical');
        expect((await read(runs + '?lab_type=practical')).runs).toHaveLength(1);
        await button(page, 'Start another practical').click();
        await expect(page).toHaveURL(/#live-practical\/[a-f0-9-]+$/);
        const retryId = page.url().split('/').at(-1)!;
        seedPracticalObservations(databasePath, retryId, ['preflight', 'setup', 'submit', 'cleanup']);
        const retry = (await read(runs + '/' + retryId)).practical.result;
        expect(retry).toMatchObject({score: 3, outcome: 'retry_pass'});
        await gradedPractical(page, coachApp, ['service'], retryId);
        expect(coachAndReviews(databasePath)).toBe(preserved);
        const frozen = learnerState(databasePath);

        await coachApp.restartApp();
        await page.goto(bookmark);
        await expect(panel).toContainText(preview.observation);
        const restored = await read(path);
        expect(restored).toMatchObject({source: preview.source, service_run_id: guided.id,
          observations: completed.observations, resolving_result: {run_id: retryId, event_id: retry.event_id}});
        const savedStages = [
          {stage: 'fault', heading: 'Observe a routing fault', value: 'app=report-old'},
          {stage: 'recovery', heading: 'Prove that access recovered', value: 'summary'},
          {stage: 'cleanup', heading: 'Verify cleanup', value: '0'},
        ];
        for (const {stage, heading, value} of savedStages) {
          const event = result.events.find((e: {stage: string}) => e.stage === stage);
          const hash = guidedHash + '/' + event.id;
          await panel.locator('a[href="' + hash + '"]').click();
          await expect(page).toHaveURL(url + '/' + hash);
          const record = page.getByRole('article', {name: 'Saved lab record'});
          await expect(record.getByRole('heading', {name: heading})).toBeVisible();
          await expect(record.getByText(value, {exact: true})).toBeVisible();
          await page.locator('a[href="' + source.hash + '/service-practice"]').click();
          await expect(page).toHaveURL(bookmark);
        }
        await panel.getByRole('link', {name: 'Open source practical result'}).click();
        await expect(page).toHaveURL(source.url);
        await expect(page.getByRole('region', {name: 'Practical assessment result'})).toContainText('2 / 3');
        expect(await read(runs + '/' + source.id)).toEqual(timed);
        await page.goto(bookmark);
        await expect(panel).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await panel.getByRole('link', {name: 'Open resolving timed result'}).click();
        await expect(page).toHaveURL(url + '/#live-practical/' + retryId + '/' + retry.event_id);
        await expect(page.getByRole('region', {name: 'Practical assessment result'})).toContainText('3 / 3');
        const pair = {miss_id: 'timed:' + source.result.event_id + ':service', resolution_id: 'timed:' + retry.event_id + ':service'};
        const exportPath = '/objectives/troubleshooting-05/evidence/export';
        const approved = await save('post', exportPath + '/preview', pair);
        expect(JSON.parse(approved.json_text)).toMatchObject({requirement: 'service', miss: {provenance: {event_id: source.result.event_id}},
          resolution: {provenance: {event_id: retry.event_id}}});
        const token = (await read('/auth/session')).csrf_token;
        const download = await page.request.post(url + '/api/v1' + exportPath + '/download',
          {data: {...pair, preview_token: approved.preview_token}, headers: {Origin: url, 'X-CSRF-Token': token}});
        expect(download.ok()).toBe(true);
        expect(await download.body()).toEqual(Buffer.from(approved.json_text));

        const context = await browser.newContext();
        try {
          const foreign = await context.newPage();
          await foreign.goto(url);
          await foreign.getByLabel('Email', {exact: true}).fill(other.email);
          await foreign.getByLabel('Password', {exact: true}).fill(other.password);
          await button(foreign, 'Sign in').click();
          await expect(foreign.getByTestId('dashboard-coach')).toBeVisible();
          const session = await account(foreign, url).read('/auth/session');
          for (const endpoint of [path, runs + '/' + guided.id, runs + '/' + retryId]) {
            expect((await foreign.request.get(url + '/api/v1' + endpoint)).status()).toBe(404);
          }
          const denied = await foreign.request.post(url + '/api/v1' + path, {data: body,
            headers: {Origin: url, 'X-CSRF-Token': session.csrf_token}});
          expect(denied.status()).toBe(404);
          expect(await denied.text()).not.toContain(guided.id);
        } finally {
          await context.close();
        }
        expect(learnerState(databasePath)).toBe(frozen);
      });
  });
}
