import { devices, type Page } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { account, broadPolicy, gradedPractical, networkExercise, saveNetworkMiss, seedPolicyRepair, setupOwner, validPolicy } from './learner-fixture';
import { fixtureSql, learnerState } from './learner-database';
import { seedPracticalObservations } from './live-lab-operator';

const exercise = '/exercises/' + networkExercise;
const runs = '/live-lab/runs';
const practiceName = 'Practice this NetworkPolicy miss, then retry';
const region = (page: Page) => page.getByRole('region', { name: 'Linked NetworkPolicy practice', exact: true });
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const editor = (page: Page) => page.getByRole('textbox', { name: 'YAML manifest', exact: true });

// A normal submission outside the handoff can advance its own coach. Capture the ledgers separately
// around the linked check so changes caused by the independent submission cannot mask a regression.
function coachAndReviews(database: string) {
  return fixtureSql(database, [
    'db.execute("PRAGMA query_only=ON")',
    'print(json.dumps([list(db.execute("SELECT * FROM coach_sessions ORDER BY id")),list(db.execute("SELECT * FROM followup_reviews ORDER BY id"))]))',
  ].join('\n'));
}

async function clickResponse(page: Page, path: string, label: string) {
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/v1' + path),
    button(page, label).click(),
  ]);
  expect(response.ok(), await response.text()).toBe(true);
  return response.json();
}

