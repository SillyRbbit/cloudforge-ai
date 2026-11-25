import { devices, expect, test, type APIResponse, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { readFileSync } from 'node:fs';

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
  pack_revision: number;
  status: 'in_progress' | 'submitted' | 'expired';
  revision: number;
  started_at: string;
  deadline_at: string;
  server_now: string;
  submitted_at: string | null;
  score: number | null;
  total: number;
  questions: {
    id: string;
    item_id: string;
    item_revision: number;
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
  source_attempt_id: string | null;
  lesson_id: string;
  title: string;
  estimated_minutes: number;
  scheduled_date: string;
  completed: boolean;
  skipped: boolean;
};
type PracticeHistory = {
  attempts: {
    id: string;
    lesson_id: string;
    lesson_title: string;
    status: 'submitted' | 'expired';
    submitted_at: string;
    score: number;
    total: number;
  }[];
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
const networkPolicyLesson = 'cka-network-policy';
const applicationLesson = 'cka-application-configuration';
const coursePack = JSON.parse(readFileSync('services/api/cloudforge/content_packs/cka-starter-v4.json', 'utf8'));
const lessonIds: string[] = coursePack.lessons.map((lesson: { id: string }) => lesson.id);

async function openLesson(page: Page, lessonId: string) {
  await page.getByRole('button', { name: 'Lessons', exact: true }).click();
  await page.getByTestId(`lesson-${lessonId}`).getByRole('button', { name: 'Open lesson', exact: true }).click();
}

async function capture(page: Page, name: string, fullPage = true) {
  await mkdir('work', { recursive: true });
  await page.screenshot({ path: `work/${name}.png`, fullPage, animations: 'disabled' });
}

async function jumpToScheduledReview(page: Page, attemptId: string, screenshotName: string) {
  const archive = page.getByTestId(`archived-attempt-${attemptId}`);
  await expect(archive).toBeVisible();
  await page.evaluate(() => window.scrollTo({ top: 0, left: 0, behavior: 'instant' }));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
  await archive.getByRole('button', { name: 'View scheduled review', exact: true }).click();
  const target = page.getByTestId(`plan-review-${attemptId}`);
  // Assertions never scroll a destination into view. No click, fill, or scroll on the plan
  // may precede these checks or this viewport-only screenshot.
  await expect(target).toBeInViewport({ ratio: 0.75 });
  await expect(target).toBeFocused();
  await capture(page, screenshotName, false);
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


type ManifestResult = {
  id: string;
  label: string;
  manifest: string;
  score: number;
  total: number;
  exercise_revision: number;
  grader_revision: number;
  diagnostic: string | null;
  feedback: { id: string; label: string; passed: boolean; message: string }[];
};

const exerciseId = 'cka-network-policy-ingress';
const configExercise = 'cka-configmap-deployment';
const configRequirements = ['configmap', 'environment', 'key', 'namespace', 'reference', 'resources'];
const secretExercise = 'cka-secret-deployment';
const secretRequirements = ['environment', 'key', 'namespace', 'reference', 'resources', 'secret'];
const syntheticValue = 'cloudforge-demo-only';
const configMapDocument = `apiVersion: v1
kind: ConfigMap
metadata: {name: app-settings, namespace: study}
data: {LOG_LEVEL: info}`;
const deploymentDocument = `apiVersion: apps/v1
kind: Deployment
metadata: {name: api, namespace: study}
spec:
  selector: {matchLabels: {app: api}}
  template:
    metadata: {labels: {app: api, part: example}}
    spec:
      containers:
        - name: api
          image: example.invalid/api:test
          env:
            - name: APP_LOG_LEVEL
              valueFrom: {configMapKeyRef: {name: app-settings, key: LOG_LEVEL}}`;
const canonicalManifest = `apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-api-clients
  namespace: study
spec:
  podSelector:
    matchLabels: {app: api}
  policyTypes: [Ingress]
  ingress:
    - from:
        - podSelector:
            matchLabels: {role: client}
      ports:
        - protocol: TCP
          port: 8080
`;
const equivalentManifest = `# The default protocol is TCP and this policy selects only ingress.
kind: NetworkPolicy
metadata: {namespace: study, name: allow-clients-another-way}
apiVersion: networking.k8s.io/v1
spec:
  ingress:
    - ports: [{port: 8080}]
      from:
        - podSelector:
            matchExpressions: [{key: role, operator: In, values: [client]}]
  podSelector:
    matchExpressions: [{key: app, operator: In, values: [api]}]
`;

async function checkManifest(
  page: Page,
  manifest: string,
  id = exerciseId,
  requirements = ['direction', 'ports', 'resource', 'sources', 'target'],
): Promise<ManifestResult> {
  await page.getByRole('textbox', { name: 'YAML manifest', exact: true }).fill(manifest);
  const responsePromise = page.waitForResponse(response =>
    response.url().endsWith(`/exercises/${id}/check`) && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Check manifest', exact: true }).click();
  const response = await responsePromise;
  expect(response.ok()).toBeTruthy();
  const result = (await response.json()) as ManifestResult;
  expect(result.label).toBe('manifest checked');
  expect(result.manifest).toBe(manifest);
  expect(result.total).toBe(requirements.length);
  expect(result.exercise_revision).toBe(1);
  expect(result.grader_revision).toBe(1);
  expect(result.feedback.map(item => item.id).sort()).toEqual(requirements);
  expect(result.score).toBe(result.feedback.filter(item => item.passed).length);
  const panel = page.getByTestId('exercise-result');
  await expect(panel.getByText('manifest checked', { exact: true })).toBeVisible();
  for (const item of result.feedback) {
    const row = panel.getByTestId(`feedback-${item.id}`);
    expect(item.message.trim().length).toBeGreaterThan(0);
    await expect(row).toContainText(item.label);
    await expect(row).toContainText(item.message);
    await expect(row).toContainText(item.passed ? 'Met' : 'Needs attention');
  }
  return result;
}

test.describe('CloudForge learning slices against a disposable database', () => {
  test.describe.configure({ mode: 'serial' });

  test('owner creates an account, saves lesson completion, signs out and signs back in', { tag: '@smoke' }, async ({ page, playwright }) => {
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

    await loginViaUI(page);
    await expect(page.getByTestId('dashboard-coach')).toBeEnabled();
    expect((await session(page)).user?.email).toBe(owner.email);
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

  test('the active lesson catalog is browsable and a second lesson keeps its own practice and progress', async ({ page }) => {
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
    expect(progress.total_lessons).toBe(catalog.length);
    expect(progress.available_questions).toBe(catalog.reduce((sum: number, lesson: { question_count: number }) => sum + lesson.question_count, 0));
    expect(progress.practical_evidence).toBe('not_assessed');
    await openLesson(page, target);
    await expect(page.getByRole('button', { name: 'Mark lesson incomplete', exact: true })).toBeVisible();
  });

  test('official objective map separates authored coverage, supporting material, gaps and learning on desktop and mobile', async ({ page }) => {
    await loginViaAPI(page);
    await page.goto('/');
    await page.getByRole('button', { name: 'Objective map', exact: true }).click();
    const response = await page.request.get('/api/v1/objectives');
    expect(response.status()).toBe(200);
    const map = await response.json();
    const pinnedSource = 'https://github.com/cncf/curriculum/blob/f5ab45e0ed85cb38a23252a71eb05891e513da66/CKA_Curriculum_v1.37.pdf';
    expect(map.curriculum_revision).toBe('v1.37');
    expect(map.pack_revision).toBe(4);
    expect(map.source_url).toBe(pinnedSource);
    expect(map.scope).toMatch(/curriculum|instruction|practical/i);
    const domainExpectations = {
      cluster: { weight: 25, count: 8 }, workloads: { weight: 15, count: 5 },
      networking: { weight: 20, count: 6 }, storage: { weight: 10, count: 3 },
      troubleshooting: { weight: 30, count: 5 },
    };
    expect(map.domains.map((domain: { id: string }) => domain.id)).toEqual(Object.keys(domainExpectations));
    const objectives = map.domains.flatMap((domain: { objectives: object[] }) => domain.objectives);
    expect(objectives).toHaveLength(27);
    expect(new Set(objectives.map((objective: { id: string }) => objective.id)).size).toBe(27);
    // Existing objectives keep their published direct counts. Pack 4 fills each prior gap with one lesson and five questions.
    const directCounts: Record<string, [number, number]> = {
      'cluster-01': [1, 6], 'workloads-01': [1, 3], 'workloads-02': [1, 5], 'workloads-04': [1, 2],
      'networking-02': [1, 5], 'networking-03': [1, 3],
      'storage-01': [1, 1], 'storage-02': [1, 1], 'storage-03': [1, 3],
      'troubleshooting-04': [1, 2], 'troubleshooting-05': [1, 2],
    };
    expect(objectives.filter((objective: { coverage: string }) => objective.coverage === 'gap')).toHaveLength(0);
    const labels = { lesson_and_practice: 'Lesson + practice', lesson_only: 'Lesson only', practice_only: 'Practice only', gap: 'Gap' };
    for (const domain of map.domains) {
      const expected = domainExpectations[domain.id as keyof typeof domainExpectations];
      expect(domain.weight_percent).toBe(expected.weight);
      expect(domain.objectives.map((objective: { id: string }) => objective.id)).toEqual(
        Array.from({ length: expected.count }, (_, i) => `${domain.id}-${String(i + 1).padStart(2, '0')}`),
      );
      await expect(page.getByRole('heading', { name: domain.title, exact: true })).toBeVisible();
      await expect(page.getByText(`${domain.weight_percent}% exam weight`, { exact: true })).toBeVisible();
      for (const objective of domain.objectives) {
        const row = page.getByTestId(`objective-${objective.id}`);
        await expect(row.getByRole('heading', { name: objective.title, exact: true })).toBeVisible();
        expect(objective.lesson_count).toBe(objective.lesson_ids.length);
        const counts: Record<string, number> = { 'networking-02': 1, 'workloads-02': 2, 'troubleshooting-05': 1 };
        expect(objective.exercise_count).toBe(counts[objective.id] ?? 0);
        expect(objective.exercises).toHaveLength(objective.exercise_count);
        if (objective.id === 'troubleshooting-05') {
          await expect(row.getByLabel('Troubleshooting case coverage', { exact: true })).toContainText('1 troubleshooting case');
        } else {
          await expect(row.getByLabel('Configuration exercise coverage', { exact: true })).toContainText(
            `${objective.exercise_count} configuration exercise${objective.exercise_count === 1 ? '' : 's'}`,
          );
        }
        expect([objective.lesson_count, objective.question_count]).toEqual(directCounts[objective.id] ?? [1, 5]);
        const expectedCoverage = objective.lesson_count ? (objective.question_count ? 'lesson_and_practice' : 'lesson_only')
          : objective.question_count ? 'practice_only' : 'gap';
        expect(objective.coverage).toBe(expectedCoverage);
        await expect(row.getByText(labels[expectedCoverage], { exact: true })).toBeVisible();
        await expect(row.getByLabel('Direct authored content', { exact: true })).toContainText(`${objective.lesson_count} ${objective.lesson_count === 1 ? 'lesson' : 'lessons'}`);
        await expect(row.getByLabel('Direct authored content', { exact: true })).toContainText(`${objective.question_count} ${objective.question_count === 1 ? 'question' : 'questions'}`);
        await expect(row).toContainText('Your learning');
        for (const lessonId of objective.lesson_ids) {
          expect(lessonIds).toContain(lessonId);
          await expect(page.getByTestId(`objective-lesson-${objective.id}-${lessonId}`)).toBeVisible();
        }
        for (const lessonId of objective.supporting_lesson_ids) {
          expect(lessonIds).toContain(lessonId);
          await expect(page.getByTestId(`objective-supporting-lesson-${objective.id}-${lessonId}`)).toBeVisible();
        }
        if (objective.coverage === 'gap') {
          expect(objective.lesson_count).toBe(0);
          expect(objective.question_count).toBe(0);
          expect(objective.status).toBe('not_covered');
          expect(objective.completed_lessons).toBe(0);
          await expect(row.locator('[data-testid^="objective-lesson-"]')).toHaveCount(0);
          await expect(row.locator('[data-testid^="objective-practice-"]')).toHaveCount(0);
        }
      }
    }
    const networkPolicy = objectives.find((objective: { id: string }) => objective.id === 'networking-02');
    expect(networkPolicy).toMatchObject({
      lesson_ids: [networkPolicyLesson], lesson_count: 1, question_count: 5,
      coverage: 'lesson_and_practice', completed_lessons: 0, status: 'not_started',
    });
    expect(objectives.find((objective: { id: string }) => objective.id === 'networking-04'))
      .toMatchObject({ lesson_count: 1, question_count: 5, coverage: 'lesson_and_practice' });
    const rbac = objectives.find((objective: { id: string }) => objective.id === 'cluster-01');
    expect(rbac.lesson_ids).toEqual(['cka-rbac']);
    expect(rbac.supporting_lesson_ids).toContain('cka-contexts');
    expect(rbac.lesson_count).toBe(1);
    expect(rbac.supporting_question_count).toBe(4);
    expect(rbac.practice_lesson_ids).toEqual(expect.arrayContaining(['cka-rbac', 'cka-contexts']));
    await expect(page.getByTestId('objective-practice-cluster-01-cka-contexts')).toBeVisible();
    expect(objectives.find((objective: { id: string }) => objective.id === 'workloads-05')).toMatchObject({
      coverage: 'lesson_and_practice', lesson_count: 1, question_count: 5,
      supporting_lesson_ids: ['cka-troubleshooting'], supporting_question_count: 1,
    });
    expect(rbac.completed_lessons).toBe(0); // Studying the supporting contexts lesson is not direct RBAC completion.
    await expect(page.getByText('Pinned CKA curriculum', { exact: true })).toBeVisible();
    await expect(page.getByRole('region', { name: 'Pinned CKA curriculum', exact: true }).getByText('Curriculum:', { exact: true }).locator('..')).toContainText('v1.37');
    await expect(page.getByRole('region', { name: 'Pinned CKA curriculum', exact: true }).getByText('Content pack:', { exact: true }).locator('..')).toContainText('revision 4');
    await expect(page.getByRole('link', { name: /^View pinned official curriculum/ })).toHaveAttribute('href', pinnedSource);
    await expect(page.locator('main')).toContainText(/paraphras/i);
    await expect(page.locator('main')).toContainText(/not.*(mastery|readiness)|self.report|studied/i);

    for (const viewport of [{ name: 'desktop', width: 1440, height: 1000 }, { name: 'mobile', width: 390, height: 844 }]) {
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
      await capture(page, `slice4-objective-map-${viewport.name}`, false);
      await page.getByTestId('objective-networking-02').scrollIntoViewIfNeeded();
      await expect(page.getByTestId('objective-networking-02')).toBeInViewport();
      await capture(page, `slice4-network-policy-objective-${viewport.name}`, false);
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    }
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
    expect(new Set(initial.entries.map(entry => entry.scheduled_date)).size).toBe(lessonIds.length);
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

  test('an exact archived result becomes a persistent review without replacing plan edits or active practice', async ({ page }) => {
    test.setTimeout(75_000);
    await loginViaUI(page);

    // Make real learner edits first; scheduling a review must append to these, not regenerate them.
    await page.getByRole('button', { name: 'Study plan', exact: true }).click();
    const startingPlan = (await page.request.get('/api/v1/study-plan').then(response => response.json())).plan as StudyPlan;
    const editedLesson = startingPlan.entries.find(entry => entry.lesson_id === 'cka-rbac' && !entry.source_attempt_id)!;
    const editedRow = page.getByTestId(`plan-entry-${editedLesson.lesson_id}`);
    const manualDate = '2030-02-18';
    await editedRow.getByLabel(`Scheduled date for ${editedLesson.title}`, { exact: true }).fill(manualDate);
    const datePromise = page.waitForResponse(response =>
      response.url().endsWith(`/study-plan/entries/${editedLesson.id}`) && response.request().method() === 'PATCH');
    await editedRow.getByRole('button', { name: 'Save date', exact: true }).click();
    expect((await datePromise).status()).toBe(200);
    const skipPromise = page.waitForResponse(response =>
      response.url().endsWith(`/study-plan/entries/${editedLesson.id}`) && response.request().method() === 'PATCH');
    await editedRow.getByRole('button', { name: 'Skip', exact: true }).click();
    const originalPlan = (await (await skipPromise).json()).plan as StudyPlan;
    expect(originalPlan.entries.find(entry => entry.id === editedLesson.id)).toMatchObject({
      scheduled_date: manualDate, skipped: true,
    });

    // Keep an unfinished attempt to detect archive navigation corrupting current practice.
    await openLesson(page, serviceLesson);
    await page.getByRole('button', { name: 'Practice', exact: true }).click();
    const startPromise = page.waitForResponse(response =>
      response.url().endsWith('/api/v1/attempts') && response.request().method() === 'POST');
    await page.getByRole('button', { name: /^(Start practice|New practice)$/ }).click();
    const started = (await (await startPromise).json()) as Attempt;
    const selected = started.questions[0].options[0];
    const answerPromise = page.waitForResponse(response =>
      response.url().endsWith(`/attempts/${started.id}/responses/${started.questions[0].id}`) && response.request().method() === 'PUT');
    await page.getByRole('radio', { name: selected.text, exact: true }).check();
    expect((await answerPromise).status()).toBe(200);
    await expect(page.getByText('Answer saved to your account.', { exact: true })).toBeVisible();
    const activeBefore = (await page.request.get(`/api/v1/attempts/${started.id}`).then(response => response.json())) as Attempt;
    expectPrivateAnswerFieldsAbsent(activeBefore);

    await page.getByRole('button', { name: 'History', exact: true }).click();
    const historyPromise = page.waitForResponse(response =>
      response.url().endsWith('/api/v1/practice-history') && response.request().method() === 'GET');
    await page.getByRole('button', { name: 'Refresh history', exact: true }).click();
    const historyResponse = await historyPromise;
    expect(historyResponse.status()).toBe(200);
    expect(historyResponse.headers()['cache-control']).toContain('no-store');
    const history = (await historyResponse.json()) as PracticeHistory;
    expect(history.attempts).toHaveLength(5);
    expect(history.attempts.some(item => item.id === started.id)).toBe(false);
    expectPrivateAnswerFieldsAbsent(history);
    expect(history.attempts.map(item => Date.parse(item.submitted_at))).toEqual(
      history.attempts.map(item => Date.parse(item.submitted_at)).sort((a, b) => b - a),
    );
    for (const item of history.attempts) {
      const row = page.getByTestId(`history-attempt-${item.id}`);
      await expect(row).toBeVisible();
      await expect(row).toContainText(item.lesson_title);
    }
    await capture(page, 'slice3-practice-history');

    // The first run answered one question; later runs include full-score and blank results.
    // Choose that older record so a route accidentally opening "latest" cannot pass.
    const candidates = await Promise.all(history.attempts.filter(item => item.lesson_id === serviceLesson)
      .map(item => page.request.get(`/api/v1/attempts/${item.id}`).then(response => response.json() as Promise<Attempt>)));
    const archived = candidates.find(item => item.questions.filter(question => question.selected_option_id !== null).length === 1)!;
    expect(archived).toBeDefined();
    expect(archived.id).not.toBe(history.attempts[0].id);
    expect(archived.status).toBe('submitted');
    const archivePromise = page.waitForResponse(response => response.url().endsWith(`/api/v1/attempts/${archived.id}`));
    await page.getByTestId(`history-attempt-${archived.id}`).getByRole('button', { name: 'Open result', exact: true }).click();
    expect((await archivePromise).status()).toBe(200);
    const archive = page.getByTestId(`archived-attempt-${archived.id}`);
    await expect(archive).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Saved practice result', exact: true })).toBeVisible();
    await expect(archive.getByLabel(`Score: ${archived.score} out of ${archived.total}`, { exact: true })).toBeVisible();
    for (const question of archived.questions) {
      const review = archived.review!.find(item => item.item_id === question.id)!;
      const row = archive.getByTestId(`saved-question-${question.id}`);
      await expect(row).toContainText(question.prompt);
      await expect(row).toContainText(review.explanation);
      await expect(row).toContainText(question.options.find(option => option.id === review.correct_option_id)!.text);
      await expect(row).toContainText(question.options.find(option => option.id === question.selected_option_id)?.text ?? 'No answer selected');
    }
    await archive.getByRole('button', { name: 'Missed answers', exact: true }).click();
    for (const question of archived.questions) {
      const missed = question.selected_option_id !== null && !archived.review!.find(item => item.item_id === question.id)!.correct;
      await expect(archive.getByTestId(`saved-question-${question.id}`)).toBeVisible({ visible: missed });
    }
    await archive.getByRole('button', { name: 'Unanswered', exact: true }).click();
    for (const question of archived.questions) {
      await expect(archive.getByTestId(`saved-question-${question.id}`)).toBeVisible({ visible: question.selected_option_id === null });
    }
    await archive.getByRole('button', { name: 'All answers', exact: true }).click();
    await expect(archive.locator('[data-testid^="saved-question-"]')).toHaveCount(5);
    await capture(page, 'slice3-archived-result');

    const reviewDate = '2030-03-04';
    await archive.getByLabel('Review date', { exact: true }).fill(reviewDate);
    const schedulePromise = page.waitForResponse(response =>
      response.url().endsWith('/api/v1/study-plan/reviews') && response.request().method() === 'POST');
    await archive.getByRole('button', { name: 'Schedule follow-up', exact: true }).click();
    const scheduleResponse = await schedulePromise;
    expect(scheduleResponse.status()).toBe(200);
    const scheduled = (await scheduleResponse.json()).plan as StudyPlan;
    expect(scheduled.entries.filter(entry => !entry.source_attempt_id)).toEqual(originalPlan.entries);
    expect(scheduled.weekly_minutes).toBe(originalPlan.weekly_minutes);
    expect(scheduled.start_date).toBe(originalPlan.start_date);
    expect(scheduled.remaining_minutes).toBe(originalPlan.remaining_minutes + 10);
    const reviewEntry = scheduled.entries.find(entry => entry.source_attempt_id === archived.id)!;
    expect(reviewEntry).toMatchObject({
      lesson_id: serviceLesson, source_attempt_id: archived.id, scheduled_date: reviewDate,
      estimated_minutes: 10, completed: false, skipped: false,
    });
    expect(scheduled.entries.filter(entry => entry.source_attempt_id === archived.id)).toHaveLength(1);
    const reviewRow = page.getByTestId(`plan-review-${archived.id}`);
    await jumpToScheduledReview(page, archived.id, 'slice3-review-jump-desktop-initial');
    await expect(reviewRow).toContainText('Review session');
    await expect(reviewRow.getByLabel(`Scheduled date for ${reviewEntry.title}`, { exact: true })).toHaveValue(reviewDate);
    await expect(editedRow.getByLabel(`Scheduled date for ${editedLesson.title}`, { exact: true })).toHaveValue(manualDate);
    await expect(editedRow.getByRole('button', { name: 'Include in plan', exact: true })).toBeVisible();

    await page.getByRole('button', { name: 'Practice', exact: true }).click();
    await page.getByRole('button', { name: 'Go to question 1, answered', exact: true }).click();
    await expect(page.getByRole('radio', { name: selected.text, exact: true })).toBeChecked();
    const activeAfter = (await page.request.get(`/api/v1/attempts/${started.id}`).then(response => response.json())) as Attempt;
    expect(activeAfter).toMatchObject({
      id: activeBefore.id, status: 'in_progress', revision: activeBefore.revision,
      deadline_at: activeBefore.deadline_at, score: null, review: null, questions: activeBefore.questions,
    });
    expectPrivateAnswerFieldsAbsent(activeAfter);

    await page.getByRole('button', { name: 'Sign out', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
    await loginViaUI(page);
    await page.getByRole('button', { name: 'Study plan', exact: true }).click();
    await expect(reviewRow.getByRole('button', { name: 'Mark review complete', exact: true })).toBeVisible();
    await page.reload();
    await expect(reviewRow.getByLabel(`Scheduled date for ${reviewEntry.title}`, { exact: true })).toHaveValue(reviewDate);
    const afterLogin = (await page.request.get('/api/v1/study-plan').then(response => response.json())).plan as StudyPlan;
    expect(afterLogin).toEqual(scheduled);
    await capture(page, 'slice3-saved-review');

    // Returning from the persisted plan must reopen the same saved result, including on reload.
    await reviewRow.getByRole('button', { name: 'Open saved result', exact: true }).click();
    await expect(archive).toBeVisible();
    await page.reload();
    await expect(archive).toBeVisible();
    await expect(archive.getByLabel(`Score: ${archived.score} out of ${archived.total}`, { exact: true })).toBeVisible();
    for (const review of archived.review!) {
      await expect(archive.getByTestId(`saved-question-${review.item_id}`)).toContainText(review.explanation);
    }
    await jumpToScheduledReview(page, archived.id, 'slice3-review-jump-desktop-return');
    const progressBefore = await page.request.get('/api/v1/progress').then(response => response.json());
    const completePromise = page.waitForResponse(response =>
      response.url().endsWith(`/study-plan/entries/${reviewEntry.id}`) && response.request().method() === 'PATCH');
    await reviewRow.getByRole('button', { name: 'Mark review complete', exact: true }).click();
    const completedPlan = (await (await completePromise).json()).plan as StudyPlan;
    const completedReview = completedPlan.entries.find(entry => entry.id === reviewEntry.id)!;
    expect(completedReview.completed).toBe(true);
    expect(completedPlan.entries.filter(entry => !entry.source_attempt_id)).toEqual(originalPlan.entries);
    expect(completedPlan.remaining_minutes).toBe(scheduled.remaining_minutes - reviewEntry.estimated_minutes);
    await page.reload();
    await expect(reviewRow.getByRole('button', { name: 'Reopen review', exact: true })).toBeVisible();
    const progressAfter = await page.request.get('/api/v1/progress').then(response => response.json());
    // Each response includes a fresh server clock; all persisted progress must stay identical.
    expect(progressAfter).toEqual({
      ...progressBefore,
      latest_attempt: { ...progressBefore.latest_attempt, server_now: expect.any(String) },
    });

    // Regeneration is explicit and must retain an existing review's identity, date and completion.
    await page.getByRole('button', { name: 'Regenerate plan', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Confirm regeneration', exact: true })).toBeVisible();
    expect((await page.request.get('/api/v1/study-plan').then(response => response.json())).plan).toEqual(completedPlan);
    const regeneratePromise = page.waitForResponse(response =>
      response.url().endsWith('/api/v1/study-plan') && response.request().method() === 'PUT');
    await page.getByRole('button', { name: 'Confirm regeneration', exact: true }).click();
    const regenerated = (await (await regeneratePromise).json()).plan as StudyPlan;
    expect(regenerated.entries.filter(entry => entry.source_attempt_id === archived.id)).toEqual([completedReview]);
    await page.reload();
    await expect(reviewRow.getByRole('button', { name: 'Reopen review', exact: true })).toBeVisible();
    expect((await page.request.get('/api/v1/study-plan').then(response => response.json())).plan).toEqual(regenerated);

    // Give the plan two review rows with the same lesson title. A jump to the first
    // matching title or to a generic plan section must fail the exact-ID focus check.
    const competingAttempt = candidates.find(item => item.id !== archived.id && item.score === item.total)!;
    expect(competingAttempt).toBeDefined();
    expect(competingAttempt.lesson_title).toBe(archived.lesson_title);
    await page.getByRole('button', { name: 'History', exact: true }).click();
    await page.getByTestId(`history-attempt-${competingAttempt.id}`).getByRole('button', { name: 'Open result', exact: true }).click();
    const competingArchive = page.getByTestId(`archived-attempt-${competingAttempt.id}`);
    await competingArchive.getByLabel('Review date', { exact: true }).fill('2030-03-11');
    const competingPromise = page.waitForResponse(response =>
      response.url().endsWith('/api/v1/study-plan/reviews') && response.request().method() === 'POST');
    await competingArchive.getByRole('button', { name: 'Schedule follow-up', exact: true }).click();
    const competingResponse = await competingPromise;
    expect(competingResponse.status()).toBe(200);
    const planWithTwoReviews = (await competingResponse.json()).plan as StudyPlan;
    expect(planWithTwoReviews.entries.filter(entry => entry.source_attempt_id).map(entry => entry.source_attempt_id))
      .toEqual([archived.id, competingAttempt.id]);

    for (const viewport of [
      { name: 'desktop', width: 1440, height: 900 },
      { name: 'mobile', width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
      for (const target of [{ name: 'original', id: archived.id }, { name: 'second', id: competingAttempt.id }]) {
        await page.getByRole('button', { name: 'History', exact: true }).click();
        await page.getByTestId(`history-attempt-${target.id}`).getByRole('button', { name: 'Open result', exact: true }).click();
        await jumpToScheduledReview(page, target.id, `slice3-review-jump-${viewport.name}-${target.name}`);
      }
    }
  });

  test('the NetworkPolicy objective opens its lesson and practice while coverage stays separate from saved learning', async ({ page }) => {
    await loginViaUI(page);
    const historyBefore = (await page.request.get('/api/v1/practice-history').then(response => response.json())) as PracticeHistory;
    const progressBefore = await page.request.get('/api/v1/progress').then(response => response.json());
    const oldActive = (await page.request.get(`/api/v1/attempts/${progressBefore.active_attempt_id}`).then(response => response.json())) as Attempt;
    const readObjective = async () => {
      const map = await page.request.get('/api/v1/objectives').then(response => response.json());
      return map.domains.find((domain: { id: string }) => domain.id === 'networking')
        .objectives.find((objective: { id: string }) => objective.id === 'networking-02');
    };
    const before = await readObjective();
    expect(before).toMatchObject({ coverage: 'lesson_and_practice', lesson_count: 1, question_count: 5, completed_lessons: 0 });
    await page.getByRole('button', { name: 'Objective map', exact: true }).click();
    const lessonPromise = page.waitForResponse(response =>
      response.url().endsWith(`/api/v1/lessons/${networkPolicyLesson}`) && response.request().method() === 'GET');
    await page.getByTestId(`objective-lesson-networking-02-${networkPolicyLesson}`).click();
    const lessonResponse = await lessonPromise;
    expect(lessonResponse.status()).toBe(200);
    const lesson = await lessonResponse.json();
    expect(lesson.id).toBe(networkPolicyLesson);
    expectPrivateAnswerFieldsAbsent(lesson);
    await expect(page.getByRole('heading', { name: lesson.title, exact: true })).toBeVisible();
    const officialDocumentation = 'https://github.com/kubernetes/website/blob/8817d358864b70a9710c5ad34f78df6a239be33d/content/en/docs/concepts/services-networking/network-policies.md';
    expect(lesson.sources.some((source: { url: string }) => source.url === officialDocumentation)).toBe(true);
    await expect(page.locator(`a[href="${officialDocumentation}"]`)).toBeVisible();
    await capture(page, 'slice4-network-policy-lesson-desktop', false);
    const completionPromise = page.waitForResponse(response =>
      response.url().endsWith(`/api/v1/lessons/${networkPolicyLesson}/completion`) && response.request().method() === 'PUT');
    await page.getByRole('button', { name: 'Mark lesson complete', exact: true }).click();
    expect((await completionPromise).status()).toBe(200);
    await expect(page.getByRole('button', { name: 'Mark lesson incomplete', exact: true })).toBeEnabled();
    await page.getByRole('button', { name: 'Objective map', exact: true }).click();
    const afterLesson = await readObjective();
    expect(afterLesson).toMatchObject({
      coverage: before.coverage, lesson_count: before.lesson_count, question_count: before.question_count,
      lesson_ids: before.lesson_ids, completed_lessons: 1, status: 'studied',
    });
    await expect(page.getByTestId('objective-networking-02').getByText('Lesson + practice', { exact: true })).toBeVisible();

    // Follow the practice link directly from the map on a phone-sized viewport.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByTestId(`objective-practice-networking-02-${networkPolicyLesson}`).click();
    await expect(page.getByRole('button', { name: 'Start practice', exact: true })).toBeVisible();
    await expect(page.locator('main')).toContainText(lesson.title);
    await capture(page, 'slice4-network-policy-practice-mobile', false);
    const startPromise = page.waitForResponse(response =>
      response.url().endsWith('/api/v1/attempts') && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Start practice', exact: true }).click();
    const startedResponse = await startPromise;
    expect(startedResponse.ok()).toBeTruthy();
    const active = (await startedResponse.json()) as Attempt;
    expect(active.lesson_id).toBe(networkPolicyLesson);
    expect(active.questions).toHaveLength(5);
    expect(active.score).toBeNull();
    expect(active.review).toBeNull();
    expectPrivateAnswerFieldsAbsent(active);
    const choice = active.questions[0].options[0];
    const savePromise = page.waitForResponse(response =>
      response.url().endsWith(`/attempts/${active.id}/responses/${active.questions[0].id}`) && response.request().method() === 'PUT');
    await page.getByRole('radio', { name: choice.text, exact: true }).check();
    expect((await savePromise).status()).toBe(200);
    await page.reload();
    await page.getByRole('button', { name: 'Go to question 1, answered', exact: true }).click();
    await expect(page.getByRole('radio', { name: choice.text, exact: true })).toBeChecked();
    expect((await page.request.get(`/api/v1/attempts/${active.id}`).then(response => response.json())).deadline_at).toBe(active.deadline_at);
    await page.getByRole('button', { name: 'Go to question 5, unanswered', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Question 5 of 5', exact: true })).toBeVisible();
    expect((await page.request.get(`/api/v1/attempts/${active.id}`).then(response => response.json())).status).toBe('in_progress');
    const submitPromise = page.waitForResponse(response =>
      response.url().endsWith(`/attempts/${active.id}/submit`) && response.request().method() === 'POST');
    await page.getByRole('button', { name: 'Submit answers', exact: true }).click();
    const result = (await (await submitPromise).json()) as Attempt;
    expect(result.status).toBe('submitted');
    expect(result.score).toBe(result.review!.filter(item => item.correct).length);
    expect(result.review).toHaveLength(5);
    expect(result.review!.every(item => item.explanation.trim().length > 0)).toBe(true);
    expect(result.questions.filter(item => item.selected_option_id === null)).toHaveLength(4);
    await expect(page.getByRole('heading', { name: 'Practice results', exact: true })).toBeVisible();
    await expect(page.getByLabel(`Score: ${result.score} out of 5`, { exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Sign out', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
    await loginViaUI(page);
    await page.getByRole('button', { name: 'Objective map', exact: true }).click();
    expect(await readObjective()).toMatchObject({
      coverage: 'lesson_and_practice', lesson_count: 1, question_count: 5, completed_lessons: 1, status: 'studied',
    });
    await page.getByTestId(`objective-practice-networking-02-${networkPolicyLesson}`).click();
    await expect(page.getByRole('heading', { name: 'Practice results', exact: true })).toBeVisible();
    await expect(page.getByLabel(`Score: ${result.score} out of 5`, { exact: true })).toBeVisible();
    const historyAfter = (await page.request.get('/api/v1/practice-history').then(response => response.json())) as PracticeHistory;
    expect(historyAfter.attempts).toHaveLength(historyBefore.attempts.length + 1);
    expect(historyAfter.attempts.find(item => item.id === active.id)).toMatchObject({ lesson_id: networkPolicyLesson, score: result.score });
    for (const old of historyBefore.attempts) expect(historyAfter.attempts.find(item => item.id === old.id)).toEqual(old);
    const oldActiveAfter = (await page.request.get(`/api/v1/attempts/${oldActive.id}`).then(response => response.json())) as Attempt;
    expect(oldActiveAfter).toMatchObject({
      status: 'in_progress', revision: oldActive.revision, questions: oldActive.questions, deadline_at: oldActive.deadline_at,
    });
    expectPrivateAnswerFieldsAbsent(oldActiveAfter);
    await page.getByRole('button', { name: 'History', exact: true }).click();
    await page.getByTestId(`history-attempt-${active.id}`).getByRole('button', { name: 'Open result', exact: true }).click();
    await expect(page.getByTestId(`archived-attempt-${active.id}`)).toBeVisible();
    await page.reload();
    await expect(page.getByTestId(`archived-attempt-${active.id}`)).toBeVisible();
    await expect(page.getByLabel(`Score: ${result.score} out of 5`, { exact: true })).toBeVisible();
  });

  for (const profile of [
    { name: 'desktop', width: 1440, height: 900, valid: canonicalManifest },
    { name: 'mobile', width: 390, height: 844, valid: equivalentManifest },
  ]) {
    test.describe(profile.name, () => {
      const viewport = { width: profile.width, height: profile.height };
      test.use(profile.name === 'mobile'
        ? { viewport, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
        : { viewport });

      test(`the course teaches and scores application configuration on ${profile.name}`, async ({ page }) => {
        await loginViaUI(page);
        await page.getByRole('button', { name: 'Objective map', exact: true }).click();
        const objective = page.getByTestId('objective-workloads-02');
        await expect(objective.getByTestId('coverage-workloads-02')).toHaveText('Lesson + practice');
        await expect(objective.getByLabel('Direct authored content')).toContainText('1 lesson · 5 questions');
        await expect(objective.getByLabel('Configuration exercise coverage')).toContainText('2 configuration exercises');
        await objective.scrollIntoViewIfNeeded();
        await capture(page, `pack3-objective-${profile.name}`, false);
        const lessonLink = objective.getByTestId(`objective-lesson-workloads-02-${applicationLesson}`);
        if (profile.name === 'mobile') await lessonLink.tap();
        else await lessonLink.click();
        await expect(page.getByRole('heading', { level: 1 })).toHaveText('Supply application configuration using ConfigMaps and Secrets');
        await expect(page.getByRole('article')).toContainText('cloudforge-demo-only');
        await expect(page.getByRole('article')).toContainText('saved to your account');
        await expect(page.locator('article code').filter({ hasText: 'secretKeyRef:' })).toContainText('configMapKeyRef:');
        await capture(page, `pack3-lesson-${profile.name}`, false);

        for (const [index, kind] of ['ConfigMap', 'Secret'].entries()) {
          if (index > 0) await openLesson(page, applicationLesson);
          const title = `Configure a Deployment from a ${kind}`;
          await page.getByRole('button', { name: `Open exercise: ${title}`, exact: true }).click();
          await expect(page.getByRole('heading', { level: 1 })).toHaveText(title);
          await expect(page).toHaveURL(new RegExp(`#exercise/${kind === 'ConfigMap' ? configExercise : secretExercise}$`));
        }

        await page.getByRole('button', { name: 'Objective map', exact: true }).click();
        await objective.getByTestId(`objective-practice-workloads-02-${applicationLesson}`).click();
        const started = page.waitForResponse(response =>
          response.url().endsWith('/api/v1/attempts') && response.request().method() === 'POST');
        await page.getByRole('button', { name: /^(Start practice|New practice)$/ }).click();
        const attempt = await (await started).json() as Attempt;
        expect(attempt).toMatchObject({ status: 'in_progress', lesson_id: applicationLesson, lesson_revision: coursePack.lessons.find((l: { id: string }) => l.id === applicationLesson).revision, pack_revision: 4, score: null, review: null });
        expectPrivateAnswerFieldsAbsent(attempt);
        const choices = [
          profile.name === 'desktop' ? 'A ConfigMap for the log level and a Secret for the token' : 'One ConfigMap for both, with the token base64-encoded',
          'name APP_LOG_LEVEL with configMapKeyRef name app-settings and key LOG_LEVEL',
          'Provision the intended Secret and key in study',
          'Move the APP_TOKEN env entry from metrics to api',
          'Change secretKeyRef.key to api-token',
        ];
        expect(attempt.questions).toHaveLength(choices.length);
        for (const [index, question] of attempt.questions.entries()) {
          expect(question.item_id).toBe(`${applicationLesson}-q0${index + 1}`);
          const publishedItem = coursePack.questions.find((item: { id: string }) => item.id === question.item_id);
          expect(question.item_revision).toBe(publishedItem.revision);
          await page.getByRole('button', { name: `Go to question ${index + 1}, unanswered`, exact: true }).click();
          const saved = page.waitForResponse(response =>
            response.url().endsWith(`/attempts/${attempt.id}/responses/${question.id}`) && response.request().method() === 'PUT');
          await page.getByRole('radio', { name: choices[index], exact: true }).check();
          expect((await saved).ok()).toBe(true);
        }
        const submitted = page.waitForResponse(response =>
          response.url().endsWith(`/attempts/${attempt.id}/submit`) && response.request().method() === 'POST');
        await page.getByRole('button', { name: 'Submit answers', exact: true }).click();
        const result = await (await submitted).json() as Attempt;
        const expectedScore = profile.name === 'desktop' ? 5 : 4;
        expect(result).toMatchObject({ id: attempt.id, status: 'submitted', score: expectedScore, total: 5, pack_revision: 4 });
        expect(result.review).toHaveLength(5);
        await expect(page.getByLabel(`Score: ${expectedScore} out of 5`, { exact: true })).toBeVisible();
        const review = page.getByRole('region', { name: 'Answer review' });
        for (const item of result.review!) {
          expect(item.explanation.trim()).not.toBe('');
          await expect(review.getByText(item.explanation, { exact: true })).toBeVisible();
        }
        await capture(page, `pack3-result-${profile.name}`, false);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      });

      test(`NetworkPolicy exercise saves drafts and reopens exact graded feedback on ${profile.name}`, async ({ page }) => {
        await loginViaUI(page);
        const objectiveButton = page.getByRole('button', { name: 'Objective map', exact: true });
        await objectiveButton.click();
        const objective = page.getByTestId('objective-networking-02');
        await expect(objective).toContainText('1 configuration exercise');
        await expect(objective.getByLabel('Direct authored content', { exact: true })).toContainText('1 lesson');
        await expect(objective.getByLabel('Direct authored content', { exact: true })).toContainText('5 questions');
        const exerciseLink = objective.getByTestId(`objective-exercise-networking-02-${exerciseId}`);
        if (profile.name === 'mobile') await exerciseLink.tap();
        else await exerciseLink.click();
        const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
        const oversized = '#'.repeat(16_385);
        await editor.fill(oversized);
        await expect(page.getByRole('region', { name: 'YAML manifest', exact: true }).getByRole('alert')).toContainText('16,384');
        await expect(editor).toHaveValue(oversized);
        await expect(page.getByRole('button', { name: 'Save draft', exact: true })).toBeDisabled();
        await expect(page.getByRole('button', { name: 'Check manifest', exact: true })).toBeDisabled();
        const draftText = `# ${profile.name} saved work\n${profile.valid}`;
        await editor.fill(draftText);
        const save = page.waitForResponse(response =>
          response.url().endsWith(`/exercises/${exerciseId}/draft`) && response.request().method() === 'PUT');
        await page.getByRole('button', { name: 'Save draft', exact: true }).click();
        expect((await save).ok()).toBeTruthy();
        await expect(page.getByText('Draft saved to your account.', { exact: true })).toBeVisible();
        await editor.scrollIntoViewIfNeeded();
        await capture(page, `configuration-draft-${profile.name}`, false);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.getByRole('button', { name: 'Sign out', exact: true }).click();
        await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
        await loginViaUI(page);
        await openLesson(page, networkPolicyLesson);
        await page.getByTestId(`lesson-exercise-${exerciseId}`).click();
        await expect(editor).toHaveValue(draftText);

        const invalid = profile.name === 'desktop'
          ? 'spec: [unterminated'
          : canonicalManifest + '    - {}\n'; // Additional rule allows all ingress sources and ports.
        const failed = await checkManifest(page, invalid);
        if (profile.name === 'desktop') {
          expect(failed.score).toBe(0);
          expect(failed.diagnostic).toBeTruthy();
        } else {
          expect(failed.feedback.find(item => item.id === 'sources')?.passed).toBe(false);
          expect(failed.feedback.find(item => item.id === 'ports')?.passed).toBe(false);
        }
        await page.getByRole('button', { name: /Back to exercise$/ }).click();
        const passed = await checkManifest(page, profile.valid);
        expect(passed.id).not.toBe(failed.id);
        expect(passed.score).toBe(5);
        expect(passed.diagnostic).toBeNull();
        // The denominator must share the numerator's display line at both widths.
        const score = page.getByTestId('exercise-result').locator('.exercise-score > strong');
        const fitsOnOneLine = await score.evaluate(element => {
          const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
          const digits: DOMRect[] = [];
          for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            for (const match of (node.nodeValue ?? '').matchAll(/\d/g)) {
              const range = document.createRange();
              range.setStart(node, match.index);
              range.setEnd(node, match.index + 1);
              digits.push(range.getBoundingClientRect());
            }
          }
          return digits.length === 2 && digits[0].height > 0 && digits[1].height > 0
            && Math.min(digits[0].bottom, digits[1].bottom) > Math.max(digits[0].top, digits[1].top);
        });
        expect(fitsOnOneLine).toBe(true);
        await capture(page, `configuration-result-${profile.name}`, false);
        await page.reload();
        await expect(page.getByTestId('exercise-result')).toBeVisible();
        await expect(page).toHaveURL(new RegExp(`#exercise/${exerciseId}/${passed.id}$`));
        await page.getByRole('button', { name: /Back to exercise$/ }).click();
        const savedResult = page.getByTestId(`exercise-result-${failed.id}`);
        await savedResult.scrollIntoViewIfNeeded();
        await capture(page, `configuration-history-${profile.name}`, false);
        await savedResult.click();
        await expect(page).toHaveURL(new RegExp(`#exercise/${exerciseId}/${failed.id}$`));
        const reopened = await page.request.get(`/api/v1/exercise-results/${failed.id}`);
        expect(reopened.ok()).toBeTruthy();
        expect(await reopened.json()).toEqual(failed);
        const archivedPanel = page.getByTestId('exercise-result');
        await archivedPanel.getByText('Submitted YAML and task', { exact: true }).click();
        await expect(archivedPanel.locator('pre')).toHaveText(invalid);
        for (const item of failed.feedback) await expect(page.getByTestId(`feedback-${item.id}`)).toContainText(item.message);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      });
      test(`ConfigMap and Deployment exercise checks linked YAML and keeps saved work on ${profile.name}`, async ({ page }) => {
        await loginViaUI(page);
        const networkPath = `/api/v1/exercises/${exerciseId}`;
        const networkBefore = await page.request.get(networkPath).then(response => response.json());
        expect(networkBefore.draft.manifest.length).toBeGreaterThan(0);
        expect(networkBefore.results.length).toBeGreaterThan(0);

        await page.getByRole('button', { name: 'Objective map', exact: true }).click();
        const objective = page.getByTestId('objective-workloads-02');
        await expect(objective.getByText('Lesson + practice', { exact: true })).toBeVisible();
        await expect(objective.getByLabel('Direct authored content', { exact: true })).toContainText('1 lesson');
        await expect(objective.getByLabel('Direct authored content', { exact: true })).toContainText('5 questions');
        await expect(objective.getByLabel('Configuration exercise coverage', { exact: true })).toContainText('2 configuration exercises');
        await objective.scrollIntoViewIfNeeded();
        await capture(page, `configmap-objective-${profile.name}`, false);
        const link = objective.getByTestId(`objective-exercise-workloads-02-${configExercise}`);
        if (profile.name === 'mobile') await link.tap();
        else await link.click();
        await expect(page.getByRole('heading', { name: 'Configure a Deployment from a ConfigMap', exact: true })).toBeVisible();
        await expect(page.getByRole('link', { name: 'Kubernetes documentation', exact: false }))
          .toHaveAttribute('href', /kubernetes\.io\/docs\/.+configmap/);

        function documents(deployment: string) {
          return (profile.name === 'desktop' ? [configMapDocument, deployment] : [deployment, configMapDocument]).join('\n---\n') + '\n';
        }
        const valid = documents(deploymentDocument);
        const draft = `# ${profile.name} ConfigMap exercise draft\n${valid}`;
        const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
        await editor.fill(draft);
        await page.getByRole('button', { name: 'Save draft', exact: true }).click();
        await expect(page.getByText('Draft saved to your account.', { exact: true })).toBeVisible();
        await editor.scrollIntoViewIfNeeded();
        await capture(page, `configmap-draft-${profile.name}`, false);
        await page.getByRole('button', { name: 'Sign out', exact: true }).click();
        await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
        await loginViaUI(page);
        await openLesson(page, 'cka-deployments');
        await page.getByTestId(`lesson-exercise-${configExercise}`).click();
        await expect(editor).toHaveValue(draft);

        const wrongReference = deploymentDocument.replace('name: app-settings, key: LOG_LEVEL', 'name: other-settings, key: LOG_LEVEL');
        const hardCoded = deploymentDocument.replace('valueFrom: {configMapKeyRef: {name: app-settings, key: LOG_LEVEL}}', 'value: info');
        const wrongKey = deploymentDocument.replace('key: LOG_LEVEL', 'key: LOG_MODE');
        const wrongNamespace = deploymentDocument.replace('namespace: study', 'namespace: other');
        const errors = profile.name === 'desktop' ? [
          { manifest: wrongReference, id: 'reference', detail: /app-settings|ConfigMap name/i },
          { manifest: hardCoded, id: 'reference', detail: /hard.?cod|literal|valueFrom|configMapKeyRef/i },
        ] : [
          { manifest: wrongKey, id: 'reference', detail: /LOG_LEVEL|key/i },
          { manifest: wrongNamespace, id: 'namespace', detail: /namespace|study/i },
        ];
        let earlier: ManifestResult | undefined;
        for (const variant of errors) {
          const result = await checkManifest(page, documents(variant.manifest), configExercise, configRequirements);
          expect(result.score).toBeLessThan(result.total);
          const feedback = result.feedback.find(item => item.id === variant.id);
          expect(feedback?.passed).toBe(false);
          expect(feedback?.message).toMatch(variant.detail);
          earlier = result;
          await page.getByRole('button', { name: /Back to exercise$/ }).click();
        }

        const passed = await checkManifest(page, valid, configExercise, configRequirements);
        expect(passed.score).toBe(6);
        expect(passed.diagnostic).toBeNull();
        await capture(page, `configmap-result-${profile.name}`, false);
        await page.reload();
        await expect(page.getByTestId('exercise-result')).toBeVisible();
        await expect(page).toHaveURL(new RegExp(`#exercise/${configExercise}/${passed.id}$`));
        await page.getByRole('button', { name: /Back to exercise$/ }).click();
        await page.getByTestId(`exercise-result-${earlier!.id}`).click();
        const reopened = await page.request.get(`/api/v1/exercise-results/${earlier!.id}`);
        expect(await reopened.json()).toEqual(earlier);
        await page.getByTestId('exercise-result').getByText('Submitted YAML and task', { exact: true }).click();
        await expect(page.getByTestId('exercise-result').locator('pre')).toHaveText(earlier!.manifest);
        expect(await page.request.get(networkPath).then(response => response.json())).toEqual(networkBefore);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      });
      test(`Secret and Deployment exercise checks synthetic input and restores results on ${profile.name}`, async ({ page }) => {
        await loginViaUI(page);
        async function priorWork(id: string) {
          const response = await page.request.get(`/api/v1/exercises/${id}`);
          expect(response.ok()).toBeTruthy();
          const workspace = await response.json();
          expect(workspace.draft.manifest.length).toBeGreaterThan(0);
          expect(workspace.results.length).toBeGreaterThan(0);
          const result = await page.request.get(`/api/v1/exercise-results/${workspace.results[0].id}`);
          expect(result.ok()).toBeTruthy();
          return { workspace, result: await result.json() };
        }
        const previousIds = [configExercise, exerciseId];
        const before = await Promise.all(previousIds.map(priorWork));
        await page.getByRole('button', { name: 'Objective map', exact: true }).click();
        const objective = page.getByTestId('objective-workloads-02');
        await expect(objective.getByText('Lesson + practice', { exact: true })).toBeVisible();
        await expect(objective.getByLabel('Direct authored content', { exact: true })).toContainText('1 lesson');
        await expect(objective.getByLabel('Direct authored content', { exact: true })).toContainText('5 questions');
        await expect(objective.getByLabel('Configuration exercise coverage', { exact: true })).toContainText('2 configuration exercises');
        await expect(objective.getByTestId(`objective-exercise-workloads-02-${configExercise}`)).toBeVisible();
        const link = objective.getByTestId(`objective-exercise-workloads-02-${secretExercise}`);
        if (profile.name === 'mobile') await link.tap();
        else await link.click();
        await expect(page.getByRole('heading', { name: 'Configure a Deployment from a Secret', exact: true })).toBeVisible();
        const editor = page.getByRole('textbox', { name: 'YAML manifest', exact: true });
        const inputNote = page.locator('#manifest-input-note');
        await expect(inputNote).toBeVisible();
        await expect(inputNote).toContainText(/use only the supplied synthetic value cloudforge-demo-only/i);
        await expect(inputNote).toContainText(/drafts and submitted YAML are saved to your account/i);
        await expect(editor).toHaveAccessibleDescription(/cloudforge-demo-only.*drafts and submitted YAML are saved to your account/i);
        await inputNote.scrollIntoViewIfNeeded();
        await capture(page, `secret-notice-${profile.name}`, false);

        const secretValue = profile.name === 'desktop'
          ? `stringData: {api-token: ${syntheticValue}}`
          : `data: {api-token: ${Buffer.from(syntheticValue, 'utf8').toString('base64')}}`;
        const secret = `apiVersion: v1\nkind: Secret\nmetadata: {name: app-credentials, namespace: study}\n${secretValue}`;
        const deployment = deploymentDocument.replace('APP_LOG_LEVEL', 'APP_TOKEN')
          .replace('configMapKeyRef: {name: app-settings, key: LOG_LEVEL}', 'secretKeyRef: {name: app-credentials, key: api-token}');
        function documents(app: string) {
          return (profile.name === 'desktop' ? [secret, app] : [app, secret]).join('\n---\n') + '\n';
        }
        const valid = documents(deployment);
        const draft = `# ${profile.name} synthetic exercise\n${valid}`;
        await editor.fill(draft);
        await page.getByRole('button', { name: 'Save draft', exact: true }).click();
        await expect(page.getByText('Draft saved to your account.', { exact: true })).toBeVisible();
        await page.getByRole('button', { name: 'Sign out', exact: true }).click();
        await loginViaUI(page);
        await openLesson(page, 'cka-deployments');
        await expect(page.getByTestId(`lesson-exercise-${configExercise}`)).toBeVisible();
        await page.getByTestId(`lesson-exercise-${secretExercise}`).click();
        await expect(editor).toHaveValue(draft);

        const candidate = profile.name === 'desktop'
          ? deployment.replace('secretKeyRef:', 'configMapKeyRef:')
          : deployment.replace('valueFrom: {secretKeyRef: {name: app-credentials, key: api-token}}', `value: ${syntheticValue}`);
        const failed = await checkManifest(page, documents(candidate), secretExercise, secretRequirements);
        const reference = failed.feedback.find(row => row.id === 'reference');
        expect(reference?.passed).toBe(false);
        expect(reference?.message).toMatch(profile.name === 'desktop' ? /configMapKeyRef/i : /hard.?coded|literal/i);
        expect(reference?.message).toMatch(/secretKeyRef/);
        await page.getByRole('button', { name: /Back to exercise$/ }).click();
        const passed = await checkManifest(page, valid, secretExercise, secretRequirements);
        expect(passed.score).toBe(6);
        expect(passed.diagnostic).toBeNull();
        await capture(page, `secret-result-${profile.name}`, false);
        await page.reload();
        await expect(page.getByTestId('exercise-result')).toBeVisible();
        await expect(page).toHaveURL(new RegExp(`#exercise/${secretExercise}/${passed.id}$`));
        await page.getByRole('button', { name: /Back to exercise$/ }).click();
        await page.getByTestId(`exercise-result-${failed.id}`).click();
        const archive = page.getByTestId('exercise-result');
        await expect(archive.getByTestId('feedback-reference')).toContainText(reference!.message);
        await archive.getByText('Submitted YAML and task', { exact: true }).click();
        await expect(archive.locator('details p')).toContainText(
          'Use only the supplied synthetic value cloudforge-demo-only. Your drafts and submitted YAML are saved to your account.',
        );
        await expect(archive.locator('pre')).toHaveText(failed.manifest);
        expect(await Promise.all(previousIds.map(priorWork))).toEqual(before);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      });
    });
  }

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
      for (const screen of ['Dashboard', 'Lessons', 'Practice', 'History', 'Objective map', 'Study plan']) {
        await page.getByRole('button', { name: screen, exact: true }).click();
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      }
    }
    await capture(page, 'slice2-study-plan-mobile');
    expect(errors).toEqual([]);
  });
});
