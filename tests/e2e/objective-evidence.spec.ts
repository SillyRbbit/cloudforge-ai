import { openCkaSection } from './course-menu';
import { devices, type Page } from '@playwright/test';
import { fixtureSql, learnerState } from './learner-database';
import { test, expect } from './coach-fixture';
import { account, gradedPractical, setupOwner, validPolicy } from './learner-fixture';
import { seedPracticalObservations, seedStorageObservations } from './live-lab-operator';

type Item = { kind: string; href: string | null; outcome: string; title: string; detail: string;
  exposure: string | null; assistance: string | null; finding: string | null;
  resolved_by: { href: string } | null };
type Evidence = { items: Item[]; next_action: { label: string; href: string; reason: string } | null };

const network = 'networking-02';
const storage = 'storage-03';
const evidenceRoute = (objective: string) => '#objectives/' + objective + '/evidence';
const region = (page: Page) => page.getByRole('region', { name: 'Objective evidence', exact: true });
const evidence = (page: Page, url: string, objective: string): Promise<Evidence> =>
  account(page, url).read('/objectives/' + objective + '/evidence');

async function login(page: Page, email = 'coach@cloudforge.test', password = 'Local-coach-fixture-only!') {
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
}

async function openEvidence(page: Page, url: string, objective: string) {
  await page.goto(url + '/' + evidenceRoute(objective));
  await expect(region(page).getByRole('heading', { name: 'Saved evidence' })).toBeVisible();
}

function sourceLink(page: Page, href: string) {
  // The source appends return context to the exact immutable record.
  return region(page).locator('a[href*="' + href.slice(1) + '"]').first();
}

async function noHorizontalScroll(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
}

