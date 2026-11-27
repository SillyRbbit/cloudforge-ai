import { devices, type Page } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { learnerState } from './learner-database';
import { button, checkNoOverflow, enter, link, otherOwner } from './foundry-fixture';

const region = (page: Page, name: string) => page.getByRole('region', { name, exact: true });
const hash = (path: string) => '#' + path.slice(1);

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' AI-103 missed criterion', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('preserves the hinted correction, independent delayed pass and later repeat', {
      tag: '@restart-web',
    }, async ({ page, browser, coachApp }) => {
      test.setTimeout(120_000);
      const { url } = coachApp;
      const { read, save, enrollment, originalGrades } = await enter(page, coachApp);
      const quiz = (lesson_id: string) => save('post', enrollment + '/attempts', { lesson_id }, { 'Idempotency-Key': crypto.randomUUID() });
      async function createVisionFinding() {
        const attempt = await quiz('check-vision');
        const path = enrollment + '/attempts/' + attempt.id;
        const grade = await save('post', path + '/submit', { revision: attempt.revision });
        expect(grade).toMatchObject({ status: 'submitted', score: 0, total: 2 });
        const question = grade.questions.find((q: { item_id: string }) => q.item_id === 'check-vision-q01');
        expect(question).toBeTruthy();
        const finding = path + '/findings/' + question.id;
        return { path, grade, question, finding, api: finding + '/criterion-practice', href: hash(finding) + '/criterion-practice/' };
      }
      async function choose(answer: string) {
        await page.getByRole('radio', { name: answer, exact: true }).check();
        await button(page, 'Check my answer').click();
      }
      const source = await createVisionFinding();
      const overview = url + '/' + hash(enrollment);
      const open = async (href: string) => page.goto(url + '/' + href);
      const saved = region(page, 'Saved criterion result');
      const hint = page.getByRole('complementary', { name: 'Saved practice hint' });
      await open(hash(source.finding));
      await expect(region(page, 'Saved assessment finding')).toContainText(source.question.prompt);
      await link(page, 'Practice the criterion I missed').click();
      const immediate = source.href + 'immediate';
      await expect(page).toHaveURL(url + '/' + immediate);
      expect(await read(source.api)).toMatchObject({ item: null, checks: [], hint: null });
      await button(page, 'Start criterion practice').click();
      // The source box has normalized edges (.1,.2,.5,.8) on a 300 × 200 frame.
      await choose('(30, 40, 180, 200)');
      await expect(saved).toContainText('Incorrect answer');
      const first = immediate + '/checks/1';
      await expect(page).toHaveURL(url + '/' + first);
      await link(page, 'Try again').click();
      await button(page, 'Show targeted hint').click();
      await expect(hint).toContainText('Targeted hint');
      const assigned = await read(source.api);
      expect(assigned.item.revision).toBe(1);
      expect(assigned.checks[0].hint_used).toBe(false);
      await coachApp.restartApp();
      await open(immediate);
      await expect(hint).toContainText(assigned.hint);
      await expect(region(page, 'Immediate criterion practice')).toContainText(assigned.item.scenario);
      await choose('(30, 40, 150, 160)');
      const corrected = immediate + '/checks/2';
      await expect(page).toHaveURL(url + '/' + corrected);
      await expect(saved).toContainText('Correction');
      await expect(saved).toContainText(assigned.hint);
      const date = page.getByLabel('Review date', { exact: true });
      const later = await date.inputValue();
      await button(page, 'Schedule review').click();
      await expect(link(page, 'Open delayed criterion review')).toHaveAttribute('href', source.href + 'delayed');
      const today = await date.getAttribute('min');
      expect(today).toBeTruthy();
      const daysApart = (Date.parse(later) - Date.parse(today!)) / 86_400_000;
      expect(daysApart).toBe(3);
      await date.fill(today!);
      await button(page, 'Save new date').click();
      await expect(region(page, 'Three-day criterion review').locator('time')).toHaveAttribute('datetime', today!);

      // A different live assessment remains open throughout the optional practice.
      const draft = await quiz('check-text');
      const draftPath = enrollment + '/attempts/' + draft.id;
      const draftSaved = await save('put', draftPath + '/responses/' + draft.questions[0].id,
        { option_id: draft.questions[0].options[0].id, revision: draft.revision });
      await page.goto(overview);
      const reviews = region(page, 'Criterion reviews');
      await expect(reviews.getByRole('link', { name: 'Open supporting result' })).toHaveAttribute('href', corrected);
      const delayed = source.href + 'delayed';
      await expect(reviews.getByRole('link', { name: 'Open delayed criterion review' })).toHaveAttribute('href', delayed);
      const recommendation = region(page, 'Recommended activity');
      await expect(recommendation.getByRole('link', { name: 'Open supporting result' })).toHaveAttribute('href', corrected);
      const before = await read(enrollment + '/study-plan');
      await button(page, 'Defer for this session').click();
      await expect(recommendation).not.toContainText('Defer for this session');
      expect(await read(enrollment + '/study-plan')).toEqual(before);
      await coachApp.restartApp();
      await page.goto(overview);
      await expect(button(page, 'End coaching session')).toBeVisible();
      await expect(reviews.locator('time')).toHaveAttribute('datetime', today!);
      await button(page, 'End coaching session').click();
      await expect(button(page, 'Defer for this session')).toBeVisible();
      await reviews.getByRole('link', { name: 'Open delayed criterion review' }).click();
      expect((await read(source.api + '?phase=delayed')).item).toBeNull();
      await button(page, 'Start delayed criterion review').click();
      // On the distinct 500 × 300 frame, convert pixel edges to (left, top, width, height).
      await choose('(100, 30, 250, 120)');
      const fresh = delayed + '/checks/1';
      await expect(page).toHaveURL(url + '/' + fresh);
      await expect(saved).toContainText('First unassisted pass');
      await checkNoOverflow(page);
      const delayedEvidence = await read(source.api + '?phase=delayed');
      expect(delayedEvidence).toMatchObject({ prior_exposure: false, checks: [{ number: 1, outcome: 'first_unassisted', hint_used: false }] });
      const unchanged = await read(draftPath);
      async function expectSavedDraft() {
        // The API reports its live clock alongside the persisted assessment.
        const { server_now: beforeClock, ...expected } = unchanged;
        const { server_now: afterClock, ...actual } = await read(draftPath);
        expect(actual).toEqual(expected);
      }
      expect(unchanged).toMatchObject({ status: 'in_progress', revision: draftSaved.revision, deadline_at: draft.deadline_at });
      // Read the released result as the learner. Opening its coach must not enroll them
      // in a recommendation or create a quiz retry.
      const coachLabel = 'Coach me after my criterion recheck';
      const sourceCoach = fresh + '/coach';
      const project = () => read(enrollment + '/coach?' + new URLSearchParams({ scope: 'course', recheck: fresh }));
      const planAfterPass = await read(enrollment + '/study-plan');
      const beforeCoach = learnerState(coachApp.databasePath);
      await link(page, coachLabel).click();
      await expect(page).toHaveURL(url + '/' + sourceCoach);
      const next = await project();
      expect(next.active).toBeNull();
      expect(next.recommendation.evidence_href).toBe(fresh);
      expect(next.recommendation.href).not.toContain(source.finding.slice(1));
      // The earlier planning-domain miss is first in the reviewed study order.
      await expect(recommendation).toContainText(/first unassisted/i);
      await expect(link(page, 'Resume unfinished assessment')).toHaveAttribute('href', hash(draftPath));
      await expect(link(page, 'Open this recheck result')).toHaveAttribute('href', fresh);
      await recommendation.getByRole('link', { name: 'Open supporting result' }).click();
      await expect(page).toHaveURL(url + '/' + fresh);
      await expect(saved).toContainText(delayedEvidence.checks[0].explanation);
      await link(page, coachLabel).click();
      // The bounding-box scope has only this one assessed criterion. Finishing the
      // recheck must leave the incomplete course and open assessment alone.
      await page.getByLabel('Coaching focus').selectOption('vision-13');
      await expect(page).toHaveURL(overview + '/coach/vision-13');
      await expect(recommendation.getByRole('link', { name: 'Open supporting result' })).toHaveAttribute('href', fresh);
      await link(page, 'Finish this recheck').click();
      await expect(page).toHaveURL(overview);
      await expectSavedDraft();
      await open(sourceCoach);
      await expect(link(page, 'Open this recheck result')).toHaveAttribute('href', fresh);
      expect(learnerState(coachApp.databasePath)).toBe(beforeCoach);
      await button(page, 'Switch to recommendation').click();
      await expect(page).toHaveURL(url + '/' + next.recommendation.href);
      await expect(button(page, 'Start criterion practice')).toBeVisible();
      const proposed = await read('/' + next.recommendation.href.slice(1).replace(/\/immediate$/, ''));
      expect(proposed).toMatchObject({ source_item_id: 'check-plan-q01', item: null, checks: [] });
      await expectSavedDraft();
      // Submit the saved text draft explicitly before opening another vision assessment.
      await save('post', draftPath + '/submit', { revision: unchanged.revision });

      const again = await createVisionFinding();
      expect(again.finding).not.toBe(source.finding);
      const laterFinding = hash(again.finding);
      await open(sourceCoach);
      const updated = await project();
      expect(updated.active.href).toBe(next.recommendation.href);
      expect(updated.recommendation.href).toBe(laterFinding);
      await expect(link(page, 'Resume coached activity')).toHaveAttribute('href', next.recommendation.href);
      await expect(link(page, 'Open this recheck result')).toHaveAttribute('href', fresh);
      await expect(button(page, 'Switch to recommendation')).toBeVisible();
      await coachApp.restartApp();
      await open(sourceCoach);
      await expect(recommendation).toContainText(updated.recommendation.reason);
      await expect(link(page, 'Resume coached activity')).toHaveAttribute('href', next.recommendation.href);
      await link(page, 'Open this recheck result').click();
      await expect(saved).toContainText('First unassisted pass');
      await expect(page).toHaveURL(url + '/' + fresh);
      await link(page, coachLabel).click();
      await button(page, 'Switch to recommendation').click();
      await expect(page).toHaveURL(url + '/' + laterFinding);
      await expect(region(page, 'Saved assessment finding')).toContainText(again.question.prompt);
      expect(await read(enrollment + '/study-plan')).toEqual(planAfterPass);
      await open(again.href + 'immediate');
      await button(page, 'Start criterion practice').click();
      await expect(region(page, 'Immediate criterion practice')).toContainText('Previously seen');
      await choose('(30, 40, 150, 160)');
      await expect(saved).toContainText('Repeat practice pass');
      expect((await read(again.api)).checks[0]).toMatchObject({ outcome: 'repeat', hint_used: false });

      // A due follow-up outranks the transfer suggestion even when entering from
      // an older, successful recheck. A deferral must leave the date intact.
      const secondDelayed = again.href + 'delayed';
      await date.fill(today!);
      await button(page, 'Schedule review').click();
      await expect(link(page, 'Open delayed criterion review')).toHaveAttribute('href', secondDelayed);
      await open(sourceCoach);
      expect((await project()).recommendation.href).toBe(secondDelayed);
      const secondPlan = await read(enrollment + '/study-plan');
      await button(page, 'Defer for this session').click();
      await expect(button(page, 'Defer for this session')).toHaveCount(0);
      expect((await project()).recommendation.href).not.toBe(secondDelayed);
      expect(await read(enrollment + '/study-plan')).toEqual(secondPlan);
      await button(page, 'End coaching session').click();
      await expect(button(page, 'Defer for this session')).toBeVisible();
      await button(page, 'Start recommended activity').click();
      await expect(page).toHaveURL(url + '/' + secondDelayed);
      await button(page, 'Start delayed criterion review').click();
      await choose('(100, 30, 350, 150)');
      const missed = secondDelayed + '/checks/1';
      await expect(page).toHaveURL(url + '/' + missed);
      const delayedMiss = (await read(again.api + '?phase=delayed')).checks[0];
      expect(delayedMiss).toMatchObject({ outcome: 'incorrect', hint_used: false });
      await link(page, coachLabel).click();
      await recommendation.getByRole('link', { name: 'Open supporting result' }).click();
      await expect(page).toHaveURL(url + '/' + missed);
      await expect(saved).toContainText(delayedMiss.explanation);
      await link(page, 'Try again').click();
      await button(page, 'Show targeted hint').click();
      await expect(hint).toBeVisible();
      await choose('(100, 30, 250, 120)');
      const hintedResult = secondDelayed + '/checks/2';
      await expect(page).toHaveURL(url + '/' + hintedResult);
      await expect(saved).toContainText('Hint used for this check');
      await link(page, coachLabel).click();
      await expect(recommendation).toContainText(/correct(ed|ion)/i);
      await expect(link(page, 'Open this recheck result')).toHaveAttribute('href', hintedResult);
      await checkNoOverflow(page);
      await coachApp.restartApp();
      for (const [href, label] of [[first, 'Incorrect answer'], [corrected, 'Correction'], [fresh, 'First unassisted pass'],
        [again.href + 'immediate/checks/1', 'Repeat practice pass'], [missed, 'Incorrect answer'], [hintedResult, 'Correction']]) {
        await open(href);
        await expect(saved).toContainText(label);
        await expect(link(page, 'Open original finding')).toHaveAttribute('href', hash(href.startsWith(again.href) ? again.finding : source.finding));
        await checkNoOverflow(page);
      }
      expect(await read(source.api + '?phase=delayed')).toEqual(delayedEvidence);
      expect((await read(source.path)).review).toEqual(source.grade.review);
      await originalGrades();
      const peer = await browser.newContext();
      try {
        const other = await peer.newPage();
        await otherOwner(other, url, coachApp.seedSecondOwner());
        const denied = await other.request.get(url + '/api/v1' + source.api + '?phase=delayed');
        expect(denied.status()).toBe(404);
        expect(await denied.text()).not.toContain(delayedEvidence.item.id);
      } finally { await peer.close(); }
    });
  });
}
