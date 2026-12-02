import { execFileSync } from 'node:child_process';
import type { Page } from '@playwright/test';
import type { AI103CoachView, CertificationCatalog, StudyPlan } from '../../apps/web/lib/types';
import { enroll, issueInvitation, recordAttempt, redeemAndSignIn } from './beta-fixture';
import { expect, test as base } from './coach-fixture';
import { learnerState } from './learner-database';
import { account, broadPolicy, networkExercise, setupOwner } from './learner-fixture';

const test = base.extend<{ beta: Page }>({
  beta: async ({ browser, page, coachApp }, use) => {
    await setupOwner(page, coachApp.url);
    const context = await browser.newContext();
    try {
      const learner = await context.newPage();
      await redeemAndSignIn(learner, coachApp.url, issueInvitation(coachApp.databasePath));
      await use(learner);
    } finally {
      await context.close();
    }
  },
});

async function expectMissing(page: Page, url: string, path: string, code: string,
  method: 'GET' | 'PATCH' | 'POST' = 'GET', data?: object) {
  const session = await account(page, url).read('/auth/session');
  const response = await page.request.fetch(url + '/api/v1' + path, {
    method, data, headers: { Origin: url, 'X-CSRF-Token': session.csrf_token },
  });
  expect(response.status(), method + ' ' + path).toBe(404);
  expect(await response.json()).toMatchObject({ code });
}

test('CKA exercise drafts and scheduled result bookmarks belong to the signed-in learner',
  { tag: '@beta-invites' }, async ({ page: owner, beta, coachApp }) => {
    const { url, databasePath } = coachApp;
    const exercise = '/exercises/' + networkExercise;
    async function prepare(page: Page, label: string, option: number) {
      const api = account(page, url);
      const manifest = broadPolicy + '# ' + label + ' saved draft\n';
      const draft = await api.save('put', exercise + '/draft', { exercise_revision: 1, revision: 0, manifest });
      const check = await api.save('post', exercise + '/check', { exercise_revision: 1, draft_revision: draft.revision });
      expect(check.score).toBeLessThan(check.total);
      const { attempt } = await recordAttempt(api, '', 'cka-service-selectors', option, true);
      const date = new Date().toISOString().slice(0, 10);
      const created = await api.save('put', '/study-plan', { revision: null, start_date: date, weekly_minutes: 120 });
      const { plan }: { plan: StudyPlan } = await api.save('post', '/study-plan/reviews', {
        revision: created.plan.revision, attempt_id: attempt.id, scheduled_date: date,
      });
      const review = plan.entries.find(entry => entry.source_attempt_id === attempt.id)!;
      const href = '/#history/' + attempt.id + '/' + attempt.lesson_id;
      return { page, manifest, check, attempt, href, review, plan };
    }

    const first = await prepare(owner, 'Owner', 0);
    const second = await prepare(beta, 'Beta', 1);
    const before = learnerState(databasePath);
    for (const [own, other] of [[first, second], [second, first]]) {
      const { page } = own;
      // Both learners use the same exercise URL. Its editor resolves the draft from the session.
      await page.goto(url + '/#exercise/' + networkExercise);
      await expect(page.getByRole('textbox', { name: 'YAML manifest', exact: true })).toHaveValue(own.manifest);
      const check = await account(page, url).read('/exercise-results/' + own.check.id);
      expect(check).toMatchObject({ id: own.check.id, manifest: own.manifest });
      await page.goto(url + '/#study-agenda');
      const review = page.locator('a[href="' + own.href + '"]');
      await expect(review).toBeVisible();
      await expect(page.locator('a[href="' + other.href + '"]')).toHaveCount(0);
      await review.click();
      await expect(page.getByTestId('archived-attempt-' + own.attempt.id)).toBeVisible();
      await page.goto(url + other.href);
      await expect(page.getByRole('heading', { name: 'Saved result unavailable' })).toBeVisible();
      await expectMissing(page, url, '/attempts/' + other.attempt.id, 'attempt_not_found');
      const result = '/exercise-results/' + other.check.id;
      await expectMissing(page, url, result, 'result_not_found');
      await expectMissing(page, url, result + '/connection-comparison', 'result_not_found', 'POST', {});
      await expectMissing(page, url, '/study-plan/entries/' + other.review.id, 'plan_entry_not_found',
        'PATCH', { revision: own.plan.revision, completed: true });
    }
    expect(learnerState(databasePath)).toBe(before);
  });