for (const device of ['desktop', 'emulated Pixel 7'] as const) {
  test.describe(device + ' objective evidence', () => {
    test.use(device === 'desktop' ? { viewport: { width: 1440, height: 900 } }
      : { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent });

    test('map, frozen item scores, static check, exact return and account isolation', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      test.setTimeout(90_000);
      const { url, databasePath } = coachApp;
      const { read, save } = account(page, url);
      await setupOwner(page, url);
      // Let a keyboard user reach a link before the route's scheduled focus runs.
      await page.evaluate(() => {
        const requestFrame = window.requestAnimationFrame;
        const pending: FrameRequestCallback[] = [];
        window.requestAnimationFrame = (callback) => {
          if (location.hash !== '#objectives') return requestFrame.call(window, callback);
          return -pending.push(callback);
        };
        window.addEventListener('release-objective-map-frame', () => {
          window.requestAnimationFrame = requestFrame;
          for (const callback of pending) requestFrame.call(window, callback);
        }, { once: true });
      });
      await openCkaSection(page, 'Objective map');
      for (const id of [network, storage, 'troubleshooting-05']) {
        await expect(page.getByTestId('objective-evidence-' + id)).toHaveAccessibleName('View objective evidence');
      }
      const evidenceLink = page.getByTestId('objective-evidence-' + network);
      await evidenceLink.focus();
      await page.evaluate(() => new Promise<void>(resolve => {
        window.dispatchEvent(new Event('release-objective-map-frame'));
        window.requestAnimationFrame(() => resolve());
      }));
      await expect(evidenceLink).toBeFocused();
      await page.keyboard.press('Enter');
      await expect(region(page).getByRole('heading', { name: 'Remaining scope' })).toBeVisible();
      await page.goBack();
      await expect(page.getByTestId('objective-evidence-' + network)).toBeVisible();
      await page.goForward();
      await expect(region(page).getByRole('heading', { name: 'Remaining scope' })).toBeVisible();
      expect((await evidence(page, url, network)).items).toEqual([]);
      await noHorizontalScroll(page);

      // Simulate a historical mixed-objective question snapshot inside this test DB only.
      const quiz = await save('post', '/attempts', { lesson_id: 'cka-network-policy' }, { 'Idempotency-Key': crypto.randomUUID() });
      fixtureSql(databasePath, [
        'row=db.execute("SELECT snapshot FROM attempts WHERE id=?", (sys.argv[2],)).fetchone()',
        'questions=json.loads(row[0])', 'assert len(questions)==5',
        'for question in questions[2:]: question["objective_ids"]=["networking-01"]',
        'questions[0]["explanation"]="Unreleased synthetic explanation for privacy testing"',
        'db.execute("UPDATE attempts SET snapshot=? WHERE id=?", (json.dumps(questions),sys.argv[2]))', 'db.commit()',
      ].join('\n'), quiz.id);
      await save('post', '/attempts/' + quiz.id + '/submit', {});
      const exercise = '/exercises/cka-network-policy-ingress';
      const draft = await save('put', exercise + '/draft', { manifest: validPolicy, exercise_revision: 1, revision: 0 });
      const checked = await save('post', exercise + '/check', { exercise_revision: 1, draft_revision: draft.revision });
      await page.reload();
      await expect(region(page)).toContainText('0/2 correct');
      const saved = await evidence(page, url, network);
      const knowledge = saved.items.find(i => i.kind === 'knowledge' && i.href?.includes(quiz.id))!;
      const manifest = saved.items.find(i => i.kind === 'manifest' && i.href?.includes(checked.id))!;
      expect(knowledge.outcome).toContain('0/2 correct');
      expect(manifest).toBeTruthy();
      expect(JSON.stringify(saved)).not.toContain('Unreleased synthetic explanation');
      expect(JSON.stringify(saved)).not.toContain('apiVersion:');
      expect(JSON.stringify(saved)).not.toMatch(/"(?:answer_key|correct_option_id|manifest|snapshot|kubeconfig)"\s*:/);
      expect([manifest.outcome, manifest.exposure].join(' ')).toMatch(/first/i);
      expect(saved.items.some(i => i.kind === 'guided_live' || i.kind === 'timed_live')).toBe(false);
      await expect(region(page)).toContainText(/manifest checked/i);
      await sourceLink(page, manifest.href!).click();
      await expect(page).toHaveURL(new RegExp(checked.id));
      await expect(page.getByText('manifest checked', { exact: false }).first()).toBeVisible();
      await page.getByRole('link', { name: 'Return to objective evidence' }).click();
      await expect(region(page)).toContainText(knowledge.outcome);
      await noHorizontalScroll(page);
      const other = coachApp.seedSecondOwner();
      await page.getByRole('button', { name: 'Sign out' }).click();
      await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
      await page.goto(url + '/' + evidenceRoute(network));
      await login(page, other.email, other.password);
      await expect(region(page).getByRole('heading', { name: 'Saved evidence' })).toBeVisible();
      expect((await read('/objectives/' + network + '/evidence')).items).toEqual([]);
      await expect(region(page)).not.toContainText(knowledge.outcome);
    });

    test('guided readback and cleanup stay separate from the timed miss and its exact resolving retry', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      test.setTimeout(120_000);
      const { url, databasePath } = coachApp;
      await setupOwner(page, url);
      const { read, save } = account(page, url);
      const harbor = await gradedPractical(page, coachApp, ['volume'], undefined, true);
      const path = '/live-lab/runs/' + harbor.id + '/results/' + harbor.result.event_id + '/storage-practice';
      await openEvidence(page, url, storage);
      const original = await evidence(page, url, storage);
      const linked = await save('post', path, { expected_storage_run_id: null });
      const storageId = linked.storage_run_id;
      seedStorageObservations(databasePath, storageId, ['preflight', 'write']);
      // Another tab explicitly started the activity. Opening the old offer must refresh it before acting.
      const active = await evidence(page, url, storage);
      expect(active.next_action?.href).toContain(storageId);
      expect(active.next_action).not.toEqual(original.next_action);
      const before = learnerState(databasePath);
      await region(page).getByRole('button', { name: original.next_action!.label, exact: true }).click();
      await expect(region(page)).toContainText('Your evidence changed');
      expect(learnerState(databasePath)).toBe(before);
      await region(page).getByRole('button', { name: active.next_action!.label, exact: true }).click();
      await expect(page.getByLabel('Current lab step')).toContainText(storageId + ' replace');

      seedStorageObservations(databasePath, storageId, ['replace', 'cleanup']);
      const completed = await read(path);
      const orchard = await gradedPractical(page, coachApp, [], harbor.id);
      const repeat = await gradedPractical(page, coachApp, [], orchard.id);
      const snapshot = await evidence(page, url, storage);
      const timed = snapshot.items.filter(i => i.kind === 'timed_live');
      const originalMiss = timed.find(i => i.href === harbor.hash)!;
      expect(originalMiss.finding).toBe('miss');
      expect(originalMiss.assistance).toMatch(/hint|assist/i);
      expect(originalMiss.resolved_by?.href).toBe(orchard.hash);
      expect(originalMiss.exposure).toBe('First attempt');
      expect(originalMiss.detail).toContain('2/3');
      const retry = timed.find(i => i.href === orchard.hash)!;
      expect(retry).toMatchObject({ finding: 'met', exposure: 'Retry variant' });
      expect(retry.detail).toMatch(/3\/3.*retry pass/i);
      expect(timed.find(i => i.href === repeat.hash)?.exposure).toMatch(/repeat/i);
      const marker = snapshot.items.find(i => i.kind === 'guided_live' && i.href?.includes(completed.replacement_event_id))!;
      const cleanup = snapshot.items.find(i => i.kind === 'cleanup' && i.href?.includes(completed.cleanup_event_id))!;
      expect(marker).toBeTruthy();
      expect(cleanup).toBeTruthy();
      const digest = learnerState(databasePath);
      await coachApp.restartApp();
      await openEvidence(page, url, storage);
      expect(await evidence(page, url, storage)).toEqual(snapshot);
      expect(learnerState(databasePath)).toBe(digest);
      await expect(region(page)).toContainText(originalMiss.outcome);
      await expect(region(page)).toContainText(retry.detail);
      await expect(region(page)).toContainText(cleanup.title);
      await noHorizontalScroll(page);
      await sourceLink(page, marker.href!).click();
      await expect(page).toHaveURL(new RegExp(completed.replacement_event_id));
      await expect(page.getByRole('article', { name: 'Saved lab record' })).toBeVisible();
      await page.getByRole('link', { name: 'Return to objective evidence' }).click();
      await expect(region(page)).toContainText(marker.outcome);
      expect((await read('/live-lab/runs/' + harbor.id)).practical.result).toEqual(harbor.result);
    });

    test('saved snapshot diagnosis, recoverable read error and map return focus', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      const { url } = coachApp;
      await setupOwner(page, url);
      const { save, read } = account(page, url);
      const path = '/exercises/cka-service-selector-repair';
      const task = await read(path);
      const draft = await save('put', path + '/draft', { exercise_revision: 1, revision: 0,
        diagnosis: 'selector', manifest: task.case.starter_manifest.replace('tier: backend', 'tier: api') });
      const checked = await save('post', path + '/check', { exercise_revision: 1, draft_revision: draft.revision });
      expect(checked.score).toBe(checked.total);
      const objective = 'troubleshooting-05';
      const pattern = '**/api/v1/objectives/' + objective + '/evidence';
      await page.route(pattern, route => route.fulfill({ status: 503, contentType: 'application/json',
        body: JSON.stringify({ detail: 'Temporary browser verification failure' }) }));
      await page.goto(url + '/' + evidenceRoute(objective));
      await expect(region(page).getByRole('alert')).toBeVisible();
      await page.unroute(pattern);
      await region(page).getByRole('button', { name: 'Try again' }).click();
      const projection = await evidence(page, url, objective);
      const snapshot = projection.items.find(i => i.kind === 'snapshot' && i.href?.includes(checked.id))!;
      expect(snapshot).toBeTruthy();
      await expect(region(page)).toContainText('Supplied snapshot');
      await expect(region(page)).toContainText(snapshot.outcome);
      expect(projection.items.some(i => i.kind === 'guided_live')).toBe(false);
      await region(page).getByRole('link', { name: 'Back to objective map' }).click();
      await expect(page.getByTestId('objective-evidence-' + objective)).toBeFocused();
      await page.keyboard.press('Enter');
      await expect(region(page)).toContainText(snapshot.outcome);
      await noHorizontalScroll(page);
    });

    test('bookmarked detail survives sign-in, restart and overdue work without grading on read', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      test.setTimeout(90_000);
      const { url, databasePath } = coachApp;
      await setupOwner(page, url);
      const { save } = account(page, url);
      await save('put', '/study-plan', { weekly_minutes: 60, start_date: new Date().toISOString().slice(0, 10), revision: null });
      await save('post', '/coach/start', { scope: 'troubleshooting-05' });
      const run = await save('post', '/live-lab/runs', { lab_type: 'practical' });
      seedPracticalObservations(databasePath, run.id, ['preflight', 'setup']);
      const attempt = await save('post', '/attempts', { lesson_id: 'cka-network-policy' }, { 'Idempotency-Key': crypto.randomUUID() });
      await page.getByRole('button', { name: 'Sign out' }).click();
      await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
      // Leave both past-deadline records unswept to catch accidental mutating startup GETs.
      fixtureSql(databasePath, [
        'db.execute("UPDATE live_practicals SET started_at=started_at-3600 WHERE run_id=?", (sys.argv[2],))',
        'db.execute("UPDATE live_practicals SET deadline=started_at+1 WHERE run_id=?", (sys.argv[2],))',
        'db.execute("UPDATE attempts SET started_at=started_at-3600,deadline_at=deadline_at-3600 WHERE id=?", (sys.argv[3],))',
        'db.commit()',
      ].join('\n'), run.id, attempt.id);
      const before = learnerState(databasePath);
      await coachApp.restartApp();
      await page.goto(url + '/' + evidenceRoute(network));
      await login(page);
      await expect(region(page).getByRole('heading', { name: 'Saved evidence' })).toBeVisible();
      expect(learnerState(databasePath)).toBe(before);
      const skip = page.getByRole('link', { name: 'Skip to main content' });
      await skip.focus();
      await page.keyboard.press('Enter');
      await expect(page).toHaveURL(url + '/' + evidenceRoute(network));
      await expect(page.getByRole('main')).toBeFocused();
      for (const id of [storage, 'troubleshooting-05', network]) {
        await openEvidence(page, url, id);
        const view = await evidence(page, url, id);
        const expired = view.items.filter(i => i.kind === 'timed_live' && i.href?.includes(run.id));
        expect(expired).toHaveLength(1);
        expect(expired[0].finding).toBe('ungraded');
        await expect(region(page)).toContainText(/expired/i);
      }
      await page.reload();
      await expect(region(page)).toContainText(/expired/i);
      expect(learnerState(databasePath)).toBe(before);
      await noHorizontalScroll(page);
    });
  });
}