async function postWithOwnerSession(page: Page, url: string, path: string, data: object) {
  const session = await account(page, url).read('/auth/session');
  return page.request.post(url + '/api/v1' + path, { data, headers: { Origin: url, 'X-CSRF-Token': session.csrf_token } });
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' timed NetworkPolicy practice', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('preserves the timed grade, current draft and due work through an explicit practice and timed retry',
      { tag: '@restart-web' }, async ({ page, browser, coachApp }) => {
        test.setTimeout(100_000);
        const { url, databasePath } = coachApp;
        const { read, save } = account(page, url);
        await setupOwner(page, url);
        const other = coachApp.seedSecondOwner();
        const { offer } = await seedPolicyRepair(page, url, false);
        const scoped = '/coach?scope=networking-02';
        const previous = (await read(scoped)).session;
        if (previous) await save('post', '/coach/session', { session_id: previous.id, revision: previous.revision, command: 'end' });
        const { miss: previousCheck, edited } = await saveNetworkMiss(page, url);
        const { session } = await save('post', '/coach/start', { scope: 'networking-02' });
        expect(session).toMatchObject({ action: 'repair', target_id: networkExercise });
        const duePath = '/coach/followups/' + offer.id;
        const repairDate = new Date(offer.suggested_date + 'T12:00:00Z');
        repairDate.setUTCDate(repairDate.getUTCDate() - 3);
        const due = await save('post', duePath, { command: 'accept', scheduled_date: repairDate.toISOString().slice(0, 10), revision: offer.revision });
        const dashboard = await save('post', '/coach/start', { scope: 'dashboard' });
        expect(dashboard.session).toMatchObject({ action: 'followup', target_id: due.id });

        // Synthetic terminal observations only. A verified listener + worker-access failure is the eligible source.
        const harbor = await gradedPractical(page, coachApp, ['policy'], undefined, true);
        const source = await read(runs + '/' + harbor.id);
        const sourceRef = { run_id: harbor.id, event_id: harbor.result.event_id };
        const path = runs + '/' + harbor.id + '/results/' + harbor.result.event_id + '/policy-practice';
        const bookmark = harbor.url + '/policy-practice';
        const draftPage = bookmark + '/exercise';
        const beforeOffer = learnerState(databasePath);
        await page.goto(harbor.url);
        await page.getByRole('link', { name: practiceName, exact: true }).click();
        await expect(page).toHaveURL(bookmark);
        const panel = region(page);
        await expect(panel).toContainText('The worker reached 2 of 2 healthy API listeners on TCP 8080.');
        expect((await read(path))).toMatchObject({ accepted: false, results: [], resolving_result: null, source: sourceRef });
        expect(learnerState(databasePath)).toBe(beforeOffer);

        const draftBefore = (await read(exercise)).draft;
        expect(draftBefore.manifest).toBe(edited);
        const current = await save('put', exercise + '/draft', {
          exercise_revision: 1, revision: draftBefore.revision, manifest: edited + '# Newer edit saved in another tab.\n',
        });
        await panel.getByRole('button', { name: 'Link and open NetworkPolicy practice' }).click();
        await button(page, 'Keep my current work').click();
        expect((await read(path)).accepted).toBe(false);
        await panel.getByRole('button', { name: 'Link and open NetworkPolicy practice' }).click();
        await button(page, 'Switch activity').click();
        await expect(page).toHaveURL(draftPage);
        await expect(editor(page)).toHaveValue(current.manifest);
        const beforeDuplicate = learnerState(databasePath);
        const [first, second] = await Promise.all([save('post', path, {}), save('post', path, {})]);
        expect(first).toEqual(second);
        expect(first).toMatchObject({ accepted: true, results: [] });
        expect(learnerState(databasePath)).toBe(beforeDuplicate);

        await coachApp.restartApp();
        await page.reload();
        await expect(page).toHaveURL(draftPage);
        await expect(editor(page)).toHaveValue(current.manifest);
        const held = coachAndReviews(databasePath);
        const fixed = validPolicy + '# Use only the intended client in this practice check.\n';
        await editor(page).fill(fixed);
        const practiceCheck = await clickResponse(page, exercise + '/check', 'Check manifest');
        expect(practiceCheck).toMatchObject({ label: 'manifest checked', manifest: fixed, total: 5, score: 5 });
        const checkPage = bookmark + '/checks/' + practiceCheck.id;
        await expect(page).toHaveURL(checkPage);
        const back = page.getByRole('link', { name: 'Return to linked NetworkPolicy practice' });
        await back.click();
        await expect(page).toHaveURL(bookmark);
        expect((await read(path)).results).toMatchObject([{ id: practiceCheck.id, reused_result: false, score: 5 }]);
        expect((await read(path)).resolving_result).toBeNull();
        expect(coachAndReviews(databasePath)).toBe(held);
        expect((await read('/exercise-results/' + previousCheck.id)).id).toBe(previousCheck.id);
        expect(await read(runs + '/' + harbor.id)).toEqual(source);
        expect((await read(runs + '?lab_type=practical')).runs).toHaveLength(1);

        // An ordinary newer check is deliberately submitted outside this practice.
        const draft = (await read(exercise)).draft;
        const updated = await save('put', exercise + '/draft', { exercise_revision: 1, revision: draft.revision,
          manifest: broadPolicy + '# Independent later check.\n' });
        const unrelated = await save('post', exercise + '/check', { exercise_revision: 1, draft_revision: updated.revision });
        expect(unrelated).toMatchObject({ score: 4, total: 5 });
        const userEdit = await save('put', exercise + '/draft', { exercise_revision: 1, revision: updated.revision,
          manifest: updated.manifest + '# Keep my current draft.\n' });
        expect((await read(path)).results.map((r: {id: string}) => r.id)).toEqual([practiceCheck.id]);
        expect((await read(path)).resolving_result).toBeNull();
        await panel.getByRole('button', { name: 'View timed practical attempts' }).click();
        await button(page, 'Switch activity').click();
        await expect(page).toHaveURL(url + '/#live-practical');
        expect((await read(runs + '?lab_type=practical')).runs).toHaveLength(1);
        await button(page, 'Start another practical').click();
        await expect(page).toHaveURL(/#live-practical\/[a-f0-9-]+$/);
        const retryId = page.url().split('/').at(-1)!;
        expect((await read(runs + '/' + retryId)).practical).toMatchObject({ variant: 'orchard', deadline_at: null });
        seedPracticalObservations(databasePath, retryId, ['preflight', 'setup', 'submit', 'cleanup']);
        const retry = (await read(runs + '/' + retryId)).practical.result;
        expect(retry).toMatchObject({ outcome: 'retry_pass', score: 3 });
        const repeat = await gradedPractical(page, coachApp, [], retryId);
        const afterRetry = learnerState(databasePath);
        await coachApp.restartApp();
        await page.goto(bookmark);
        const resolved = await read(path);
        expect(resolved).toMatchObject({ accepted: true, source: sourceRef, results: [{ id: practiceCheck.id }],
          resolving_result: { run_id: retryId, event_id: retry.event_id } });
        await panel.getByRole('link', { name: 'Open resolving timed result' }).click();
        await expect(page).toHaveURL(url + '/#live-practical/' + retryId + '/' + retry.event_id);
        await page.goto(bookmark);
        await panel.getByRole('link', { name: 'Open manifest check' }).click();
        await expect(page).toHaveURL(checkPage);
        await expect(page.getByTestId('exercise-result')).toContainText('manifest checked');
        await page.goto(draftPage);
        await expect(editor(page)).toHaveValue(userEdit.manifest);
        await page.goto(bookmark);
        await panel.getByRole('link', { name: 'Open source practical result' }).click();
        await expect(page).toHaveURL(harbor.url);
        await expect(page.getByRole('region', { name: 'Practical assessment result' })).toContainText('2 / 3');
        expect(await read(runs + '/' + harbor.id)).toEqual(source);
        expect((await read(duePath)).scheduled_date).toBe(due.scheduled_date);

        const selection = { miss_id: 'timed:' + harbor.result.event_id + ':policy', resolution_id: 'timed:' + retry.event_id + ':policy' };
        const exporter = '/objectives/networking-02/evidence/export';
        const preview = await save('post', exporter + '/preview', selection);
        const artifact = JSON.parse(preview.json_text);
        expect(artifact).toMatchObject({ requirement: 'policy', miss: { provenance: { event_id: harbor.result.event_id } },
          resolution: { provenance: { event_id: retry.event_id } } });
        expect(preview.json_text).not.toContain(repeat.result.event_id);
        expect(artifact.miss.observation.worker_denied).toBe(false);
        const downloaded = await postWithOwnerSession(page, url, exporter + '/download', { ...selection, preview_token: preview.preview_token });
        expect(downloaded.ok()).toBe(true);
        expect(await downloaded.body()).toEqual(Buffer.from(preview.json_text));
        expect(learnerState(databasePath)).toBe(afterRetry);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

        const context = await browser.newContext();
        try {
          const foreign = await context.newPage();
          await foreign.goto(url);
          await foreign.getByLabel('Email', { exact: true }).fill(other.email);
          await foreign.getByLabel('Password', { exact: true }).fill(other.password);
          await foreign.getByRole('button', { name: 'Sign in', exact: true }).click();
          await expect(foreign.getByTestId('dashboard-coach')).toBeVisible();
          expect((await foreign.request.get(url + '/api/v1' + path)).status()).toBe(404);
          expect((await postWithOwnerSession(foreign, url, path, {})).status()).toBe(404);
          const rejected = await postWithOwnerSession(foreign, url, exercise + '/check', { exercise_revision: 1,
            draft_revision: userEdit.revision, policy_practice_source: sourceRef });
          expect(rejected.status()).toBe(404);
        } finally {
          await context.close();
        }
        expect(learnerState(databasePath)).toBe(afterRetry);
      });
  });
}