test('AI-103 planned coaching links retain the learner’s finding and reject foreign blocks',
  { tag: '@beta-invites' }, async ({ page: owner, beta, coachApp }) => {
    const { url, databasePath, packageRegistryPath } = coachApp;
    execFileSync('.venv/bin/python', ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
    async function prepare(page: Page, lesson: string, option: number) {
      const api = account(page, url);
      const catalog: CertificationCatalog = await api.read('/certifications');
      const base = await enroll(api, catalog.courses.find(card => card.certification_id === 'ai-103')!);
      const { path, attempt } = await recordAttempt(api, base, lesson, option, true);
      const coach = base + '/coach';
      const current: AI103CoachView = await api.read(coach);
      const budget: AI103CoachView = await api.save('post', coach, {
        command: 'budget', decision_key: current.decision_key, session_revision: current.session_revision, weekly_minutes: 120,
      });
      const saved: AI103CoachView = await api.save('post', coach, {
        command: 'plan', decision_key: budget.decision_key, session_revision: budget.session_revision,
        scheduled_date: Object.keys(budget.dates)[0],
      });
      expect(saved.blocks).toHaveLength(1);
      const block = saved.blocks[0];
      const href = block.activity.evidence_href;
      const question = attempt.questions.find(item => href === '#' + path.slice(1) + '/findings/' + item.id);
      if (!href || !question) throw new Error('Expected a planned finding from this submitted assessment.');
      return { page, base, coach, path, attempt, question, block, saved, href };
    }

    const first = await prepare(owner, 'check-plan', 0);
    const second = await prepare(beta, 'check-vision', 1);
    const before = learnerState(databasePath);
    for (const [own, other] of [[first, second], [second, first]]) {
      const { page } = own;
      await page.goto(url + '/#' + own.base.slice(1));
      const planned = page.getByRole('region', { name: 'Course study plan' })
        .getByRole('region', { name: 'Planned coach blocks' });
      const evidence = planned.getByRole('link', { name: 'Open supporting result' });
      await expect(evidence).toHaveAttribute('href', own.href);
      await evidence.click();
      const finding = page.getByRole('region', { name: 'Saved assessment finding' });
      await expect(finding.getByRole('link', { name: 'Open full submitted result' }))
        .toHaveAttribute('href', '#' + own.path.slice(1));
      await page.goto(url + '/' + other.href);
      await expect(page.getByRole('main').getByRole('alert')).toContainText('Course enrollment not found.');
      await expect(finding).toHaveCount(0);
      await expectMissing(page, url, other.coach, 'enrollment_not_found');
      await expectMissing(page, url, own.base + '/attempts/' + other.attempt.id, 'attempt_not_found');
      await page.goto(url + '/#' + own.path.slice(1) + '/findings/' + other.question.id);
      await expect(page.getByRole('alert').filter({ hasText: 'This submitted finding is unavailable.' })).toBeVisible();
      await expect(finding).toHaveCount(0);
      const finish = { command: 'finish_block', decision_key: own.saved.decision_key,
        session_revision: own.saved.session_revision, block_id: other.block.id };
      await expectMissing(page, url, other.coach, 'enrollment_not_found', 'POST', finish);
      await expectMissing(page, url, own.coach, 'block_not_found', 'POST', finish);
    }
    expect(learnerState(databasePath)).toBe(before);
  });
