import { readFileSync } from 'node:fs';
import { devices } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { checkNoOverflow, enter, link, otherOwner } from './foundry-fixture';
import { learnerState } from './learner-database';

const hash = (api: string) => '#' + api.slice(1);
const entry = 'Show my AI-103 evidence by criterion';

// Verify the rendered groups against the released curriculum, independently of the API projection.
const manifest = JSON.parse(readFileSync('packages/certifications/microsoft/ai-103/2026-04-16/r3/descriptor.json', 'utf8')).manifest;
const forms = ['check-plan', 'check-gen', 'check-vision', 'check-text', 'check-extract', 'cumulative-check', 'integrated-capstone'];
const questions = Object.entries<{ kind: string; prerequisite_ids: string[]; direct_objective_ids: string[] }>(manifest.activities)
  .filter(([, activity]) => activity.kind === 'question' && activity.prerequisite_ids.some(form => forms.includes(form)));

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' AI-103 criterion evidence', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('reopens an earlier independent pass and a newer assessment miss without changing learner state', {
      tag: '@restart-web',
    }, async ({ page, browser, coachApp }) => {
      test.setTimeout(120_000);
      const { url } = coachApp;
      const { read, save, enrollment, originalGrades } = await enter(page, coachApp);
      const overview = url + '/' + hash(enrollment);
      const api = enrollment + '/criterion-evidence';
      const evidence = url + '/' + hash(api);
      const openQuiz = (lesson_id: string) => save('post', enrollment + '/attempts', { lesson_id }, { 'Idempotency-Key': crypto.randomUUID() });
      async function missed(formId: string, questionId: string) {
        const attempt = await openQuiz(formId);
        const path = enrollment + '/attempts/' + attempt.id;
        const result = await save('post', path + '/submit', { revision: attempt.revision });
        expect(result.score).toBe(0);
        const question = result.questions.find((q: { item_id: string }) => q.item_id === questionId);
        expect(question).toBeTruthy();
        const finding = path + '/findings/' + question.id;
        return { finding: hash(finding), practice: finding + '/criterion-practice' };
      }
      const original = await missed('check-vision', 'check-vision-q01');
      async function practice(path: string, revision: number, command: string, fields: Record<string,string> = {}) {
        return save('post', path, { command, revision, ...fields });
      }
      function answer(view: { item: { options: {id: string; text: string}[] } }, text: string) {
        const choice = view.item.options.find(o => o.text === text);
        expect(choice).toBeTruthy();
        return choice!.id;
      }
      const immediate = original.practice;
      const start = await practice(immediate, 0, 'start');
      const wrong = await practice(immediate, start.revision, 'check', { answer: answer(start, '(30, 40, 180, 200)') });
      const hint = await practice(immediate, wrong.revision, 'hint');
      const correction = await practice(immediate, hint.revision, 'check', { answer: answer(start, '(30, 40, 150, 160)') });
      expect(correction.checks[1]).toMatchObject({ outcome: 'correction', hint_used: true });
      const due = new Date(correction.review.suggested_date + 'T12:00:00Z');
      due.setUTCDate(due.getUTCDate() - 3);
      const scheduled = await practice(immediate, correction.revision, 'accept', { scheduled_date: due.toISOString().slice(0, 10) });
      const delayed = immediate + '?phase=delayed';
      const assigned = await practice(delayed, scheduled.revision, 'start');
      const success = await practice(delayed, assigned.revision, 'check', { answer: answer(assigned, '(100, 30, 250, 120)') });
      expect(success.checks[0]).toMatchObject({ outcome: 'first_unassisted', hint_used: false });
      const fresh = hash(immediate) + '/delayed/checks/1';
      const latest = await missed('check-vision', 'check-vision-q01');
      const repeatStart = await practice(latest.practice, 0, 'start');
      const repeat = await practice(latest.practice, repeatStart.revision, 'check', { answer: answer(repeatStart, '(30, 40, 150, 160)') });
      expect(repeat.checks[0].outcome).toBe('repeat');
      const cumulative = await missed('cumulative-check', 'cumulative-check-q05');
      const capstone = await missed('integrated-capstone', 'integrated-capstone-q03');
      const draft = await openQuiz('check-text');
      const draftPath = enrollment + '/attempts/' + draft.id;
      await save('put', draftPath + '/responses/' + draft.questions[0].id, { revision: draft.revision, option_id: draft.questions[0].options[0].id });
      const coach = await read(enrollment + '/coach');
      const active = await save('post', enrollment + '/coach', { command: 'switch', decision_key: coach.decision_key, session_revision: coach.session_revision });
      expect(active.active).toBeTruthy();
      const before = learnerState(coachApp.databasePath);
      const status = page.getByLabel('Evidence filter', { exact: true });
      const domain = page.getByLabel('Domain', { exact: true });
      const cards = page.locator('article[data-testid^="criterion-"]');
      const row = page.getByTestId('criterion-check-vision-q01');
      const exactLink = (href: string) => row.locator('a[href="' + href + '"]:visible').first();

      await page.goto(overview);
      await link(page, entry).click();
      await expect(page).toHaveURL(evidence);
      await expect(cards).toHaveCount(23);
      expect(questions).toHaveLength(23);
      for (const [titleId, domain] of Object.entries<{ title: string; objectives: Record<string,string> }>(manifest.curriculum.domains)) {
        const group = page.getByRole('region', { name: domain.title, exact: true });
        const expected = questions.filter(([, question]) => question.direct_objective_ids[0] in domain.objectives);
        await expect(group.locator('article'), titleId).toHaveCount(expected.length);
        for (const [id, question] of expected) {
          await expect(group.getByTestId('criterion-' + id)).toContainText(domain.objectives[question.direct_objective_ids[0]]);
        }
      }
      for (const [id, source] of [['cumulative-check-q05', cumulative], ['integrated-capstone-q03', capstone]] as const) {
        const criterion = page.getByTestId('criterion-' + id);
        await expect(criterion.locator('a[href="' + source.finding + '"]').first()).toBeAttached();
      }
      for (const filter of ['missed', 'independent']) {
        await status.selectOption(filter);
        await expect(row).toContainText('Unresolved miss');
        await expect(exactLink(latest.finding)).toBeVisible();
        await expect(exactLink(fresh)).toBeVisible();
      }
      await expect(cards).toHaveCount(1);
      await status.selectOption('unassessed');
      await expect(cards).toHaveCount(6);
      await expect(row).toHaveCount(0);
      await domain.selectOption('vision');
      await expect(cards).toHaveCount(0);
      await status.selectOption('all');
      await expect(cards).toHaveCount(4);
      await checkNoOverflow(page);
      expect(learnerState(coachApp.databasePath)).toBe(before);

      await coachApp.restartApp();
      await page.goto(overview + '/completion');
      await link(page, entry).click();
      await expect(row).toContainText('Unresolved miss');
      await expect(exactLink(fresh)).toBeVisible();
      await row.locator('summary').click();
      const history = row.locator('details');
      await expect(history.locator('li').filter({ has: page.locator('a[href="' + hash(immediate) + '/immediate/checks/2"]') }))
        .toContainText('Hinted correction');
      await expect(history.locator('li').filter({ has: page.locator('a[href="' + hash(latest.practice) + '/immediate/checks/1"]') }))
        .toContainText('Repeat pass');
      await row.locator('summary').click();
      for (const [target, label] of [
        [original.finding, 'Saved assessment finding'], [latest.finding, 'Saved assessment finding'],
        [hash(immediate) + '/immediate/checks/2', 'Correction'], [hash(latest.practice) + '/immediate/checks/1', 'Repeat practice pass'],
        [fresh, 'First unassisted pass'], [fresh + '/coach', 'Coach me after my criterion recheck'],
      ]) {
        await row.locator('summary').click();
        await exactLink(target).click();
        await expect(page).toHaveURL(url + '/' + target);
        await expect(page.getByText(label, { exact: true }).first()).toBeVisible();
        if (target === fresh + '/coach') await expect(link(page, 'Open this recheck result')).toHaveAttribute('href', fresh);
        await page.goto(evidence);
        await expect(row).toBeVisible();
      }
      await originalGrades();
      expect((await read(draftPath)).deadline_at).toBe(draft.deadline_at);
      expect((await read(enrollment + '/coach')).active).toEqual(active.active);
      expect(learnerState(coachApp.databasePath)).toBe(before);
      const peer = await browser.newContext();
      try {
        const other = await peer.newPage();
        await otherOwner(other, url, coachApp.seedSecondOwner());
        const denial = await other.request.get(url + '/api/v1' + api);
        expect(denial.status()).toBe(404);
        expect(await denial.text()).not.toContain(original.finding);
        await other.goto(evidence);
        await expect(other.getByRole('alert').first()).toBeVisible();
        await expect(other.getByTestId('criterion-check-vision-q01')).toHaveCount(0);
      } finally { await peer.close(); }
    });
  });
}
