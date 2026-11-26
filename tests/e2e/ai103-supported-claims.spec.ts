import { devices, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { expect, test } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';

const pilot = 'Microsoft AI-103 · Grounded answers pilot';
const originalLesson = 'evaluate-grounded-answers';
const newLessonTitle = 'Which claims does the evidence support?';
const release = resolve('packages/certifications/microsoft/ai-103/2026-04-16/r2');
const supported: Record<string, string[]> = {
  'archive-claims': ['room', 'folder'],
  'ferry-claims': ['bicycle', 'kiosk', 'printed'],
};

type Option = { id: string; text: string };
type Scenario = { id: string; item_id: string; prompt: string; source_passage: string; ai_reply: string;
  options: Option[]; selected_option_ids: string[] };
type Feedback = { option_id: string; selected: boolean; supported: boolean; explanation: string };
type Checked = { item_id: string; correct: boolean; option_feedback: Feedback[] };

// The test's independent supported sets use the published item IDs. Private explanations
// are read by Node solely to verify release timing and the exact wording shown after grading.
function reviewedScenario(itemId: string) {
  const manifest = JSON.parse(readFileSync(join(release, 'descriptor.json'), 'utf8')).manifest;
  const activity = manifest.activities[itemId];
  const asset = (hash: string) => JSON.parse(readFileSync(join(release, 'blobs', hash), 'utf8'));
  const content = asset(activity.content_sha256);
  const explanations = asset(activity.private_grading_sha256).option_explanations as Record<string, string>;
  return (content.options as Option[]).map(o => ({
    text: o.text, supported: supported[itemId].includes(o.id), explanation: explanations[o.id],
  }));
}

function install(registry: string, revision: number) {
  execFileSync(resolve('.venv/bin/python'), [
    resolve('scripts/install-ai103-pilot.py'), '--registry', registry, '--revision', String(revision),
  ]);
}

function mutation(page: Page, path: string, method: string) {
  return page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1' + path && r.request().method() === method)
    .then(async response => { expect(response.ok(), await response.text()).toBe(true); return response.json(); });
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' multi-select practice', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('elects the reviewed update, resumes a partial set and grades exact, incomplete and extra selections',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
        const { url, packageRegistryPath } = coachApp;
        const { read, save } = account(page, url);
        const button = (name: string) => page.getByRole('button', { name, exact: true });
        const link = (name: string) => page.getByRole('link', { name, exact: true });
        const card = (name: string) => page.getByRole('article', { name, exact: true });
        const group = (q: Scenario) => page.getByRole('group', { name: q.prompt, exact: true });
        const check = (q: Scenario, text: string) => group(q).getByRole('checkbox', { name: text, exact: true });
        install(packageRegistryPath, 1);
        await setupOwner(page, url);
        await link('Certification catalog').click();
        const enrolled = mutation(page, '/enrollments', 'POST');
        await card(pilot).getByRole('button', { name: 'Enroll' }).click();
        const root = '/enrollments/' + (await enrolled).enrollment_id;
        const attempts = root + '/attempts';
        const bookmark = (id: string) => url + '/#' + attempts.slice(1) + '/' + id;
        const oldAttempt = () => save('post', attempts, { lesson_id: originalLesson }, { 'Idempotency-Key': crypto.randomUUID() });
        const graded = await oldAttempt();
        const oldResult = await save('post', attempts + '/' + graded.id + '/submit', { revision: graded.revision });
        const oldActive = await oldAttempt();
        const first = oldActive.questions[0];
        const oldDraft = await save('put', attempts + '/' + oldActive.id + '/responses/' + first.id,
          { option_id: first.options[0].id, revision: oldActive.revision });
        await page.goto(bookmark(graded.id));
        await expect(page.getByRole('heading', { name: '0 / 4', exact: true })).toBeVisible();
        install(packageRegistryPath, 2);
        await link('Switch course').click();
        expect((await read(root + '/progress')).course.enrolled_revision).toBe(1);
        const upgrade = mutation(page, root + '/upgrade', 'POST');
        await card(pilot).getByRole('button', { name: 'Use release 2', exact: true }).click();
        expect(await upgrade).toEqual({ enrollment_id: root.split('/').pop() });

        async function start() {
          await card(newLessonTitle).getByRole('button', { name: 'Open lesson' }).click();
          const created = mutation(page, attempts, 'POST');
          await button('Start practice').click();
          const attempt = await created;
          expect(attempt).toMatchObject({ pack_revision: 2, total: 2, status: 'in_progress', score: null, review: null });
          return attempt;
        }

        const attempt = await start();
        const items: Scenario[] = attempt.questions;
        expect(items.map(item => item.item_id).sort()).toEqual(Object.keys(supported).sort());
        const activeViews = JSON.stringify([attempt, await read(root + '/lessons/supported-claims'), await read(root + '/progress')]);
        expect(activeViews).not.toMatch(/"correct_option_ids?"|"private_grading_sha256"|"option_explanations"/);
        for (const q of items) {
          expect(q).toMatchObject({ strategy_id: 'multi-select-v1', selected_option_ids: [] });
          await expect(group(q)).toContainText(q.source_passage);
          await expect(group(q)).toContainText(q.ai_reply);
          const claims = reviewedScenario(q.item_id);
          await expect(group(q).getByRole('checkbox')).toHaveCount(claims.length);
          for (const claim of claims) {
            expect(activeViews).not.toContain(claim.explanation);
            await expect(group(q)).not.toContainText(claim.explanation);
          }
        }
        const archive = items.find(item => item.item_id === 'archive-claims')!;
        const subset = reviewedScenario(archive.item_id).find(claim => claim.supported)!;
        await check(archive, subset.text).check();
        await link('Switch course').click();
        const path = attempts + '/' + attempt.id;
        const savedSelection = mutation(page, path + '/responses/' + archive.id, 'PUT');
        await button('Save and switch').click();
        await savedSelection;
        const partial = await read(path);
        const checkedId = archive.options.find(o => o.text === subset.text)!.id;
        expect(partial.questions.find((q: Scenario) => q.id === archive.id).selected_option_ids).toEqual([checkedId]);
        await card('Certified Kubernetes Administrator').getByRole('link', { name: 'Resume course' }).click();
        await expect(page).toHaveURL(u => u.searchParams.get('course') === 'cka' && !u.hash.startsWith('#enrollments'));
        await coachApp.restartApp();
        await page.goto(url + '/#certifications');
        await card(pilot).getByRole('link', { name: 'Resume course' }).click();
        await expect(page).toHaveURL(bookmark(attempt.id));
        expect(await read(path)).toMatchObject({ questions: partial.questions, revision: partial.revision, deadline_at: attempt.deadline_at });
        await expect(check(archive, subset.text)).toBeChecked();
        await expect(page.locator('input[type=checkbox]:checked')).toHaveCount(1);
        await expect(page.locator('time')).toHaveAttribute('datetime', attempt.deadline_at);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

        // Leave Archive incomplete. Give Ferry its complete supported set plus one unsupported claim.
        const ferry = items.find(item => item.item_id === 'ferry-claims')!;
        const ferryClaims = reviewedScenario(ferry.item_id);
        const extra = ferryClaims.find(claim => !claim.supported)!;
        for (const claim of ferryClaims.filter(claim => claim.supported || claim === extra)) await check(ferry, claim.text).check();
        const submission = mutation(page, path + '/submit', 'POST');
        await button('Submit practice').click();
        const missed = await submission;
        await expect(page.getByRole('heading', { name: '0 / 2', exact: true })).toBeVisible();
        expect(missed).toMatchObject({ id: attempt.id, status: 'submitted', score: 0, total: 2 });
        for (const q of items) {
          const review: Checked = missed.review.find((r: Checked) => r.item_id === q.id);
          expect(review.correct).toBe(false);
          for (const claim of reviewedScenario(q.item_id)) {
            const selected = q.id === archive.id ? claim.text === subset.text : claim.supported || claim.text === extra.text;
            const optionId = q.options.find(o => o.text === claim.text)!.id;
            expect(review.option_feedback.find(f => f.option_id === optionId)).toMatchObject({
              selected, supported: claim.supported, explanation: claim.explanation,
            });
            if (selected !== claim.supported) {
              await expect(group(q)).toContainText(claim.supported ? 'Missed supported claim' : 'Extra selection');
              await expect(group(q)).toContainText(claim.explanation);
            }
          }
        }

        // An empty second scenario must not cancel the point earned on the first.
        const results = [oldResult, missed];
        for (const includeFerry of [false, true]) {
          await link('Course overview').click();
          const retry = await start();
          expect(results.map(record => record.id)).not.toContain(retry.id);
          for (const q of retry.questions as Scenario[]) {
            if (!includeFerry && q.item_id === 'ferry-claims') continue;
            for (const claim of reviewedScenario(q.item_id).filter(claim => claim.supported)) await check(q, claim.text).check();
          }
          const submitted = mutation(page, attempts + '/' + retry.id + '/submit', 'POST');
          await button('Submit practice').click();
          const gradedRetry = await submitted;
          const expectedScore = includeFerry ? 2 : 1;
          expect(gradedRetry).toMatchObject({ score: expectedScore, total: 2, status: 'submitted' });
          expect(gradedRetry.review.filter((r: Checked) => r.correct)).toHaveLength(expectedScore);
          await expect(page.getByRole('heading', { name: expectedScore + ' / 2', exact: true })).toBeVisible();
          results.push(gradedRetry);
        }
        await coachApp.restartApp();
        for (const record of results) {
          await page.goto(bookmark(record.id));
          await expect(page.getByRole('heading', { name: record.score + ' / ' + record.total, exact: true })).toBeVisible();
          const { server_now, ...frozen } = record;
          expect(await read(attempts + '/' + record.id)).toMatchObject(frozen);
        }
        await page.goto(bookmark(oldDraft.id));
        await expect(page.getByRole('radio', { name: first.options[0].text, exact: true })).toBeChecked();
        expect(await read(attempts + '/' + oldDraft.id)).toMatchObject({ pack_revision: 1, status: 'in_progress',
          deadline_at: oldDraft.deadline_at, revision: oldDraft.revision, questions: oldDraft.questions });
      });
  });
}
