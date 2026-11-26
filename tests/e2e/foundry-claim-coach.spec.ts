import { devices } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { button, checkNoOverflow, enter, friday, link, otherOwner, rehearse, reminder, saveResponse, startRehearsal, supported } from './foundry-fixture';
import { account } from './learner-fixture';
import { learnerState } from './learner-database';

type Option = { id: string; text: string };
type Scenario = { id: string; item_id: string; source_passage: string; options: Option[] };
type Review = { item_id: string; option_feedback: { option_id: string; explanation: string }[] };
type Case = 'extra-only' | 'missed-only' | 'mixed' | 'perfect';

function selects(scenario: number, text: string, variant: Case) {
  if (variant === 'extra-only') return true;
  if (variant === 'missed-only') return scenario === 1 && supported.includes(text);
  if (variant === 'mixed') return scenario === 1;
  return supported.includes(text);
}

function expectedFinding(questions: Scenario[], variant: Case) {
  // Derive the candidate from the learner's frozen order and the independently reviewed supported sets.
  const options = questions.flatMap((question, index) => question.options.map(option => ({
    question, option, chosen: selects(index, option.text, variant), supported: supported.includes(option.text),
  })));
  return options.find(o => o.chosen && !o.supported) ?? options.find(o => !o.chosen && o.supported);
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' coaching from a flagged-claim practice result', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    for (const variant of ['extra-only', 'missed-only', 'mixed', 'perfect'] as const) {
      test(variant + ' follows its frozen evidence across restart without changing saved work',
        { tag: '@restart-web' }, async ({ page, browser, coachApp }) => {
          test.setTimeout(90_000);
          const { url, databasePath } = coachApp;
          const { api, pagePath, read, save, enrollment, originalGrades } = await enter(page, coachApp);
          const other = coachApp.seedSecondOwner();
          const lab = await startRehearsal(page, api, pagePath);
          const labPath = api + '/' + lab.id;
          rehearse(coachApp, lab.id, 'responses-unsupported');
          const source = await save('post', labPath + '/review', { supported_answer: 'grounded', missing_answer: 'unsupported' });
          expect(source.answers[1].answer).toBe(friday);
          const handoff = await save('post', labPath + '/answers/restock/practice', { expected_resume_id: null });
          const quizzes = enrollment + '/attempts';
          const quizPath = quizzes + '/' + handoff.practice_attempt_id;
          const quizUrl = url + '/#' + quizPath.slice(1);
          const coachPath = quizPath + '/claim-practice-coach';
          const coachUrl = quizUrl + '/coach';
          const original = await read(quizPath);
          const questions: Scenario[] = original.questions;
          const finding = expectedFinding(questions, variant);
          let revision = original.revision;
          for (const [index, question] of questions.entries()) {
            const selected = question.options.filter(o => selects(index, o.text, variant));
            if (!selected.length) continue;
            revision = (await save('put', quizPath + '/responses/' + question.id, {
              revision, option_ids: selected.map(o => o.id),
            })).revision;
          }
          const submitted = await save('post', quizPath + '/submit', { revision });
          expect(submitted).toMatchObject({ score: { 'extra-only': 0, 'missed-only': 1, mixed: 0, perfect: 2 }[variant], total: 2, status: 'submitted' });
          const unrelated = await save('post', quizzes, { lesson_id: 'check-text' }, { 'Idempotency-Key': crypto.randomUUID() });
          let candidate;
          if (variant === 'mixed') {
            const active = await save('post', quizzes, { lesson_id: 'supported-claims' }, { 'Idempotency-Key': crypto.randomUUID() });
            const q = active.questions[0];
            candidate = await save('put', quizzes + '/' + active.id + '/responses/' + q.id, {
              revision: active.revision, option_ids: [q.options[0].id],
            });
          }
          const before = learnerState(databasePath);
          await page.goto(quizUrl);
          await link(page, 'Coach me from my claim-practice result').click();
          await expect(page).toHaveURL(coachUrl);
          const region = page.getByRole('region', { name: 'Claim-practice coaching' });
          const coach = await read(coachPath);
          expect(coach).toMatchObject({ attempt_id: submitted.id, score: submitted.score, total: 2,
            outcome: finding ? finding.chosen ? 'extra_unsupported' : 'missed_supported' : 'complete',
            retry_attempt_id: null });
          await expect(region).toContainText(coach.action);
          const token = (await read('/auth/session')).csrf_token;
          const headers = { Origin: url, 'X-CSRF-Token': token };
          const rejected = await page.request.post(url + '/api/v1' + coachPath + '/retry', {
            headers, data: { expected_resume_id: crypto.randomUUID() },
          });
          expect(rejected.status()).toBe(409);
          expect(learnerState(databasePath)).toBe(before);

          if (finding) {
            const row = (submitted.review as Review[]).find(q => q.item_id === finding.question.id)!;
            const feedback = row.option_feedback.find(o => o.option_id === finding.option.id)!;
            const frozen = { scenario_id: finding.question.item_id, question_id: finding.question.id, option_id: finding.option.id,
              passage: finding.question.source_passage, claim: finding.option.text, feedback: feedback.explanation };
            expect(coach.finding).toMatchObject(frozen);
            expect(coach.action).toContain(frozen.claim.replace(/[.!?]+$/, ''));
            const exact = coachUrl + '/claims/' + finding.question.id + '/' + finding.option.id;
            await region.getByRole('link', { name: 'Review this claim' }).click();
            await expect(page).toHaveURL(exact);
            const evidence = page.getByRole('region', { name: 'Saved claim evidence' });
            for (const text of [frozen.passage, frozen.claim, frozen.feedback]) await expect(evidence).toContainText(text);
            await coachApp.restartApp();
            await page.reload();
            await expect(page).toHaveURL(exact);
            await expect(page.getByRole('heading', { name: 'Review the scored claim' })).toBeFocused();
            await expect(evidence).toContainText(frozen.passage);
            await expect(evidence).toContainText(frozen.claim);
            await expect(evidence).toContainText(frozen.feedback);
            expect((await read(coachPath)).finding).toEqual(coach.finding);
            expect(learnerState(databasePath)).toBe(before);
            const accepted = saveResponse(page, coachPath + '/retry');
            await button(page, 'Start or resume retry').click();
            const retry = await accepted;
            const id = retry.retry_attempt_id;
            expect(id).toBeTruthy();
            expect(id).not.toBe(submitted.id);
            const retryPath = quizzes + '/' + id;
            const retryUrl = url + '/#' + retryPath.slice(1);
            await expect(page).toHaveURL(retryUrl);
            const opened = await read(retryPath);
            expect((await page.request.get(url + '/api/v1' + retryPath + '/claim-practice-coach')).status()).toBe(404);
            expect(opened).toMatchObject({ claim_retry_of: submitted.id, status: 'in_progress', score: null,
              foundry_claim_sources: submitted.foundry_claim_sources });
            if (candidate) {
              expect(opened).toMatchObject({ id: candidate.id, deadline_at: candidate.deadline_at, revision: candidate.revision, questions: candidate.questions });
              await expect(page.getByRole('checkbox', { name: candidate.questions[0].options[0].text, exact: true })).toBeChecked();
            }
            const postAccept = learnerState(databasePath);
            const duplicate = await save('post', coachPath + '/retry', { expected_resume_id: candidate?.id ?? null });
            expect(duplicate.retry_attempt_id).toBe(id);
            expect(learnerState(databasePath)).toBe(postAccept);
            await expect(page.getByRole('region', { name: 'Linked Foundry reviews' })).toContainText(reminder);
            await link(page, 'Open original practice result').click();
            await expect(page).toHaveURL(quizUrl);
            await page.goto(retryUrl);
            const completed = saveResponse(page, retryPath + '/submit');
            await button(page, 'Submit practice').click();
            const retryScore = await completed;
            expect(retryScore).toMatchObject({ id, claim_retry_of: submitted.id, status: 'submitted' });
            await expect(link(page, 'Open original practice result')).toBeVisible();
            await page.goto(exact);
            await expect(evidence).toContainText(frozen.feedback);
            await link(page, 'Open retry result').click();
            await expect(page).toHaveURL(retryUrl);
            rehearse(coachApp, lab.id, 'cleanup-verified');
            await coachApp.restartApp();
            await page.reload();
            const reverse = page.getByRole('region', { name: 'Linked Foundry reviews' });
            await expect(reverse).toContainText('Cleanup verified');
            await expect(reverse).not.toContainText(reminder);
            expect((await read(retryPath)).review).toEqual(retryScore.review);
            await page.goto(exact);
            await expect(evidence).toContainText(frozen.passage);
            expect((await read(coachPath)).finding).toEqual(coach.finding);
          } else {
            expect(coach.finding).toBeNull();
            await expect(region.getByRole('link', { name: 'Review this claim' })).toHaveCount(0);
            await expect(button(page, 'Start or resume retry')).toHaveCount(0);
            await coachApp.restartApp();
            await page.reload();
            await region.getByRole('link', { name: 'Finish' }).click();
            await expect(page).toHaveURL(quizUrl);
            expect(learnerState(databasePath)).toBe(before);
          }
          expect((await read(quizPath)).review).toEqual(submitted.review);
          expect((await read(labPath)).review).toEqual(source.review);
          expect((await read(quizzes + '/' + unrelated.id))).toMatchObject({ deadline_at: unrelated.deadline_at, status: 'in_progress', questions: unrelated.questions });
          await originalGrades();
          await checkNoOverflow(page);
          const context = await browser.newContext();
          try {
            const foreign = await context.newPage();
            await otherOwner(foreign, url, other);
            const forbidden = await foreign.request.get(url + '/api/v1' + coachPath);
            expect(forbidden.status()).toBe(404);
            expect(await forbidden.text()).not.toContain(submitted.id);
            const foreignSession = await account(foreign, url).read('/auth/session');
            const unauthorizedRetry = await foreign.request.post(url + '/api/v1' + coachPath + '/retry', {
              data: { expected_resume_id: null }, headers: { Origin: url, 'X-CSRF-Token': foreignSession.csrf_token },
            });
            expect(unauthorizedRetry.status()).toBe(404);
          } finally { await context.close(); }
        });
    }
  });
}
