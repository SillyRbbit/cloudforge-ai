import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { devices } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { button, checkNoOverflow, link, otherOwner, saveResponse } from './foundry-fixture';
import { account, setupOwner } from './learner-fixture';
import { learnerState } from './learner-database';

const release = resolve('packages/certifications/microsoft/ai-103/2026-04-16/r3');
const manifest = JSON.parse(readFileSync(join(release, 'descriptor.json'), 'utf8')).manifest;
const forms = ['check-plan', 'check-gen', 'check-vision', 'check-text', 'check-extract', 'cumulative-check', 'integrated-capstone'];
type Activity = { kind: string; prerequisite_ids: string[] };
const items = Object.entries<Activity>(manifest.activities).filter(([, activity]) => activity.kind === 'question');
const hash = (path: string) => '#' + path.slice(1);

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' assess an AI-103 criterion', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('previews all seven forms, starts once, and resumes the selected finding after restart', {
      tag: '@restart-web',
    }, async ({ page, browser, coachApp }) => {
      test.setTimeout(120_000);
      const { url, databasePath, packageRegistryPath } = coachApp;
      execFileSync(resolve('.venv/bin/python'), ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
      await setupOwner(page, url);
      const { save, read } = account(page, url);
      await link(page, 'Certification catalog').click();
      const enrolling = saveResponse(page, '/enrollments');
      await page.getByRole('article', { name: manifest.title, exact: true }).getByRole('button', { name: 'Enroll', exact: true }).click();
      const enrollment = '/enrollments/' + (await enrolling).enrollment_id;
      const evidence = url + '/' + hash(enrollment) + '/criterion-evidence';
      await page.goto(evidence);
      const untouched = learnerState(databasePath);
      await expect(page.locator('article[data-testid^="criterion-"]')).toHaveCount(23);
      let mapped = 0;
      for (const form of forms) {
        const questions = items.filter(([, activity]) => activity.prerequisite_ids.includes(form));
        const title = JSON.parse(readFileSync(join(release, 'blobs', manifest.activities[form].content_sha256), 'utf8')).title;
        for (const [id] of questions) {
          const row = page.getByTestId('criterion-' + id);
          await expect(row).toContainText(title);
          await row.getByRole('link', { name: 'Assess this criterion', exact: true }).click();
          await expect(page).toHaveURL(evidence + '/' + form + '/' + id);
          const preview = page.getByRole('region', { name: 'Assessment preview' });
          await expect(preview).toContainText(title);
          await expect(preview).toContainText(questions.length + ' questions · 10 min time limit');
          await expect(button(page, 'Start assessment')).toBeVisible();
          await page.goBack();
          mapped++;
        }
      }
      expect(mapped).toBe(23);
      expect(learnerState(databasePath)).toBe(untouched);

      // Preserve a real, due AI-103 review and an accepted coaching session throughout the assessment.
      const plan = await save('post', enrollment + '/attempts', { lesson_id: 'check-plan' }, { 'Idempotency-Key': crypto.randomUUID() });
      const planPath = enrollment + '/attempts/' + plan.id;
      const priorGrade = await save('post', planPath + '/submit', { revision: plan.revision });
      const source = priorGrade.questions.find((q: { item_id: string }) => q.item_id === 'check-plan-q01');
      const practice = planPath + '/findings/' + source.id + '/criterion-practice';
      const assignment = await save('post', practice, { command: 'start', revision: 0 });
      const correct = assignment.item.options.find((o: { text: string }) => o.text === '8 per minute');
      const checked = await save('post', practice, { command: 'check', answer: correct.id, revision: assignment.revision });
      const dueDate = new Date(checked.review.suggested_date + 'T12:00:00Z');
      dueDate.setUTCDate(dueDate.getUTCDate() - 3);
      const scheduled = await save('post', practice, { command: 'accept', revision: checked.revision, scheduled_date: dueDate.toISOString().slice(0, 10) });
      expect(scheduled.review).toMatchObject({ status: 'scheduled', available: true });
      const proposal = await read(enrollment + '/coach');
      const pinned = await save('post', enrollment + '/coach', { command: 'switch', decision_key: proposal.decision_key, session_revision: proposal.session_revision });
      expect(pinned.active).toBeTruthy();

      // Vision objective 11 occurs in two forms. Target the cumulative question and leave its capstone counterpart unassessed.
      const form = 'cumulative-check';
      const item = 'cumulative-check-q05';
      const preview = evidence + '/' + form + '/' + item;
      const row = page.getByTestId('criterion-' + item);
      await row.getByRole('link', { name: 'Assess this criterion', exact: true }).click();
      await expect(page).toHaveURL(preview);
      const twin = await page.context().newPage();
      await twin.goto(preview);
      const start = enrollment + '/criterion-evidence/' + form + '/' + item + '/start';
      const firstStart = button(page, 'Start assessment');
      const secondStart = button(twin, 'Start assessment');
      // Both tabs must have read the preview before either request can create the draft.
      await Promise.all([expect(firstStart).toBeEnabled(), expect(secondStart).toBeEnabled()]);
      const first = saveResponse(page, start);
      const second = saveResponse(twin, start);
      await Promise.all([firstStart.click(), secondStart.click()]);
      const started = await first;
      expect(await second).toEqual(started);
      await twin.close();
      const path = enrollment + '/attempts/' + started.attempt_id;
      const attempt = await read(path);
      expect(attempt).toMatchObject({ total: 8, lesson_id: form, status: 'in_progress' });
      expect(Date.parse(attempt.deadline_at) - Date.parse(attempt.started_at)).toBe(600_000);
      const question = attempt.questions.find((q: { item_id: string }) => q.item_id === item);
      expect(started.question_id).toBe(question.id);
      const exact = hash(path) + '/findings/' + question.id;
      const group = page.getByRole('group', { name: question.prompt, exact: true });
      const option = group.getByRole('radio', { name: question.options[0].text, exact: true });
      await option.check();
      await button(page, 'Save answers').click();
      await expect(page.getByText('Answers saved to your account.', { exact: true })).toBeVisible();
      const attemptUrl = page.url();
      const savedState = learnerState(databasePath);
      await coachApp.restartApp();
      await page.goto(preview);
      await expect(button(page, 'Resume assessment')).toBeVisible();
      expect(learnerState(databasePath)).toBe(savedState);
      await button(page, 'Resume assessment').click();
      await expect(page).toHaveURL(attemptUrl);
      await expect(option).toBeChecked();
      await expect(page.getByRole('region', { name: 'Course practice' }).locator('time')).toHaveAttribute('datetime', attempt.deadline_at);
      expect((await read(enrollment + '/progress')).attempts.filter((a: { lesson_id: string }) => a.lesson_id === form)).toHaveLength(1);
      await checkNoOverflow(page);
      await button(page, 'Submit practice').click();
      const result = await link(page, 'Open my scored finding').getAttribute('href');
      expect(result).toBe(exact);
      // A newer score from the same form cannot redirect this particular return link.
      const later = await save('post', enrollment + '/attempts', { lesson_id: form }, { 'Idempotency-Key': crypto.randomUUID() });
      await save('post', enrollment + '/attempts/' + later.id + '/submit', { revision: later.revision });
      await link(page, 'Return to selected criterion').click();
      await expect(page).toHaveURL(preview + '/from/' + started.attempt_id + '/' + question.id);
      await expect(link(page, 'Open my scored finding')).toHaveAttribute('href', exact);
      await link(page, 'Open my scored finding').click();
      await expect(page).toHaveURL(url + '/' + exact);
      await expect(page.getByRole('region', { name: 'Saved assessment finding' })).toContainText(question.prompt);
      await page.goto(evidence);
      await expect(page.getByTestId('criterion-integrated-capstone-q03')).toContainText('Unassessed');
      expect((await read(planPath)).review).toEqual(priorGrade.review);
      expect((await read(practice)).review).toEqual(scheduled.review);
      expect((await read(enrollment + '/coach')).active).toEqual(pinned.active);

      const peer = await browser.newContext();
      try {
        const other = await peer.newPage();
        await otherOwner(other, url, coachApp.seedSecondOwner());
        const session = await account(other, url).read('/auth/session');
        const denied = await other.request.post(url + '/api/v1' + start, { headers: { Origin: url, 'X-CSRF-Token': session.csrf_token },
          data: { previous_attempt_id: null, resume_attempt_id: started.attempt_id } });
        expect(denied.status()).toBe(404);
        expect(await denied.text()).not.toContain(question.prompt);
        for (const bookmark of [preview, attemptUrl, url + '/' + exact]) {
          await other.goto(bookmark);
          await expect(other.getByRole('alert').first()).toBeVisible();
          await expect(other.getByText(question.prompt, { exact: true })).toHaveCount(0);
        }
      } finally { await peer.close(); }
    });
  });
}
