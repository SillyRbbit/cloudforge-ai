import { readFileSync } from 'node:fs';
import { devices, type Page } from '@playwright/test';
import { test, expect } from './coach-fixture';
import { button, checkNoOverflow, enter, link, otherOwner, rehearse, reminder, saveResponse, startRehearsal } from './foundry-fixture';
import { account, seedPolicyRepair } from './learner-fixture';
import { learnerState } from './learner-database';

const truth: Record<string, boolean> = { 'copper-labels': false, 'map-folders': true, 'linen-rolls': true, 'tile-crates': false,
  'beacon-cards': true, 'amber-trays': false, 'reed-bundles': true, 'slate-bins': false };
type Item = { id: string; passage: string; claim: string; mistake: string; explanation: string };
const items: Item[] = [1, 2].flatMap(v => JSON.parse(readFileSync('services/api/cloudforge/fresh_claim_fixtures/v' + v + '.json', 'utf8')));
type Source = { url: string; path: string; id: string; revision: number; fresh: string; quiz: string; prior: unknown; item: string };
type Row = { id: string; scheduled_date: string; kind: string; available: boolean };
const dashboard = '/dashboard/scheduled-reviews';
function shift(date: string, days: number) {
  return new Date(Date.parse(date + 'T12:00:00Z') + days * 86400_000).toISOString().slice(0, 10);
}
const answer = (page: Page, yes: boolean) => page.getByRole('radio', { name: yes ? 'Yes, the passage supports the claim' : 'No, the passage does not support the claim', exact: true });

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' delayed claim review', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    for (const mistake of ['extra_unsupported', 'missed_supported'] as const) {
      test(mistake + ' schedules a correction, starts on request, and preserves independent and repeat outcomes on restart',
        { tag: '@restart-web' }, async ({ page, browser, coachApp }) => {
          test.setTimeout(120_000);
          const { url, databasePath } = coachApp;
          const { api, enrollment, pagePath, read, save, originalGrades } = await enter(page, coachApp);
          const secondOwner = coachApp.seedSecondOwner();
          const { offer: cka } = await seedPolicyRepair(page, url, false);
          const today = shift(cka.suggested_date, -3), suggested = shift(today, 3);
          const otherDate = shift(today, 1);
          const ckaReviewPath = '/coach/followups/' + cka.id;
          const heldReview = await save('post', ckaReviewPath, { command: 'accept', scheduled_date: today, revision: cka.revision });
          const scopedPlan = enrollment + '/study-plan';
          const lessonDates = await save('put', scopedPlan, { lesson_id: 'group-01', scheduled_date: otherDate, revision: 0 });
          const beforePlan = await read('/study-plan');
          const lab = await startRehearsal(page, api, pagePath);
          const labPath = api + '/' + lab.id;
          rehearse(coachApp, lab.id, 'responses-unsupported');
          const labGrade = await save('post', labPath + '/review', { supported_answer: 'grounded', missing_answer: 'unsupported' });
          const linked = await save('post', labPath + '/answers/restock/practice', { expected_resume_id: null });
          const quizzes = enrollment + '/attempts';
          let quizId = linked.practice_attempt_id;
          const sources: Source[] = [];
          const exposures = new Map<string, number>();
          const see = (id: string) => exposures.set(id, (exposures.get(id) ?? 0) + 1);
          for (let i = 0; i < 6; i++) {
            const quiz = quizzes + '/' + quizId, practice = await read(quiz);
            let rev = practice.revision;
            for (const q of practice.questions) {
              rev = (await save('put', quiz + '/responses/' + q.id,
                { option_ids: mistake === 'extra_unsupported' ? q.options.map((o: {id: string}) => o.id) : [], revision: rev })).revision;
            }
            const graded = await save('post', quiz + '/submit', { revision: rev });
            const coach = quiz + '/claim-practice-coach', finding = await read(coach);
            expect(finding.outcome).toBe(mistake);
            const part = '/claims/' + finding.finding.question_id + '/' + finding.finding.option_id + '/fresh-practice';
            const fresh = coach + part;
            const assigned = await save('post', fresh, {});
            const freshUrl = url + '/#' + quiz.slice(1) + '/coach' + part;
            const review = fresh + '/delayed-review';
            see(assigned.item.id);
            const eligible = () => page.request.get(url + '/api/v1' + review);
            expect((await eligible()).status()).toBe(404);
            if (i === 0) {
              await save('post', fresh + '/checks', { answer: truth[assigned.item.id], expected_checks: 0 });
              expect((await eligible()).status()).toBe(404);
            } else {
              await save('post', fresh + '/checks', { answer: !truth[assigned.item.id], expected_checks: 0 });
              expect((await eligible()).status()).toBe(404);
              const corrected = await save('post', fresh + '/checks', { answer: truth[assigned.item.id], expected_checks: 1 });
              expect(corrected.checks[1].outcome).toBe('correction');
              const beforeOffer = learnerState(databasePath), offer = await read(review);
              expect(offer).toMatchObject({ status: 'offered', source_practice_id: assigned.practice_id,
                source_check_number: 2, suggested_date: suggested, practice: { practice_id: null, item: null, checks: [] } });
              expect(learnerState(databasePath)).toBe(beforeOffer);
              sources.push({ url: freshUrl, path: review, id: offer.id, revision: offer.revision, fresh, quiz, prior: graded.review, item: assigned.item.id });
            }
            if (i < 5) quizId = (await save('post', coach + '/retry', { expected_resume_id: null })).retry_attempt_id;
            else quizId = (await save('post', quizzes, { lesson_id: 'supported-claims' }, { 'Idempotency-Key': crypto.randomUUID() })).id;
          }
          const retryPath = quizzes + '/' + quizId, retry = await read(retryPath);
          const unanswered = retry.questions[0];
          const draft = await save('put', retryPath + '/responses/' + unanswered.id, { revision: retry.revision, option_ids: [unanswered.options[0].id] });
          const [first, second, third, skipped, calendar] = sources;
          const offerRegion = page.getByRole('region', { name: 'Three-day claim review' });
          async function fromCorrection(source: Source) {
            await page.goto(source.url + '/checks/2');
            await expect(offerRegion).toBeVisible();
          }
          async function schedule(source: Source, label: string, date?: string) {
            await fromCorrection(source);
            let panel = offerRegion;
            if (label === 'Save new date') {
              await offerRegion.getByRole('link', { name: 'Open delayed claim review' }).click();
              panel = page.getByRole('region', { name: 'Delayed claim review', exact: true });
            }
            if (date) await panel.getByLabel('Review date').fill(date);
            const saved = saveResponse(page, source.path + '/schedule');
            await panel.getByRole('button', { name: label, exact: true }).click();
            return saved;
          }
          const accepted = await schedule(first, 'Schedule review');
          expect(accepted).toMatchObject({ id: first.id, status: 'scheduled', scheduled_date: suggested, available: false, practice: { item: null } });
          const afterAccept = learnerState(databasePath);
          const duplicate = { command: 'accept', scheduled_date: suggested, revision: first.revision };
          const replayed = await Promise.all([save('post', first.path + '/schedule', duplicate), save('post', first.path + '/schedule', duplicate)]);
          expect(replayed.map(s => s.id)).toEqual([first.id, first.id]);
          expect(learnerState(databasePath)).toBe(afterAccept);
          await schedule(second, 'Schedule review', otherDate);
          await schedule(third, 'Schedule review', otherDate);
          await schedule(skipped, 'Skip review');
          expect((await read(skipped.path)).status).toBe('skipped');
          const futureUrl = first.url + '/delayed-review';
          await page.goto(futureUrl);
          await expect(page).toHaveURL(futureUrl);
          const csrf = (await read('/auth/session')).csrf_token;
          const premature = await page.request.post(url + '/api/v1' + first.path + '/start', {data: {}, headers: {Origin: url, 'X-CSRF-Token': csrf}});
          expect(premature.status()).toBe(409);
          expect((await read(first.path)).practice.item).toBeNull();
          const beforeViews = learnerState(databasePath);
          const scheduled: Row[] = (await read(dashboard)).reviews;
          const ids = [heldReview.id, first.id, second.id, third.id];
          const rows = scheduled.filter(r => ids.includes(r.id));
          expect(rows).toHaveLength(4);
          expect(rows.map(r => r.id)).toEqual([...rows].sort((a,b) => a.scheduled_date.localeCompare(b.scheduled_date) || a.id.localeCompare(b.id)).map(r => r.id));
          expect(rows[0]).toMatchObject({ id: heldReview.id, available: true });
          expect(rows.at(-1)).toMatchObject({ id: first.id, available: false });
          expect(scheduled.find(r => r.id === skipped.id)).toBeUndefined();
          const dashboardLinks = rows.filter(r => r.kind === 'ai103_claim').map(r => new URL(sources.find(s => s.id === r.id)!.url + '/delayed-review').hash);
          await page.goto(url + '/?course=cka');
          const dashboardPanel = page.getByRole('region', { name: 'Coach follow-up reviews' });
          await expect(dashboardPanel.getByTestId('dashboard-followup-' + first.id)).toBeVisible();
          expect(await dashboardPanel.getByRole('article').evaluateAll(articles =>
            articles.map(article => article.getAttribute('data-testid')))).toEqual(rows.map(row => 'dashboard-followup-' + row.id));
          expect(await dashboardPanel.getByRole('link', { name: 'Open delayed claim review' }).evaluateAll(links => links.map(a => a.getAttribute('href')))).toEqual(dashboardLinks);
          await page.goto(url + '/#' + enrollment.slice(1));
          const plan = page.getByRole('region', { name: 'Course study plan' });
          await expect(plan.getByRole('link', { name: 'Open delayed claim review' })).toHaveCount(3);
          expect(await plan.getByRole('link', { name: 'Open delayed claim review' }).evaluateAll(links => links.map(a => a.getAttribute('href')))).toEqual(dashboardLinks);
          expect((await read(scopedPlan)).entries).toEqual(lessonDates.entries);
          expect((await read(scopedPlan)).claim_reviews.map((r: Row) => r.id)).toEqual(rows.filter(r => r.kind === 'ai103_claim').map(r => r.id));
          expect(learnerState(databasePath)).toBe(beforeViews);
          const immediateIds = new Set(sources.map(s => s.item));
          expect(immediateIds.size).toBe(2);
          const discovered = new Set<string>();
          for (const [i, source] of [first, second, third].entries()) {
            const rescheduled = await schedule(source, 'Save new date', today);
            expect(rescheduled).toMatchObject({ status: 'scheduled', scheduled_date: today, available: true, practice: { item: null } });
            const exact = source.url + '/delayed-review';
            const beforeOpen = learnerState(databasePath);
            await page.goto(exact);
            await expect(button(page, 'Start delayed review')).toBeVisible();
            await coachApp.restartApp();
            await page.reload();
            await expect(page).toHaveURL(exact);
            await expect(button(page, 'Start delayed review')).toBeVisible();
            expect((await read(source.path)).practice).toMatchObject({ item: null, checks: [] });
            expect(learnerState(databasePath)).toBe(beforeOpen);
            const started = saveResponse(page, source.path + '/start');
            await button(page, 'Start delayed review').click();
            const assigned = (await started).practice;
            const item = items.find(f => f.id === assigned.item.id)!;
            expect(item.mistake).toBe(mistake);
            const pool = items.filter(f => f.mistake === mistake);
            expect(exposures.get(item.id) ?? 0).toBe(Math.min(...pool.map(f => exposures.get(f.id) ?? 0)));
            const repeated = (exposures.get(item.id) ?? 0) > 0;
            expect(assigned.prior_exposure).toBe(repeated);
            expect(repeated).toBe(i === 2);
            expect(assigned.practice_id).not.toBe((await read(source.fresh)).practice_id);
            see(item.id);
            discovered.add(item.id);
            expect(assigned.item).toEqual({ id: item.id, revision: 1, passage: item.passage, claim: item.claim });
            for (const f of items) expect(JSON.stringify(assigned)).not.toContain(f.explanation);
            const beforeAgain = learnerState(databasePath);
            expect((await save('post', source.path + '/start', {})).practice).toEqual(assigned);
            await coachApp.restartApp();
            await page.reload();
            await expect(page.getByText(item.passage, { exact: true })).toBeVisible();
            expect((await read(source.path)).practice).toEqual(assigned);
            expect(learnerState(databasePath)).toBe(beforeAgain);
            const resultRegion = page.getByRole('region', { name: 'Delayed claim result' });
            const coaching = page.getByRole('region', { name: 'Recheck coaching' });
            async function openCoach(number: number, reason: string) {
              const before = learnerState(databasePath);
              await link(page, 'Coach me after my recheck').click();
              await expect(page).toHaveURL(exact + '/checks/' + number + '/coach');
              await expect(coaching).toContainText(reason);
              await expect(coaching).toContainText(item.claim);
              await expect(coaching).toContainText(item.passage);
              await expect(coaching).toContainText(item.explanation);
              await expect(page.getByRole('region', { name: 'Linked Foundry reviews' })).toContainText(reminder);
              expect(learnerState(databasePath)).toBe(before);
            }
            async function grade(yes: boolean, number: number, outcome: string) {
              await answer(page, yes).check();
              const graded = saveResponse(page, source.path + '/checks');
              await button(page, 'Check answer').click();
              await graded;
              await expect(page).toHaveURL(exact + '/checks/' + number);
              await expect(resultRegion).toContainText(item.explanation);
              const saved = await read(source.path);
              expect(saved.practice.checks).toHaveLength(number);
              expect(saved.practice.checks[number-1]).toMatchObject({ number, answer: yes, outcome, explanation: item.explanation });
              return saved;
            }
            if (i === 1) {
              const missed = await grade(!truth[item.id], 1, 'incorrect');
              expect(missed.status).toBe('needs_repair');
              await openCoach(1, truth[item.id] ? 'look for the passage detail' : 'compare the claim');
              await coachApp.restartApp();
              await page.reload();
              await expect(page).toHaveURL(exact + '/checks/1/coach');
              await expect(coaching).toContainText(item.passage);
              await expect(coaching).toContainText(item.explanation);
              await link(page, 'Reopen passage and feedback').click();
              await expect(page).toHaveURL(exact + '/checks/1');
              await expect(resultRegion).toContainText(item.explanation);
              await link(page, 'Correct my answer').click();
              const repaired = await grade(truth[item.id], 2, 'correction');
              expect(repaired.practice.checks[0]).toEqual(missed.practice.checks[0]);
              await openCoach(2, 'after an earlier miss');
              await link(page, 'Open this saved recheck result').click();
              await link(page, 'Open delayed check 1').click();
              await expect(page).toHaveURL(exact + '/checks/1');
              await openCoach(1, 'corrected it on check 2');
              await link(page, 'Open the saved correction').click();
              await expect(page).toHaveURL(exact + '/checks/2');
            } else {
              await grade(truth[item.id], 1, i === 0 ? 'first_unassisted' : 'repeat');
              await openCoach(1, i === 0 ? 'first unassisted' : 'already seen');
              const unchanged = learnerState(databasePath);
              await coaching.getByText('Full assessment options', { exact: true }).click();
              await link(page, 'Resume full assessment').click();
              await expect(page).toHaveURL(url + '/#' + retryPath.slice(1));
              await expect(page.getByRole('checkbox', { name: unanswered.options[0].text, exact: true })).toBeChecked();
              await page.goto(exact + '/checks/1/coach');
              await link(page, 'Finish recheck').click();
              await expect(page).toHaveURL(url + '/#' + enrollment.slice(1));
              expect(learnerState(databasePath)).toBe(unchanged);
              await page.goto(exact + '/checks/1');
            }
            expect((await read(source.path)).status).toBe('completed');
            const endHash = await page.url();
            for (const [name, target] of [['Open immediate miss', source.url + '/checks/1'],
              ['Open immediate correction', source.url + '/checks/2'], ['Open original scored claim', source.url.replace('/fresh-practice', '')]]) {
              await link(page, name).click();
              await expect(page).toHaveURL(target);
              await page.goto(endHash);
            }
            expect((await read(source.quiz)).review).toEqual(source.prior);
          }
          expect(discovered.size).toBeGreaterThanOrEqual(2);
          expect((await read(dashboard)).reviews.map((r: Row) => r.id)).toEqual([heldReview.id]);
          expect((await read(scopedPlan)).entries).toEqual(lessonDates.entries);
          expect(await read('/study-plan')).toEqual(beforePlan);
          expect(await read(ckaReviewPath)).toEqual(heldReview);
          expect(await read(labPath)).toEqual(labGrade);
          expect((await read(retryPath))).toMatchObject({ id: draft.id, deadline_at: draft.deadline_at, questions: draft.questions, revision: draft.revision });
          await originalGrades();
          const reverse = page.getByRole('region', { name: 'Linked Foundry reviews' });
          await expect(reverse).toContainText(reminder);
          await checkNoOverflow(page);
          const other = await browser.newContext();
          try {
            const foreign = await other.newPage(); await otherOwner(foreign, url, secondOwner);
            const token = (await account(foreign, url).read('/auth/session')).csrf_token;
            const opts = (data: object) => ({data, headers:{ Origin:url,'X-CSRF-Token':token }});
            const root = url + '/api/v1' + first.path;
            for (const response of [await foreign.request.get(root), await foreign.request.post(root + '/schedule', opts({command:'skip',revision:first.revision})),
              await foreign.request.post(root + '/start', opts({})), await foreign.request.post(root + '/checks', opts({answer:false,expected_checks:0}))]) {
              expect(response.status(), await response.text()).toBe(404);
              expect(await response.text()).not.toContain(first.id);
            }
            expect((await account(foreign,url).read(dashboard)).reviews).toEqual([]);
          } finally { await other.close(); }

          // Let an unmodified default appointment mature on the isolated service clock.
          await schedule(calendar, 'Schedule review');
          const calendarUrl = calendar.url + '/delayed-review';
          await coachApp.restart(3);
          await page.goto(calendarUrl);
          await page.getByLabel('Email', { exact: true }).fill('coach@cloudforge.test');
          await page.getByLabel('Password', { exact: true }).fill('Local-coach-fixture-only!');
          await button(page, 'Sign in').click();
          await expect(page).toHaveURL(calendarUrl);
          await expect(button(page, 'Start delayed review')).toBeVisible();
          expect(await read(calendar.path)).toMatchObject({ id: calendar.id, scheduled_date: suggested, available: true, practice: {item: null,checks:[]} });
          const reserved = learnerState(databasePath);
          await coachApp.restartApp();
          await page.reload();
          await expect(button(page, 'Start delayed review')).toBeVisible();
          expect(learnerState(databasePath)).toBe(reserved);
          const started = saveResponse(page, calendar.path + '/start');
          await button(page, 'Start delayed review').click();
          const item = (await started).practice.item;
          await answer(page, truth[item.id]).check();
          await button(page, 'Check answer').click();
          await link(page, 'Coach me after my recheck').click();
          const coachUrl = calendarUrl + '/checks/1/coach';
          await expect(page).toHaveURL(coachUrl);
          const beforeOptions = learnerState(databasePath);
          await page.getByText('Full assessment options', { exact: true }).click();
          await expect(button(page, 'Start full assessment retry')).toBeVisible();
          expect(learnerState(databasePath)).toBe(beforeOptions);
          const newRetry = saveResponse(page, calendar.quiz + '/claim-practice-coach/retry');
          await button(page, 'Start full assessment retry').click();
          const newId = (await newRetry).retry_attempt_id;
          await expect(page).toHaveURL(url + '/#' + quizzes.slice(1) + '/' + newId);
          const attempt = await read(quizzes + '/' + newId);
          expect(attempt.claim_retry_of).toBe(calendar.quiz.split('/').at(-1));
          await coachApp.restartApp();
          await page.goto(coachUrl);
          await page.getByText('Full assessment options', { exact: true }).click();
          await link(page, 'Resume retry').click();
          await expect(page).toHaveURL(url + '/#' + quizzes.slice(1) + '/' + newId);
          expect((await read(quizzes + '/' + newId)).deadline_at).toBe(attempt.deadline_at);
        });
    }
  });
}
