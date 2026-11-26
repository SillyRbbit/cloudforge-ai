import { devices } from '@playwright/test';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { expect, test } from './coach-fixture';
import { account } from './learner-fixture';
import { button, checkNoOverflow, enter, friday, link, otherOwner, rehearse, reminder, saveResponse, startRehearsal } from './foundry-fixture';
import { learnerState } from './learner-database';

type Fixture = {id: string; passage: string; claim: string; revision: number; mistake: string; explanation: string};
type Question = {id: string; options: {id: string}[]};
type Check = {number: number; answer: boolean; correct: boolean; outcome: string; explanation: string};
const fixtures: Fixture[] = JSON.parse(readFileSync('services/api/cloudforge/fresh_claim_fixtures/v1.json', 'utf8'));
// Independently derived from the passages before looking at the grading fixture.
const truth: Record<string, boolean> = { 'copper-labels': false, 'map-folders': true, 'linen-rolls': true, 'tile-crates': false };
const answerLabel = (value: boolean) => value ? 'Yes, the passage supports the claim' : 'No, the passage does not support the claim';

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' fresh claim transfer', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    for (const mistake of ['extra_unsupported', 'missed_supported'] as const) {
      test(mistake + ' keeps exposure, correction and the exact source separate from a timed quiz retry', { tag: '@restart-web' },
        async ({ page, browser, coachApp }) => {
          test.setTimeout(100_000);
          const { url, databasePath } = coachApp;
          const { api, enrollment, pagePath, read, save, originalGrades } = await enter(page, coachApp);
          const secondary = coachApp.seedSecondOwner();
          const lab = await startRehearsal(page, api, pagePath);
          const labApi = api + '/' + lab.id;
          rehearse(coachApp, lab.id, 'responses-unsupported');
          const labResult = await save('post', labApi + '/review', { supported_answer: 'grounded', missing_answer: 'unsupported' });
          expect(labResult.answers[1].answer).toBe(friday);
          const source = await save('post', labApi + '/answers/restock/practice', { expected_resume_id: null });
          const quizzes = enrollment + '/attempts';
          let quizId = source.practice_attempt_id as string;
          const unrelated = await save('post', quizzes, { lesson_id: 'check-vision' }, { 'Idempotency-Key': crypto.randomUUID() });
          const seen = new Set<string>();
          let original: { path: string; url: string; checks: Check[]; freshId: string; quiz: string; result: unknown } | undefined;
          for (let assignment = 0; assignment < 3; assignment++) {
            const quizPath = quizzes + '/' + quizId, quizUrl = url + '/#' + quizPath.slice(1);
            const quiz = await read(quizPath);
            let revision = quiz.revision;
            for (const q of quiz.questions as Question[]) {
              revision = (await save('put', quizPath + '/responses/' + q.id, { revision,
                option_ids: mistake === 'extra_unsupported' ? q.options.map(o => o.id) : [],
              })).revision;
            }
            const scored = await save('post', quizPath + '/submit', { revision });
            expect(scored).toMatchObject({ status: 'submitted', score: 0, total: 2 });
            const coachPath = quizPath + '/claim-practice-coach';
            const coach = await read(coachPath);
            expect(coach.outcome).toBe(mistake);
            const finding = '/claims/' + coach.finding.question_id + '/' + coach.finding.option_id;
            const exactSource = quizUrl + '/coach' + finding;
            const path = coachPath + finding + '/fresh-practice';
            const freshUrl = exactSource + '/fresh-practice';
            // Keep a full retry open with actual saved choices and deadline throughout this fresh check.
            const retry = await save('post', coachPath + '/retry', { expected_resume_id: null });
            const retryPath = quizzes + '/' + retry.retry_attempt_id;
            const open = await read(retryPath), first = open.questions[0];
            const partial = await save('put', retryPath + '/responses/' + first.id,
              { revision: open.revision, option_ids: [first.options[0].id] });
            const before = learnerState(databasePath);
            await page.goto(exactSource);
            const offer = await read(path);
            expect(offer).toMatchObject({ practice_id: null, item: null, checks: [] });
            for (const f of fixtures) {
              expect(JSON.stringify(offer)).not.toContain(f.claim);
              expect(JSON.stringify(offer)).not.toContain(f.explanation);
            }
            await expect(button(page, 'Try one fresh claim')).toBeVisible();
            expect(learnerState(databasePath)).toBe(before);
            const accepted = saveResponse(page, path);
            await button(page, 'Try one fresh claim').click();
            const assigned = await accepted;
            await expect(page).toHaveURL(freshUrl);
            const practice = page.getByRole('region', { name: 'Fresh claim practice', exact: true });
            const item = assigned.item;
            const fixture = fixtures.find(f => f.id === item.id)!;
            expect(fixture.mistake).toBe(mistake);
            const rank = (id: string) => createHash('sha256').update(quizId + ':' + id).digest('hex');
            const expected = fixtures.filter(f => f.mistake === mistake).sort((a, b) =>
              Number(seen.has(a.id)) - Number(seen.has(b.id)) || rank(a.id).localeCompare(rank(b.id)) || a.id.localeCompare(b.id));
            expect(item.id).toBe(expected[0].id);
            expect(item).toEqual({id: fixture.id, revision: fixture.revision, passage: fixture.passage, claim: fixture.claim});
            expect(!!assigned.prior_exposure).toBe(assignment === 2);
            expect(seen.has(fixture.id)).toBe(assignment === 2);
            seen.add(fixture.id);
            const beforeChecks = learnerState(databasePath);
            const duplicates = await Promise.all([save('post', path, {}), save('post', path, {})]);
            expect(duplicates).toEqual([assigned, assigned]);
            expect(learnerState(databasePath)).toBe(beforeChecks);
            await expect(practice).toContainText(fixture.passage);
            await expect(practice).toContainText(fixture.claim);
            for (const known of fixtures) {
              expect(JSON.stringify(assigned)).not.toContain(known.explanation);
              await expect(practice).not.toContainText(known.explanation);
            }
            expect(assigned).toMatchObject({ checks: [] });
            expect(JSON.stringify(assigned)).not.toMatch(/"(supported|correct|explanation|answer_key)"\s*:/);
            await expect(page.getByRole('radio', { name: answerLabel(true), exact: true })).not.toBeChecked();
            await expect(page.getByRole('radio', { name: answerLabel(false), exact: true })).not.toBeChecked();
            if (assignment === 0) {
              await coachApp.restartApp();
              await page.reload();
              await expect(page).toHaveURL(freshUrl);
              expect(await read(path)).toEqual(assigned);
            }
            const evidence = page.getByRole('region', { name: 'Fresh claim result', exact: true });
            async function check(answer: boolean, number: number, outcome: string) {
              await page.getByRole('radio', { name: answerLabel(answer), exact: true }).check();
              const done = saveResponse(page, path + '/checks');
              await button(page, 'Check answer').click();
              await done;
              await expect(page).toHaveURL(freshUrl + '/checks/' + number);
              const checks: Check[] = (await read(path)).checks;
              expect(checks).toHaveLength(number);
              expect(checks[number - 1]).toMatchObject({ number, answer, correct: answer === truth[item.id], outcome, explanation: fixture.explanation });
              await expect(evidence).toContainText(fixture.explanation);
              return checks;
            }
            if (assignment === 0) {
              const missed = await check(!truth[item.id], 1, 'incorrect');
              await expect(evidence).toContainText('Incorrect answer');
              await link(page, 'Correct my answer').click();
              await expect(page).toHaveURL(freshUrl);
              const checks = await check(truth[item.id], 2, 'correction');
              expect(checks[0]).toEqual(missed[0]);
              const corrected = learnerState(databasePath);
              const replayed = await save('post', path + '/checks', { answer: !truth[item.id], expected_checks: 0 });
              expect(replayed.checks).toEqual(checks);
              expect(learnerState(databasePath)).toBe(corrected);
              await expect(evidence).toContainText('Corrected answer');
              original = { path, url: freshUrl, checks, freshId: assigned.practice_id, quiz: quizPath, result: scored.review };
              await coachApp.restartApp();
              await page.reload();
              await expect(evidence).toContainText(fixture.explanation);
              await link(page, 'Open check 1').click();
              await expect(page).toHaveURL(freshUrl + '/checks/1');
              await expect(evidence).toContainText('Incorrect answer');
              await link(page, 'Open check 2').click();
              await expect(page).toHaveURL(freshUrl + '/checks/2');
            } else {
              await check(truth[item.id], 1, assignment === 1 ? 'first_unassisted' : 'repeat');
              await expect(evidence).toContainText(assignment === 1 ? 'Correct first unassisted answer' : 'Correct on repeat practice');
            }
            await expect(link(page, 'Open original scored claim')).toHaveAttribute('href', new URL(exactSource).hash);
            await expect(page.getByRole('region', { name: 'Linked Foundry reviews' })).toContainText(reminder);
            expect(await read(retryPath)).toMatchObject({ id: partial.id, revision: partial.revision,
              deadline_at: partial.deadline_at, questions: partial.questions, status: 'in_progress' });
            expect((await read(quizPath)).review).toEqual(scored.review);
            expect((await read(quizzes + '/' + unrelated.id)).deadline_at).toBe(unrelated.deadline_at);
            quizId = retry.retry_attempt_id;
          }
          expect(seen.size).toBe(2);
          expect(await read(labApi)).toEqual(labResult);
          await originalGrades();
          await checkNoOverflow(page);
          rehearse(coachApp, lab.id, 'cleanup-verified');
          await coachApp.restartApp();
          await page.goto(original!.url + '/checks/2');
          await expect(page.getByRole('region', { name: 'Fresh claim result' })).toContainText('Corrected answer');
          const sources = page.getByRole('region', { name: 'Linked Foundry reviews' });
          await expect(sources).toContainText('Cleanup verified');
          await expect(sources).not.toContainText(reminder);
          expect(await read(original!.path)).toMatchObject({ practice_id: original!.freshId, checks: original!.checks });
          expect((await read(original!.quiz)).review).toEqual(original!.result);

          const context = await browser.newContext();
          try {
            const foreign = await context.newPage();
            await otherOwner(foreign, url, secondary);
            const { csrf_token } = await account(foreign, url).read('/auth/session');
            const origin = url + '/api/v1' + original!.path;
            const pre = learnerState(databasePath);
            for (const response of [await foreign.request.get(origin), await foreign.request.post(origin, {
              data: {}, headers: { Origin: url, 'X-CSRF-Token': csrf_token },
            }), await foreign.request.post(origin + '/checks', {
              data: { answer: true, expected_checks: 2 }, headers: { Origin: url, 'X-CSRF-Token': csrf_token },
            })]) {
              expect(response.status()).toBe(404);
              expect(await response.text()).not.toContain(original!.freshId);
            }
            expect(learnerState(databasePath)).toBe(pre);
          } finally { await context.close(); }
        });
    }
  });
}
