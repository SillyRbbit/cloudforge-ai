import { expect, test, type APIResponse, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';

// These credentials are test fixtures only. Run against a disposable database.
const owner = {
  email: process.env.TEST_OWNER_EMAIL ?? 'owner@cloudforge.test',
  password: process.env.TEST_OWNER_PASSWORD ?? 'CloudForge-test-only-2026!',
  display_name: 'CloudForge Test Owner',
};
const base = process.env.TEST_BASE_URL ?? 'http://127.0.0.1:3001';
const origin = new URL(base).origin;

type Session = {
  user: null | { id: string; email: string; display_name: string };
  csrf_token: string;
  setup_required: boolean;
};
type Attempt = {
  id: string;
  lesson_id: string;
  lesson_title: string;
  lesson_revision: number;
  status: 'in_progress' | 'submitted' | 'expired';
  revision: number;
  started_at: string;
  deadline_at: string;
  server_now: string;
  score: number | null;
  total: number;
  questions: {
    id: string;
    prompt: string;
    options: { id: string; text: string }[];
    selected_option_id: string | null;
  }[];
  review: null | {
    item_id: string;
    correct: boolean;
    correct_option_id: string;
    explanation: string;
  }[];
};
type PlanEntry = {
  id: string;
  lesson_id: string;
  title: string;
  estimated_minutes: number;
  scheduled_date: string;
  completed: boolean;
  skipped: boolean;
};
type StudyPlan = {
  revision: number;
  weekly_minutes: number;
  start_date: string;
  entries: PlanEntry[];
  remaining_minutes: number;
  warnings: string[];
};

async function session(page: Page): Promise<Session> {
  const response = await page.request.get('/api/v1/auth/session');
  expect(response.status()).toBe(200);
  expect(response.headers()['cache-control']).toContain('no-store');
  return response.json();
}

async function mutation(
  page: Page,
  method: 'post' | 'put' | 'patch',
  path: string,
  data: object,
  extraHeaders: Record<string, string> = {},
): Promise<APIResponse> {
  const current = await session(page);
  return page.request[method](`/api/v1${path}`, {
    data,
    headers: { Origin: origin, 'X-CSRF-Token': current.csrf_token, ...extraHeaders },
  });
}

async function loginViaUI(page: Page) {
  await page.goto('/');
  await page.getByLabel('Email', { exact: true }).fill(owner.email);
  await page.getByLabel('Password', { exact: true }).fill(owner.password);
  const responsePromise = page.waitForResponse(
    response => response.url().endsWith('/api/v1/auth/login') && response.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  expect((await responsePromise).status()).toBe(200);
  await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeEnabled();
}

async function loginViaAPI(page: Page) {
  const response = await mutation(page, 'post', '/auth/login', {
    email: owner.email,
    password: owner.password,
  });
  expect(response.status()).toBe(200);
}

function expectPrivateAnswerFieldsAbsent(value: unknown) {
  if (!value || typeof value !== 'object') return;
  for (const [key, child] of Object.entries(value)) {
    expect(['correct_option_id', 'explanation', 'answer_key', 'correct_answer']).not.toContain(key);
    expectPrivateAnswerFieldsAbsent(child);
  }
}

const serviceLesson = 'cka-service-selectors';
const lessonIds = ['cka-contexts', 'cka-rbac', 'cka-deployments', serviceLesson, 'cka-storage', 'cka-troubleshooting'];

async function openLesson(page: Page, lessonId: string) {
  await page.getByRole('button', { name: 'Lessons', exact: true }).click();
  await page.getByTestId(`lesson-${lessonId}`).getByRole('button', { name: 'Open lesson', exact: true }).click();
}

async function capture(page: Page, name: string) {
  await mkdir('work', { recursive: true });
  await page.screenshot({ path: `work/${name}.png`, fullPage: true, animations: 'disabled' });
}

async function newAttempt(page: Page, lessonId = serviceLesson) {
  const response = await mutation(page, 'post', '/attempts', { lesson_id: lessonId }, { 'Idempotency-Key': crypto.randomUUID() });
  expect(response.ok()).toBeTruthy();
  const attempt = (await response.json()) as Attempt;
  expect(attempt.status).toBe('in_progress');
  expect(attempt.questions).toHaveLength(5);
  expect(attempt.lesson_id).toBe(lessonId);
  expect(attempt.score).toBeNull();
  expect(attempt.review).toBeNull();
  expectPrivateAnswerFieldsAbsent(attempt);
  return attempt;
}

test.describe('CloudForge learning slices against a disposable database', () => {
  test.describe.configure({ mode: 'serial' });

  test('owner creates an account, saves lesson completion, and signs out', async ({ page, playwright }) => {
    const initial = await session(page);
    expect(initial.setup_required, 'Use a fresh disposable test database; never a personal account database.').toBe(true);
    expect(initial.user).toBeNull();

    await page.goto('/');
    await page.getByLabel('Display name', { exact: true }).fill(owner.display_name);
    await page.getByLabel('Email', { exact: true }).fill(owner.email);
    await page.getByLabel('Password', { exact: true }).fill(owner.password);
    const setupPromise = page.waitForResponse(
      response => response.url().endsWith('/api/v1/auth/setup') && response.request().method() === 'POST',
    );
    await page.getByRole('button', { name: 'Create account', exact: true }).click();
    expect((await setupPromise).ok()).toBeTruthy();
    await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeEnabled();
    expect((await session(page)).user?.email).toBe(owner.email);

    const cookie = (await page.context().cookies()).find(cookie => cookie.name === 'cf_session');
    expect(cookie?.httpOnly).toBe(true);
    expect(cookie?.sameSite).toBe('Strict');

    await openLesson(page, serviceLesson);
    const savePromise = page.waitForResponse(
      response => response.url().endsWith(`/api/v1/lessons/${serviceLesson}/completion`) && response.request().method() === 'PUT',
    );
    await page.getByRole('button', { name: 'Mark lesson complete', exact: true }).click();
    expect((await savePromise).status()).toBe(200);
    await expect(page.getByRole('button', { name: 'Mark lesson incomplete', exact: true })).toBeVisible();
    await page.reload();
    await openLesson(page, serviceLesson);
    await expect(page.getByRole('button', { name: 'Mark lesson incomplete', exact: true })).toBeVisible();
    const progress = await page.request.get('/api/v1/progress').then(response => response.json());
    expect(progress.lesson_completed).toBe(true);
    await openLesson(page, serviceLesson);
    expect(progress.completed_at).toBeTruthy();
    expect(progress.attempt_count).toBe(0);
    expect(progress.best_score).toBeNull();
    expect(progress.practical_evidence).toBe('not_assessed');

    await page.getByRole('button', { name: 'Sign out', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
    const replay = await playwright.request.newContext({
      baseURL: base,
      extraHTTPHeaders: { Cookie: `cf_session=${cookie!.value}` },
    });
    expect((await replay.get('/api/v1/progress')).status()).toBe(401);
    await replay.dispose();
  });

  test('real practice autosaves and restores answers without exposing scoring keys', async ({ page }) => {
    await loginViaUI(page);
    const progress = await page.request.get('/api/v1/progress').then(response => response.json());
    expect(progress.lesson_completed).toBe(true);
    await page.getByRole('button', { name: 'Practice', exact: true }).click();
    const startPromise = page.waitForResponse(
      response => response.url().endsWith('/api/v1/attempts') && response.request().method() === 'POST',
    );
    await page.getByRole('button', { name: 'Start practice', exact: true }).click();
    const activeResponse = await startPromise;
    expect(activeResponse.ok()).toBeTruthy();
    expect(activeResponse.headers()['cache-control']).toContain('no-store');
    const active = (await activeResponse.json()) as Attempt;
    expect(active.questions).toHaveLength(5);
    expect(active.score).toBeNull();
    expect(active.review).toBeNull();
    expectPrivateAnswerFieldsAbsent(active);

    const choice = active.questions[0].options[0];
    const savedPromise = page.waitForResponse(
      response => response.url().includes(`/responses/${active.questions[0].id}`) && response.request().method() === 'PUT',
    );
    await page.getByRole('radio', { name: choice.text, exact: true }).check();
    expect((await savedPromise).status()).toBe(200);
    await page.reload();
    await page.getByRole('button', { name: 'Practice', exact: true }).click();
    await page.getByRole('button', { name: 'Go to question 1, answered', exact: true }).click();
    await expect(page.getByRole('radio', { name: choice.text, exact: true })).toBeChecked();
    const restored = (await page.request.get(`/api/v1/attempts/${active.id}`).then(response => response.json())) as Attempt;
    expect(restored.deadline_at).toBe(active.deadline_at);
    expect(restored.questions[0].selected_option_id).toBe(choice.id);
    expectPrivateAnswerFieldsAbsent(restored);
    for (let index = 0; index < 4; index++) {
      await page.getByRole('button', { name: 'Next question', exact: true }).click();
      await expect(page.getByRole('heading', { name: `Question ${index + 2} of 5`, exact: true })).toBeVisible();
    }
    const beforeSubmit = await page.request.get(`/api/v1/attempts/${active.id}`).then(response => response.json());
    expect(beforeSubmit.status).toBe('in_progress');
    expect(beforeSubmit.score).toBeNull();
    expect(beforeSubmit.review).toBeNull();
    const submittedPromise = page.waitForResponse(
      response => response.url().endsWith(`/attempts/${active.id}/submit`) && response.request().method() === 'POST',
    );
    await page.getByRole('button', { name: 'Submit answers', exact: true }).click();
    const submitted = (await (await submittedPromise).json()) as Attempt;
    expect(submitted.status).toBe('submitted');
    expect(submitted.score).toBe(submitted.review!.filter(item => item.correct).length);
    for (const question of submitted.questions.filter(question => question.selected_option_id === null)) {
      expect(submitted.review!.find(item => item.item_id === question.id)?.correct).toBe(false);
    }
    await expect(page.getByRole('heading', { name: 'Practice results', exact: true })).toBeVisible();
    const repeat = await mutation(page, 'post', `/attempts/${active.id}/submit`, {});
    expect((await repeat.json()).score).toBe(submitted.score);
    const after = await page.request.get('/api/v1/progress').then(response => response.json());
    expect(after.attempt_count).toBe(1);
    expect(after.latest_attempt.id).toBe(active.id);
    expect(after.practical_evidence).toBe('not_assessed');
  });

  test('server computes correct, wrong, and blank scores and rejects stale answer writes', async ({ page }) => {
    await loginViaAPI(page);
    const initial = await page.request.get('/api/v1/progress').then(response => response.json());
    const publishedReview = initial.latest_attempt as Attempt;
    expect(publishedReview.review).toHaveLength(5);
    // Learn keys only from an already submitted practice review, just as a learner can.
    const releasedKeys = new Map(publishedReview.review!.map(item => {
      const question = publishedReview.questions.find(question => question.id === item.item_id)!;
      return [question.prompt, question.options.find(option => option.id === item.correct_option_id)!.text];
    }));

    for (const mode of ['correct', 'wrong', 'blank'] as const) {
      let active = await newAttempt(page);
      const duplicate = await newAttempt(page);
      expect(duplicate.id).toBe(active.id);
      if (mode !== 'blank') {
        for (const question of active.questions) {
          const correct = question.options.find(option => option.text === releasedKeys.get(question.prompt))?.id;
          expect(correct).toBeTruthy();
          const selected = mode === 'correct' ? correct! : question.options.find(option => option.id !== correct)!.id;
          const priorRevision = active.revision;
          const saved = await mutation(page, 'put', `/attempts/${active.id}/responses/${question.id}`, {
            option_id: selected,
            revision: priorRevision,
          });
          expect(saved.status()).toBe(200);
          active = (await saved.json()) as Attempt;
          expect(active.revision).toBe(priorRevision + 1);
          expectPrivateAnswerFieldsAbsent(active);
          const stale = await mutation(page, 'put', `/attempts/${active.id}/responses/${question.id}`, {
            option_id: null,
            revision: priorRevision,
          });
          expect(stale.status()).toBe(409);
        }
      }
      // Even a malicious client-supplied score may never override server scoring.
      let submitted = await mutation(page, 'post', `/attempts/${active.id}/submit`, { score: 999 });
      if (submitted.status() === 422) submitted = await mutation(page, 'post', `/attempts/${active.id}/submit`, {});
      expect(submitted.status()).toBe(200);
      const scored = (await submitted.json()) as Attempt;
      expect(scored.score).toBe(mode === 'correct' ? 5 : 0);
      const late = await mutation(page, 'put', `/attempts/${active.id}/responses/${active.questions[0].id}`, {
        option_id: null,
        revision: scored.revision,
      });
      expect(late.status()).toBe(409);
    }
    const progress = await page.request.get('/api/v1/progress').then(response => response.json());
    expect(progress.attempt_count).toBe(initial.attempt_count + 3);
    expect(progress.best_score).toBe(5);
    expect(progress.practical_evidence).toBe('not_assessed');
  });

  test('mutations require CSRF and same-origin access; second setup is closed', async ({ page }) => {
    await loginViaAPI(page);
    const current = await session(page);
    const noToken = await page.request.put('/api/v1/lesson/completion', {
      data: { completed: false }, headers: { Origin: origin },
    });
    expect(noToken.status()).toBe(403);
    const foreignOrigin = await page.request.put('/api/v1/lesson/completion', {
      data: { completed: false },
      headers: { Origin: 'https://untrusted.example', 'X-CSRF-Token': current.csrf_token },
    });
    expect(foreignOrigin.status()).toBe(403);
    const secondSetup = await mutation(page, 'post', '/auth/setup', {
      ...owner, email: 'second@cloudforge.test',
    });
    expect([403, 409]).toContain(secondSetup.status());
    const unknownAttempt = await page.request.get('/api/v1/attempts/00000000-0000-0000-0000-000000000000');
    expect(unknownAttempt.status()).toBe(404);
    expect((await page.request.get('/api/v1/progress').then(response => response.json())).lesson_completed).toBe(true);
  });

  test('six lessons are browsable and a second lesson keeps its own practice and progress', async ({ page }) => {
    await loginViaUI(page);
    await page.getByRole('button', { name: 'Lessons', exact: true }).click();
    const catalogResponse = await page.request.get('/api/v1/lessons');
    expect(catalogResponse.status()).toBe(200);
    const catalog = (await catalogResponse.json()).lessons;
    expect(catalog.map((lesson: { id: string }) => lesson.id)).toEqual(lessonIds);
    expectPrivateAnswerFieldsAbsent(catalog);
    for (const lesson of catalog) {
      expect(lesson.question_count).toBe(5);
      await expect(page.getByTestId(`lesson-${lesson.id}`)).toBeVisible();
      await expect(page.getByTestId(`lesson-${lesson.id}`).getByRole('button', { name: 'Open lesson', exact: true })).toBeVisible();
    }
    await capture(page, 'slice2-lesson-catalog');
    const untouched = catalog.find((lesson: { id: string }) => lesson.id === 'cka-storage');
    expect(untouched.completed).toBe(false);
    expect(untouched.attempt_count).toBe(0);
    const previous = await page.request.get('/api/v1/progress').then(response => response.json());
    const servicePrompts = new Set((previous.latest_attempt as Attempt).questions.map(question => question.prompt));

    const target = 'cka-contexts';
    await openLesson(page, target);
    const completePromise = page.waitForResponse(response =>
      response.url().endsWith(`/api/v1/lessons/${target}/completion`) && response.request().method() === 'PUT');
    await page.getByRole('button', { name: 'Mark lesson complete', exact: true }).click();
    expect((await completePromise).status()).toBe(200);
    await expect(page.getByRole('button', { name: 'Mark lesson incomplete', exact: true })).toBeEnabled();
    await page.getByRole('button', { name: 'Practice', exact: true }).click();
    const startedPromise = page.waitForResponse(response =>
      response.url().endsWith('/api/v1/attempts') && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Start practice', exact: true }).click();
    const startedResponse = await startedPromise;
    const active = (await startedResponse.json()) as Attempt;
    expect(active.lesson_id).toBe(target);
    expectPrivateAnswerFieldsAbsent(active);
    expect(active.questions.every(question => !servicePrompts.has(question.prompt))).toBe(true);
    const idempotencyKey = startedResponse.request().headers()['idempotency-key'];
    expect(idempotencyKey).toBeTruthy();
    const changedLesson = await mutation(page, 'post', '/attempts', { lesson_id: serviceLesson }, {
      'Idempotency-Key': idempotencyKey,
    });
    expect(changedLesson.status()).toBe(409);
    const choice = active.questions[0].options[0];
    const savedPromise = page.waitForResponse(response =>
      response.url().includes(`/responses/${active.questions[0].id}`) && response.request().method() === 'PUT');
    await page.getByRole('radio', { name: choice.text, exact: true }).check();
    expect((await savedPromise).status()).toBe(200);
    await page.reload();
    await expect(page.getByRole('button', { name: 'Go to question 1, answered', exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Go to question 1, answered', exact: true }).click();
    await expect(page.getByRole('radio', { name: choice.text, exact: true })).toBeChecked();
    const restored = await page.request.get(`/api/v1/attempts/${active.id}`).then(response => response.json());
    expect(restored.lesson_id).toBe(target);
    expect(restored.deadline_at).toBe(active.deadline_at);
    await page.getByRole('button', { name: 'Go to question 5, unanswered', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Question 5 of 5', exact: true })).toBeVisible();
    expect((await page.request.get(`/api/v1/attempts/${active.id}`).then(response => response.json())).status).toBe('in_progress');
    const submittedPromise = page.waitForResponse(response =>
      response.url().endsWith(`/attempts/${active.id}/submit`) && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Submit answers', exact: true }).click();
    const result = (await (await submittedPromise).json()) as Attempt;
    expect(result.lesson_id).toBe(target);
    expect(result.status).toBe('submitted');
    await expect(page.getByRole('heading', { name: 'Practice results', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeEnabled();
    await page.getByRole('button', { name: 'Sign out', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
    await loginViaUI(page);
    const after = await page.request.get('/api/v1/lessons').then(response => response.json());
    const contexts = after.lessons.find((lesson: { id: string }) => lesson.id === target);
    const services = after.lessons.find((lesson: { id: string }) => lesson.id === serviceLesson);
    expect(contexts.completed).toBe(true);
    expect(contexts.attempt_count).toBe(1);
    expect(contexts.best_score).toBe(result.score);
    expect(services.completed).toBe(true);
    expect(services.attempt_count).toBe(4);
    expect(after.lessons.find((lesson: { id: string }) => lesson.id === 'cka-storage').completed).toBe(false);
    const progress = await page.request.get('/api/v1/progress').then(response => response.json());
    expect(progress.completed_lessons).toBe(2);
    expect(progress.total_lessons).toBe(6);
    expect(progress.available_questions).toBe(30);
    expect(progress.practical_evidence).toBe('not_assessed');
    await openLesson(page, target);
    await expect(page.getByRole('button', { name: 'Mark lesson incomplete', exact: true })).toBeVisible();
  });

  test('objective map distinguishes official domain weights from partial self-reported coverage', async ({ page }) => {
    await loginViaAPI(page);
    await page.goto('/');
    await page.getByRole('button', { name: 'Objective map', exact: true }).click();
    const response = await page.request.get('/api/v1/objectives');
    expect(response.status()).toBe(200);
    const map = await response.json();
    expect(map.domains).toHaveLength(5);
    expect(Object.fromEntries(map.domains.map((domain: { id: string; weight_percent: number }) =>
      [domain.id, domain.weight_percent]))).toEqual({ cluster: 25, workloads: 15, networking: 20, storage: 10, troubleshooting: 30 });
    expect(map.scope).toMatch(/partial|starter/i);
    expect(map.source_url).toMatch(/^https:\/\//);
    for (const domain of map.domains) {
      await expect(page.getByRole('heading', { name: domain.title, exact: true })).toBeVisible();
      await expect(page.getByText(`${domain.weight_percent}% exam weight`, { exact: true })).toBeVisible();
      expect(domain.objectives.some((objective: { status: string }) => objective.status === 'not_covered')).toBe(true);
      for (const objective of domain.objectives) {
        if (objective.lesson_ids.length === 0) {
          expect(objective.status).toBe('not_covered');
          expect(objective.total_lessons).toBe(0);
        }
        for (const lessonId of objective.lesson_ids) expect(lessonIds).toContain(lessonId);
      }
    }
    expect(await page.getByText('Not covered', { exact: true }).count()).toBeGreaterThanOrEqual(5);
    await expect(page.locator('main')).toContainText(/not.*(mastery|readiness)|self.report|studied/i);
    await capture(page, 'slice2-objective-map');
  });

  test('study plan budgets, manual edits, conflicts, and explicit regeneration persist correctly', async ({ page }) => {
    await loginViaUI(page);
    await page.getByRole('button', { name: 'Study plan', exact: true }).click();
    const before = await page.request.get('/api/v1/study-plan').then(response => response.json());
    expect(before.plan).toBeNull();
    const startDate = '2030-01-07';
    await page.getByLabel('Weekly study time (minutes)', { exact: true }).fill('30');
    await page.getByLabel('Plan start date', { exact: true }).fill(startDate);
    const createdPromise = page.waitForResponse(response =>
      response.url().endsWith('/api/v1/study-plan') && response.request().method() === 'PUT');
    await page.getByRole('button', { name: 'Create study plan', exact: true }).click();
    const createdResponse = await createdPromise;
    expect(createdResponse.status()).toBe(200);
    const initial = (await createdResponse.json()).plan as StudyPlan;
    expect(initial.weekly_minutes).toBe(30);
    expect(initial.start_date).toBe(startDate);
    expect(initial.entries.map(entry => entry.lesson_id)).toEqual(lessonIds);
    expect(new Set(initial.entries.map(entry => entry.scheduled_date)).size).toBe(6);
    const budgets = new Map<number, number>();
    for (const entry of initial.entries) {
      expect(entry.estimated_minutes).toBeLessThanOrEqual(30);
      if (!entry.completed && !entry.skipped) {
        const bucket = Math.floor((Date.parse(entry.scheduled_date) - Date.parse(startDate)) / (7 * 86_400_000));
        expect(bucket).toBeGreaterThanOrEqual(0);
        budgets.set(bucket, (budgets.get(bucket) ?? 0) + entry.estimated_minutes);
      }
    }
    for (const cost of budgets.values()) expect(cost).toBeLessThanOrEqual(30);
    expect(initial.remaining_minutes).toBe(initial.entries.filter(entry => !entry.completed && !entry.skipped)
      .reduce((sum, entry) => sum + entry.estimated_minutes, 0));

    const target = initial.entries.find(entry => entry.lesson_id === 'cka-rbac')!;
    const row = page.getByTestId(`plan-entry-${target.lesson_id}`);
    await expect(row).toBeVisible();
    await capture(page, 'slice2-study-plan');
    const dateLabel = `Scheduled date for ${target.title}`;
    const customDate = '2030-02-04';
    await row.getByLabel(dateLabel, { exact: true }).fill(customDate);
    const dateSavePromise = page.waitForResponse(response =>
      response.url().endsWith(`/study-plan/entries/${target.id}`) && response.request().method() === 'PATCH');
    await row.getByRole('button', { name: 'Save date', exact: true }).click();
    expect((await dateSavePromise).status()).toBe(200);
    const skipPromise = page.waitForResponse(response =>
      response.url().endsWith(`/study-plan/entries/${target.id}`) && response.request().method() === 'PATCH');
    await row.getByRole('button', { name: 'Skip', exact: true }).click();
    const skipped = (await (await skipPromise).json()).plan as StudyPlan;
    expect(skipped.entries.find(entry => entry.lesson_id === target.lesson_id)?.skipped).toBe(true);
    expect(skipped.remaining_minutes).toBe(initial.remaining_minutes - target.estimated_minutes);
    await page.reload();
    await page.getByRole('button', { name: 'Study plan', exact: true }).click();
    await expect(row.getByLabel(dateLabel, { exact: true })).toHaveValue(customDate);
    await expect(row.getByRole('button', { name: 'Include in plan', exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Sign out', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
    await loginViaUI(page);
    await page.getByRole('button', { name: 'Study plan', exact: true }).click();
    await expect(row.getByLabel(dateLabel, { exact: true })).toHaveValue(customDate);
    await expect(row.getByRole('button', { name: 'Include in plan', exact: true })).toBeVisible();

    // Simulate another tab editing the same plan, then attempt a stale UI save.
    const current = (await page.request.get('/api/v1/study-plan').then(response => response.json())).plan as StudyPlan;
    const externalDate = '2030-02-05';
    const external = await mutation(page, 'patch', `/study-plan/entries/${target.id}`, {
      revision: current.revision, scheduled_date: externalDate,
    });
    expect(external.status()).toBe(200);
    await row.getByLabel(dateLabel, { exact: true }).fill('2030-02-06');
    const conflictPromise = page.waitForResponse(response =>
      response.url().endsWith(`/study-plan/entries/${target.id}`) && response.request().method() === 'PATCH');
    await row.getByRole('button', { name: 'Save date', exact: true }).click();
    expect((await conflictPromise).status()).toBe(409);
    await expect(page.getByRole('alert').filter({ hasText: 'Your edit was not applied' })).toBeVisible();
    await page.getByRole('button', { name: 'Refresh plan', exact: true }).click();
    await expect(row.getByLabel(dateLabel, { exact: true })).toHaveValue(externalDate);
    const afterConflict = (await page.request.get('/api/v1/study-plan').then(response => response.json())).plan as StudyPlan;
    expect(afterConflict.entries.find(entry => entry.id === target.id)?.scheduled_date).toBe(externalDate);

    await page.getByRole('button', { name: 'Regenerate plan', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Confirm regeneration', exact: true })).toBeVisible();
    const pending = (await page.request.get('/api/v1/study-plan').then(response => response.json())).plan as StudyPlan;
    expect(pending.revision).toBe(afterConflict.revision);
    expect(pending.entries.find(entry => entry.id === target.id)?.skipped).toBe(true);
    const regeneratePromise = page.waitForResponse(response =>
      response.url().endsWith('/api/v1/study-plan') && response.request().method() === 'PUT');
    await page.getByRole('button', { name: 'Confirm regeneration', exact: true }).click();
    const regeneratedResponse = await regeneratePromise;
    expect(regeneratedResponse.status()).toBe(200);
    const regenerated = (await regeneratedResponse.json()).plan as StudyPlan;
    expect(regenerated.revision).toBeGreaterThan(afterConflict.revision);
    expect(regenerated.entries.every(entry => !entry.skipped)).toBe(true);
    expect(regenerated.entries.map(entry => [entry.lesson_id, entry.scheduled_date]))
      .toEqual(initial.entries.map(entry => [entry.lesson_id, entry.scheduled_date]));
    await page.reload();
    const saved = (await page.request.get('/api/v1/study-plan').then(response => response.json())).plan as StudyPlan;
    expect(saved).toEqual(regenerated);
  });

  test('learner views remain usable on narrow screens and keyboard entry works', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    await loginViaAPI(page);
    await page.goto('/');
    await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeEnabled();
    await page.keyboard.press('Tab');
    await expect(page.getByRole('link', { name: 'Skip to main content', exact: true })).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page.locator('main')).toBeFocused();
    for (const width of [1440, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 1000 });
      for (const screen of ['Dashboard', 'Lessons', 'Practice', 'Objective map', 'Study plan']) {
        await page.getByRole('button', { name: screen, exact: true }).click();
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      }
    }
    await capture(page, 'slice2-study-plan-mobile');
    expect(errors).toEqual([]);
  });
});
