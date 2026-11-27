import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { devices, type Page } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { button, checkNoOverflow, enter, link, otherOwner, rehearse, reminder, saveResponse, startRehearsal } from './foundry-fixture';
import { account, setupOwner } from './learner-fixture';
import { learnerState } from './learner-database';

const release = 'packages/certifications/microsoft/ai-103/2026-04-16/r3';
const manifest = JSON.parse(readFileSync(resolve(release, 'descriptor.json'), 'utf8')).manifest;
const courseTitle: string = manifest.title;
const domains = [
  ['planning', 'check-plan', 'group-01'],
  ['generative-and-agentic', 'check-gen', 'group-05'],
  ['vision', 'check-vision', 'group-08'],
  ['text', 'check-text', 'group-11'],
  ['extraction', 'check-extract', 'group-13'],
] as const;

type Account = ReturnType<typeof account>;
const hash = (apiPath: string) => '#' + apiPath.slice(1);
const region = (page: Page, name: string) => page.getByRole('region', { name, exact: true });

async function startQuiz(save: Account['save'], base: string, lesson: string) {
  return save('post', base + '/attempts', { lesson_id: lesson }, { 'Idempotency-Key': crypto.randomUUID() });
}

async function submitEmpty(save: Account['save'], base: string, lesson: string) {
  const quiz = await startQuiz(save, base, lesson);
  const result = await save('post', base + '/attempts/' + quiz.id + '/submit', { revision: quiz.revision });
  expect(result).toMatchObject({ score: 0, status: 'submitted', lesson_id: lesson });
  return result;
}

async function passCheck(save: Account['save'], base: string, lesson: string) {
  const quiz = await startQuiz(save, base, lesson);
  const path = base + '/attempts/' + quiz.id;
  let revision = quiz.revision;
  for (const question of quiz.questions) {
    const activity = manifest.activities[question.item_id];
    const asset = (digest: string) => JSON.parse(readFileSync(resolve(release, 'blobs', digest), 'utf8'));
    const correctId = asset(activity.private_grading_sha256).correct_option_id;
    const text = asset(activity.content_sha256).options.find((option: { id: string }) => option.id === correctId).text;
    const selected = question.options.find((option: { text: string }) => option.text === text);
    revision = (await save('put', path + '/responses/' + question.id, { option_id: selected.id, revision })).revision;
  }
  const result = await save('post', path + '/submit', { revision });
  expect(result.score).toBe(quiz.total);
  return result;
}

// Only the test process reads the offline answer keys, as an independent oracle for corrections.
const practiceItems: { id: string; supported: boolean }[] = [1, 2].flatMap(revision =>
  JSON.parse(readFileSync('services/api/cloudforge/fresh_claim_fixtures/v' + revision + '.json', 'utf8')));
