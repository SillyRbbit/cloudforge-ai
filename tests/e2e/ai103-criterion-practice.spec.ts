import { devices, type Page } from '@playwright/test';
import { expect, test } from './coach-fixture';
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
      expect(unchanged).toMatchObject({ status: 'in_progress', revision: draftSaved.revision, deadline_at: draft.deadline_at });
      // Finish the saved draft explicitly so the normal new-attempt entry point is available again.
      await save('post', draftPath + '/submit', { revision: unchanged.revision });
      const again = await createVisionFinding();
      expect(again.finding).not.toBe(source.finding);
      await open(again.href + 'immediate');
      await button(page, 'Start criterion practice').click();
      await expect(region(page, 'Immediate criterion practice')).toContainText('Previously seen');
      await choose('(30, 40, 150, 160)');
      await expect(saved).toContainText('Repeat practice pass');
      expect((await read(again.api)).checks[0]).toMatchObject({ outcome: 'repeat', hint_used: false });
      await coachApp.restartApp();
      for (const [href, label] of [[first, 'Incorrect answer'], [corrected, 'Correction'], [fresh, 'First unassisted pass'],
        [again.href + 'immediate/checks/1', 'Repeat practice pass']]) {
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
