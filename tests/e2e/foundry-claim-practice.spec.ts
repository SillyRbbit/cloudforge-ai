import { devices, type Page } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { button, checkNoOverflow, enter, link, otherOwner, rehearse, saveResponse, startRehearsal } from './foundry-fixture';
import { account } from './learner-fixture';
import { learnerState } from './learner-database';

type Question = { id: string; item_id: string; prompt: string; options: {id: string; text: string}[]; selected_option_ids: string[] };
const room = 'The reading room opens at 10:00 on Saturdays.';
const supported = [room, 'Visitors must ask at the desk before handling a map folder.',
  'A bicycle travels free when space is available.', 'Tickets can be bought at the pier kiosk.',
  'The last return time is printed on the ticket.'];
const reminder = 'Delete the Azure resources you created for this lab to avoid ongoing charges.';
const friday = 'The Alder depot will restock on Friday.';
const sourceRegion = (page: Page) => page.getByRole('region', { name: 'Practice the claim I flagged' });
const reverseRegion = (page: Page) => page.getByRole('region', { name: 'Linked Foundry reviews' });
const gradeFeedback = (page: Page, score: string) => page.getByRole('heading', {name: score, exact: true});

async function post(page: Page, url: string, path: string, data: object) {
  const session = await account(page, url).read('/auth/session');
  return page.request.post(url + '/api/v1' + path, { data, headers: { Origin: url, 'X-CSRF-Token': session.csrf_token } });
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' practice a flagged Foundry claim', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    for (const both of [false, true]) {
      test((both ? 'chooses between two flags and resumes partially answered practice' : 'explicitly starts practice from a single flagged response') +
        ' and reopens exact evidence after restart', { tag: '@restart-web' }, async ({ page, browser, coachApp }) => {
          test.setTimeout(100_000);
          const { url, databasePath } = coachApp;
          const local = await enter(page, coachApp);
          const { api, pagePath, save, read, enrollment } = local;
          const other = coachApp.seedSecondOwner();
          const lab = await startRehearsal(page, api, pagePath);
          const labPath = api + '/' + lab.id, labUrl = pagePath + '/' + lab.id;
          const practicePath = (question: string) => labPath + '/answers/' + question + '/practice';
          const claimUrl = (question: string) => labUrl + '/claims/' + question;
          const quizzes = enrollment + '/attempts';
          const quizUrl = (id: string) => url + '/#' + quizzes.slice(1) + '/' + id;
          rehearse(coachApp, lab.id, 'responses-unsupported');
          await button(page, 'Refresh evidence').click();
          await page.getByLabel('Supported-question response').selectOption(both ? 'unsupported' : 'grounded');
          await page.getByLabel('Missing-detail response').selectOption('unsupported');
          const reviewed = saveResponse(page, labPath + '/review');
          await button(page, 'Submit response review').click();
          const source = await reviewed;
          expect(source).toMatchObject({ status: 'failed', mode: 'rehearsal', cleanup_state: 'pending',
            answers: [expect.objectContaining({ question_id: 'count' }), expect.objectContaining({ question_id: 'restock', answer: friday })] });
          if (!both) expect((await page.request.get(url + '/api/v1' + practicePath('count'))).status()).toBe(404);

          const unrelated = await save('post', quizzes, { lesson_id: 'check-text' }, { 'Idempotency-Key': crypto.randomUUID() });
          let partial;
          if (both) {
            const opened = await save('post', quizzes, { lesson_id: 'supported-claims' }, { 'Idempotency-Key': crypto.randomUUID() });
            const q: Question = opened.questions.find((item: Question) => item.item_id === 'archive-claims');
            const first = q.options.find(option => option.text === room)!;
            partial = await save('put', quizzes + '/' + opened.id + '/responses/' + q.id,
              { option_ids: [first.id], revision: opened.revision });
            await page.reload();
          }
          const beforeOffer = learnerState(databasePath);
          const offer = sourceRegion(page);
          await expect(offer).toBeVisible();
          if (both) {
            const choose = offer.getByRole('combobox', { name: 'Flagged response' });
            await expect(choose).toHaveValue('');
            await choose.selectOption('count');
            await expect(offer).toContainText(source.answers[0].answer);
            await choose.selectOption('restock');
          }
          await expect(offer).toContainText(friday);
          const preview = await read(practicePath('restock'));
          expect(preview).toMatchObject({ lesson_id: 'supported-claims', practice_attempt_id: null,
            resume_candidate_id: partial?.id ?? null, resume_candidate_deadline_at: partial?.deadline_at ?? null,
            source: { foundry_attempt_id: lab.id, question_id: 'restock', response_id: source.answers[1].response_id,
              document: source.document, answer: friday, decision: 'unsupported', cleanup_state: 'pending' } });
          expect(learnerState(databasePath)).toBe(beforeOffer);
          const accepted = saveResponse(page, practicePath('restock'));
          await offer.getByRole('button', { name: 'Start or resume claim practice' }).click();
          const handoff = await accepted;
          const id = handoff.practice_attempt_id, attemptPath = quizzes + '/' + id;
          await expect(page).toHaveURL(quizUrl(id));
          if (partial) {
            expect(id).toBe(partial.id);
            expect(handoff.deadline_at).toBe(partial.deadline_at);
            expect(await read(attemptPath)).toMatchObject({ questions: partial.questions, revision: partial.revision });
            await expect(page.getByRole('checkbox', { name: room, exact: true })).toBeChecked();
          }
          const stable = learnerState(databasePath);
          const acceptAgain = () => save('post', practicePath('restock'), { expected_resume_id: preview.resume_candidate_id });
          const duplicates = await Promise.all([acceptAgain(), acceptAgain()]);
          expect(duplicates.map(r => r.practice_attempt_id)).toEqual([id, id]);
          expect(learnerState(databasePath)).toBe(stable);

          if (both) {
            await page.goto(claimUrl('count'));
            await expect(sourceRegion(page)).toContainText(source.answers[0].answer);
            const count = saveResponse(page, practicePath('count'));
            await sourceRegion(page).getByRole('button', { name: 'Start or resume claim practice' }).click();
            expect((await count).practice_attempt_id).toBe(id);
            await expect(page).toHaveURL(quizUrl(id));
          }
          const reverse = reverseRegion(page);
          await expect(reverse).toContainText(friday);
          await expect(reverse).toContainText(/cleanup pending/i);
          await expect(reverse).toContainText(reminder);
          const exact = reverse.getByRole('link', { name: 'Open reviewed response' }).filter({ visible: true });
          await expect(exact).toHaveCount(both ? 2 : 1);
          await expect(reverse.locator('a[href="' + new URL(claimUrl('restock')).hash + '"]')).toBeVisible();
          await expect(reverse.locator('a[href="' + new URL(labUrl + '/cleanup').hash + '"]').first()).toBeVisible();
          const savedChoice = partial ? supported[1] : room;
          await page.getByRole('checkbox', { name: savedChoice, exact: true }).check();
          await button(page, 'Save answers').click();
          await expect(page.getByRole('status')).toHaveText('Answers saved to your account.');
          const observed = await read(attemptPath);
          expect(observed.review).toBeNull();
          expect(JSON.stringify(observed)).not.toMatch(/"correct_option_ids?"|"option_explanations"|"private_grading_sha256"/);
          await coachApp.restartApp();
          await page.reload();
          await expect(page).toHaveURL(quizUrl(id));
          expect(await read(attemptPath)).toMatchObject({ id, deadline_at: observed.deadline_at, questions: observed.questions });
          await expect(page.getByRole('checkbox', { name: savedChoice, exact: true })).toBeChecked();
          for (const label of supported) await page.getByRole('checkbox', { name: label, exact: true }).check();
          const closed = saveResponse(page, attemptPath + '/submit');
          await button(page, 'Submit practice').click();
          const score = await closed;
          expect(score).toMatchObject({ id, status: 'submitted', score: 2, total: 2 });
          await expect(gradeFeedback(page, '2 / 2')).toBeVisible();
          await expect(reverse).toContainText(/cleanup pending/i);
          await reverse.locator('a[href="' + new URL(claimUrl('restock')).hash + '"]').click();
          await expect(page).toHaveURL(claimUrl('restock'));
          await expect(sourceRegion(page)).toContainText(friday);
          await expect(sourceRegion(page)).toContainText('Score 2 / 2');
          await sourceRegion(page).getByRole('link', { name: 'Open linked practice result' }).click();
          await expect(page).toHaveURL(quizUrl(id));
          expect(await read(labPath)).toEqual(source);
          const laterQuiz = await save('post', quizzes, { lesson_id: 'supported-claims' }, { 'Idempotency-Key': crypto.randomUUID() });
          expect(laterQuiz.id).not.toBe(id);
          const laterScore = await save('post', quizzes + '/' + laterQuiz.id + '/submit', { revision: laterQuiz.revision });
          expect(laterScore).toMatchObject({ score: 0, total: 2, foundry_claim_sources: [] });
          rehearse(coachApp, lab.id, 'cleanup-verified');
          await page.goto(pagePath);
          const laterLab = await startRehearsal(page, api, pagePath);
          expect(laterLab.id).not.toBe(lab.id);
          rehearse(coachApp, laterLab.id, 'responses');
          await save('post', api + '/' + laterLab.id + '/review', { supported_answer: 'grounded', missing_answer: 'unknown' });
          await coachApp.restartApp();
          await page.goto(quizUrl(id));
          await expect(gradeFeedback(page, '2 / 2')).toBeVisible();
          await expect(reverse).toContainText('Cleanup verified');
          await expect(reverse).not.toContainText(reminder);
          await expect(reverse).toContainText(friday);
          expect((await read(attemptPath)).review).toEqual(score.review);
          expect(await acceptAgain()).toMatchObject({ practice_attempt_id: id, practice_status: 'submitted',
            source: { foundry_attempt_id: lab.id, response_id: source.answers[1].response_id, cleanup_state: 'verified' } });
          expect((await read(labPath)).review).toEqual(source.review);
          expect((await read(quizzes + '/' + unrelated.id)).deadline_at).toBe(unrelated.deadline_at);
          await local.originalGrades();
          await checkNoOverflow(page);

          const context = await browser.newContext();
          try {
            const foreign = await context.newPage();
            await otherOwner(foreign, url, other);
            for (const response of [await foreign.request.get(url + '/api/v1' + practicePath('restock')),
              await post(foreign, url, practicePath('restock'), { expected_resume_id: id }),
              await foreign.request.get(url + '/api/v1' + attemptPath)]) {
              expect(response.status()).toBe(404);
              expect(await response.text()).not.toContain(friday);
            }
          } finally {
            await context.close();
          }
        });
    }
  });
}