function supported(item: { id: string }) {
  const match = practiceItems.find(row => row.id === item.id);
  if (!match) throw new Error('Unknown review fixture ' + item.id);
  return match.supported;
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' AI-103 course-wide coach', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('selects from all five domains, cumulative and capstone results, and retains the booked evidence', {
      tag: '@restart-web',
    }, async ({ page, coachApp }) => {
      test.setTimeout(120_000);
      const { url, packageRegistryPath, databasePath } = coachApp;
      execFileSync(resolve('.venv/bin/python'), ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
      await setupOwner(page, url);
      const { save, read } = account(page, url);
      await link(page, 'Certification catalog').click();
      const enrollment = saveResponse(page, '/enrollments');
      await page.getByRole('article', { name: courseTitle, exact: true }).getByRole('button', { name: 'Enroll' }).click();
      const base = '/enrollments/' + (await enrollment).enrollment_id;
      const overview = url + '/' + hash(base);
      await page.goto(overview);
      const panel = region(page, 'Coach my next 15 minutes');
      const recommendation = region(page, 'Recommended activity');
      const focus = panel.getByLabel('Coaching focus');
      const project = (scope = 'course') => read(base + '/coach?scope=' + scope);
      const initial = await project();
      expect(initial.recommendation.href).toBe(hash(base) + '/lessons/group-01');
      expect(initial.unfinished).toBeNull();
      const untouched = learnerState(databasePath);
      for (const [scope, , firstModule] of domains) {
        await focus.selectOption(scope);
        const scoped = await project(scope);
        expect(scoped.recommendation.href).toBe(hash(base) + '/lessons/' + firstModule);
        await expect(recommendation).toContainText(scoped.recommendation.reason);
        await checkNoOverflow(page);
      }
      expect(learnerState(databasePath)).toBe(untouched);

      // Create actual submitted results. The source result is known independently of the coach response.
      for (const [scope, lesson] of domains) {
        const result = await submitEmpty(save, base, lesson);
        await focus.selectOption(scope);
        const choice = (await project(scope)).recommendation;
        const question = result.questions.find((row: { id: string }) =>
          choice.evidence_href === hash(base) + '/attempts/' + result.id + '/findings/' + row.id);
        expect(question, 'a frozen question from ' + lesson).toBeTruthy();
        await expect(recommendation).toContainText(choice.reason);
        await expect(recommendation.getByRole('link', { name: 'Open supporting result' })).toHaveAttribute('href', choice.evidence_href);
      }
      // The cumulative and capstone have scored criteria spanning several domains.
      // Pick objectives absent from the corresponding domain check; their review links are pinned in the release.
      for (const [lesson, objective, module] of [
        ['cumulative-check', 'extract-08', 'group-14'], ['integrated-capstone', 'plan-12', 'group-03'],
      ]) {
        const result = await submitEmpty(save, base, lesson);
        await focus.selectOption(objective);
        const choice = (await project(objective)).recommendation;
        expect(choice.href).toBe(hash(base) + '/lessons/' + module);
        const question = result.questions.find((row: { item_id: string }) =>
          manifest.activities[row.item_id].direct_objective_ids.includes(objective));
        expect(choice.evidence_href).toBe(hash(base) + '/attempts/' + result.id + '/findings/' + question.id);
        const savedResult = recommendation.getByRole('link', { name: 'Open supporting result' });
        await expect(savedResult).toHaveAttribute('href', choice.evidence_href);
        await savedResult.click();
        await expect(page).toHaveURL(url + '/' + choice.evidence_href);
        await expect(page.getByRole('group', { name: question.prompt, exact: true })).toContainText('Revisit this criterion');
        await page.goto(overview);
      }
      await focus.selectOption('plan-12');
      await expect(page).toHaveURL(overview + '/coach/plan-12');
      const scopedUrl = page.url();
      const booked = (await project('plan-12')).recommendation;
      await expect(recommendation).toContainText(booked.reason);
      await button(page, 'Plan for later').click();
      await page.getByLabel('Weekly budget in minutes').fill('45');
      const savedBudget = saveResponse(page, base + '/coach');
      await button(page, 'Save weekly budget').click();
      await savedBudget;
      const selectDate = page.getByLabel('Study block date');
      const day = await selectDate.inputValue();
      expect(day).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      const accepted = saveResponse(page, base + '/coach');
      await button(page, 'Accept study block').click();
      const block = (await accepted).blocks[0];
      expect(block).toMatchObject({ scheduled_date: day, activity: booked });
      await submitEmpty(save, base, 'integrated-capstone');
      const changed = await project('plan-12');
      expect(changed.recommendation.evidence_href).not.toBe(booked.evidence_href);
      expect(changed.blocks).toEqual([block]);
      await coachApp.restartApp();
      await page.goto(scopedUrl);
      await expect(recommendation).toContainText(changed.recommendation.reason);
      const planned = region(page, 'Course study plan').getByRole('region', { name: 'Planned coach blocks' });
      await expect(planned).toContainText(booked.reason);
      await expect(planned.getByRole('link', { name: 'Open planned activity' })).toHaveAttribute('href', booked.href);
      await planned.getByRole('link', { name: 'Open supporting result' }).click();
      await expect(page).toHaveURL(url + '/' + booked.evidence_href);
      await expect(region(page, 'Saved assessment finding')).toContainText('Revisit this criterion');

      for (const id of manifest.study_path.filter((key: string) => key.startsWith('group-'))) {
        await save('put', base + '/lessons/' + id + '/completion', { completed: true });
      }
      for (const id of [...domains.map(([, check]) => check), 'cumulative-check', 'integrated-capstone']) {
        await passCheck(save, base, id);
      }
      expect((await project()).recommendation).toMatchObject({ kind: 'complete', href: hash(base) + '/completion' });
      await page.goto(overview);
      await recommendation.getByRole('link', { name: 'View course progress' }).click();
      await expect(page).toHaveURL(overview + '/completion');
      await expect(page.getByRole('heading', { name: 'Course completion record' })).toBeVisible();
      expect((await project()).blocks).toEqual([block]);
    });

    test('keeps due reviews first, switches explicitly, and restores the original finding and unfinished quiz after restart', {
      tag: '@restart-web',
    }, async ({ page, browser, coachApp }) => {
      test.setTimeout(120_000);
      const { url, databasePath } = coachApp;
      const { api, enrollment: base, pagePath, read, save, originalGrades } = await enter(page, coachApp);
      const other = coachApp.seedSecondOwner();
      const beforeCKAPlan = await read('/study-plan');
      const overview = url + '/' + hash(base);
      const project = (scope = 'course') => read(base + '/coach?scope=' + scope);
      const run = await startRehearsal(page, api, pagePath);
      const lab = api + '/' + run.id;
      rehearse(coachApp, run.id, 'responses-unsupported');
      const agentGrade = await save('post', lab + '/review', { supported_answer: 'grounded', missing_answer: 'unsupported' });
      const original = await save('post', lab + '/answers/restock/practice', { expected_resume_id: null });
      const quiz = base + '/attempts/' + original.practice_attempt_id;
      const originalScore = await save('post', quiz + '/submit', { revision: (await read(quiz)).revision });
      const sourceCoach = quiz + '/claim-practice-coach';
      const { finding } = await read(sourceCoach);
      const source = sourceCoach + '/claims/' + finding.question_id + '/' + finding.option_id + '/fresh-practice';
      const assigned = await save('post', source, {});
      await save('post', source + '/checks', { expected_checks: 0, answer: !supported(assigned.item) });
      const immediate = await save('post', source + '/checks', { expected_checks: 1, answer: supported(assigned.item) });
      const review = source + '/delayed-review';
      const reviewHref = hash(review.replace('/claim-practice-coach/', '/coach/'));
      const offer = await read(review);
      // Use the disposable service's calendar day, independent of the machine's timezone.
      const day = new Date(Date.parse(offer.suggested_date + 'T12:00:00Z') - 3 * 86400_000).toISOString().slice(0, 10);
      const retry = await save('post', sourceCoach + '/retry', { expected_resume_id: null });
      const draftPath = base + '/attempts/' + retry.retry_attempt_id;
      const draft = await read(draftPath);
      const question = draft.questions[0];
      const partial = await save('put', draftPath + '/responses/' + question.id,
        { option_ids: [question.options[0].id], revision: draft.revision });
      await page.goto(overview);
      const recommendation = region(page, 'Recommended activity');
      expect((await project()).recommendation.href).toBe(hash(draftPath));
      await button(page, 'Start recommended activity').click();
      await expect(page).toHaveURL(url + '/' + hash(draftPath));
      const savedCheck = page.getByRole('group', { name: question.prompt, exact: true })
        .getByRole('checkbox', { name: question.options[0].text, exact: true });
      await expect(savedCheck).toBeChecked();
      await save('post', review + '/schedule', { revision: offer.revision, command: 'accept', scheduled_date: day });
      const due = await project();
      expect(due.recommendation.href).toBe(reviewHref);
      expect(due.recommendation.reason).toContain(day);
      expect(due.active.href).toBe(hash(draftPath));
      const beforeReading = learnerState(databasePath);
      await page.goto(overview);
      await expect(recommendation).toContainText(due.recommendation.reason);
      await expect(link(page, 'Resume coached activity')).toHaveAttribute('href', hash(draftPath));
      await page.getByLabel('Coaching focus').selectOption('vision');
      expect((await project('vision')).recommendation.href).not.toBe(reviewHref);
      await page.getByLabel('Coaching focus').selectOption('course');
      await expect(recommendation).toContainText(due.recommendation.reason);
      expect(learnerState(databasePath)).toBe(beforeReading);
      await button(page, 'Switch to recommendation').click();
      await expect(page).toHaveURL(url + '/' + reviewHref);
      await expect(button(page, 'Start delayed review')).toBeVisible();
      expect((await read(review)).practice.item).toBeNull();
      const start = saveResponse(page, review + '/start');
      await button(page, 'Start delayed review').click();
      const item = (await start).practice.item;
      const delayed = await save('post', review + '/checks', { expected_checks: 0, answer: !supported(item) });
      const miss = (await project()).recommendation;
      expect(miss.evidence_href).toBe(reviewHref + '/checks/1');
      await coachApp.restartApp();
      await page.goto(overview);
      await expect(recommendation).toContainText(miss.reason);
      await recommendation.getByRole('link', { name: 'Open supporting result' }).click();
      await expect(page).toHaveURL(url + '/' + miss.evidence_href);
      await expect(region(page, 'Delayed claim result')).toContainText(delayed.practice.checks[0].explanation);
      await expect(region(page, 'Linked Foundry reviews')).toContainText(reminder);
      await save('post', review + '/checks', { expected_checks: 1, answer: supported(item) });
      const resolved = await project();
      expect(resolved.recommendation.href).toBe(hash(draftPath));
      expect(resolved.recommendation.evidence_href).toBe(reviewHref + '/checks/2');
      expect((await read(review)).practice.checks.map((row: { outcome: string }) => row.outcome)).toEqual(['incorrect', 'correction']);
      expect((await read(source)).checks).toEqual(immediate.checks);
      await coachApp.restartApp();
      await page.goto(overview);
      await expect(recommendation).toContainText(resolved.recommendation.reason);
      await expect(recommendation.getByRole('link', { name: 'Open supporting result' })).toHaveAttribute('href', reviewHref + '/checks/2');
      await expect(link(page, 'Resume coached activity')).toHaveAttribute('href', reviewHref);
      await button(page, 'Switch to recommendation').click();
      await expect(page).toHaveURL(url + '/' + hash(draftPath));
      await expect(savedCheck).toBeChecked();
      await expect(region(page, 'Course practice').locator('time').first()).toHaveAttribute('datetime', partial.deadline_at);
      expect(await read(draftPath)).toMatchObject({ id: partial.id, questions: partial.questions, deadline_at: partial.deadline_at, revision: partial.revision });
      expect((await read(quiz)).review).toEqual(originalScore.review);
      expect((await read(lab)).review).toEqual(agentGrade.review);
      expect((await read(lab)).cleanup_state).toBe('pending');
      expect(await read('/study-plan')).toEqual(beforeCKAPlan);
      await originalGrades();
      await checkNoOverflow(page);
      await page.goto(overview);
      const ending = saveResponse(page, base + '/coach');
      await button(page, 'End coaching session').click();
      expect((await ending).active).toBeNull();
      expect((await read(draftPath)).deadline_at).toBe(partial.deadline_at);
      const peer = await browser.newContext();
      try {
        const foreign = await peer.newPage();
        await otherOwner(foreign, url, other);
        const response = await foreign.request.get(url + '/api/v1' + base + '/coach');
        expect(response.status()).toBe(404);
        expect(await response.text()).not.toContain(miss.evidence_href);
      } finally { await peer.close(); }
    });
  });
}
