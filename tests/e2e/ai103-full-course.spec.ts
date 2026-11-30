import { devices, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { expect, test } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';
import { fixtureSql, learnerState } from './learner-database';

const release = resolve('packages/certifications/microsoft/ai-103/2026-04-16/r3');
const checks = ['check-plan', 'check-gen', 'check-vision', 'check-text', 'check-extract', 'cumulative-check', 'integrated-capstone'];
const pilotTitle = 'Microsoft AI-103 · Grounded answers pilot';
type Option = { id: string; text: string };
type Item = { id: string; item_id: string; prompt: string; options: Option[]; selected_option_id?: string | null; selected_option_ids?: string[] };
type Form = {
  id: string; lesson_id: string; revision: number; score: number | null; total: number; status: string;
  pack_revision: number; questions: Item[]; deadline_at: string; server_now: string; review: { item_id: string; correct: boolean }[] | null
};
type Asset = { kind: string; private_grading_sha256: string; content_sha256: string };
type Manifest = { title: string; activities: Record<string, Asset> };
type Lesson = { id: string; title: string; completed: boolean };

function manifest(): Manifest {
  return JSON.parse(readFileSync(join(release, 'descriptor.json'), 'utf8')).manifest;
}

function blob(digest: string) {
  return JSON.parse(readFileSync(join(release, 'blobs', digest), 'utf8'));
}

function install(registry: string, revision: number) {
  execFileSync(resolve('.venv/bin/python'), [resolve('scripts/install-ai103-pilot.py'), '--registry', registry, '--revision', String(revision)]);
}

function button(page: Page, name: string) { return page.getByRole('button', { name, exact: true }); }
function article(page: Page, name: string) { return page.getByRole('article', { name, exact: true }); }
function link(page: Page, name: string) { return page.getByRole('link', { name, exact: true }); }

function saved(page: Page, path: string, method = 'POST') {
  return page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1' + path && r.request().method() === method)
    .then(async r => { expect(r.ok(), path + ' ' + await r.text()).toBe(true); return r.json(); });
}

function formUrl(url: string, base: string, form: Form) { return url + '/#' + base.slice(1) + '/attempts/' + form.id; }

async function enroll(page: Page, name: string) {
  const newEnrollment = saved(page, '/enrollments');
  await article(page, name).getByRole('button', { name: 'Enroll', exact: true }).click();
  return '/enrollments/' + (await newEnrollment).enrollment_id;
}

async function startCheck(page: Page, base: string): Promise<Form> {
  const next = saved(page, base + '/attempts');
  await button(page, 'Start practice').click();
  const form: Form = await next;
  expect(form).toMatchObject({ status: 'in_progress', pack_revision: 3, score: null, review: null });
  expect(JSON.stringify(form)).not.toMatch(/"correct_option_ids?"|"private_grading_sha256"|"option_explanations"/);
  await expect(page.locator('time')).toHaveAttribute('datetime', form.deadline_at);
  return form;
}

// Grade expectations are computed in the Playwright process using the release bytes.
// No browser code, learner request or browser fixture includes the private scoring asset.
async function answer(page: Page, item: Item, assets: Record<string, Asset>, correct: boolean) {
  const def = assets[item.item_id];
  const learned = blob(def.private_grading_sha256);
  const choices: Option[] = blob(def.content_sha256).options;
  const choice = choices.find(o => correct === (o.id === learned.correct_option_id))!;
  expect(choice, item.item_id).toBeTruthy();
  const group = page.getByRole('group', { name: item.prompt, exact: true });
  await expect(group).not.toContainText(learned.explanation);
  await group.getByRole('radio', { name: choice.text, exact: true }).check();
  return choice.text;
}

async function submit(page: Page, base: string, form: Form, score: number): Promise<Form> {
  const closed = saved(page, base + '/attempts/' + form.id + '/submit');
  await button(page, 'Submit practice').click();
  const result: Form = await closed;
  expect(result).toMatchObject({ status: 'submitted', score, total: form.total });
  expect(result.review?.filter(r => r.correct)).toHaveLength(score);
  await expect(page.getByRole('heading', { name: score + ' / ' + form.total, exact: true })).toBeVisible();
  return result;
}

function frozen(form: Form) {
  const { server_now, ...rest } = form;
  return rest;
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' AI-103 full course', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('offers the current next activity beside submitted scores without starting or changing saved work',
      async ({ page, coachApp }) => {
        const { url, packageRegistryPath, databasePath } = coachApp;
        const { read, save } = account(page, url);
        const course = manifest();
        install(packageRegistryPath, 3);
        await setupOwner(page, url);
        await link(page, 'Certification catalog').click();
        const base = await enroll(page, course.title);
        const root = '#' + base.slice(1);
        const coachPath = base + '/coach';
        const open = (lesson: string) => page.goto(url + '/' + root + '/lessons/' + lesson);
        const action = page.getByRole('navigation', { name: 'Recommended next activity' }).getByRole('link');

        async function followRecommendation(kind: string) {
          const before = learnerState(databasePath);
          const { recommendation } = await read(coachPath);
          expect(recommendation.kind).toBe(kind);
          await expect(action).toHaveText(recommendation.title);
          await expect(action).toHaveAttribute('href', recommendation.href);
          await expect(action).toBeInViewport();
          expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
          await action.click();
          await expect(page).toHaveURL(url + '/' + recommendation.href);
          expect(learnerState(databasePath)).toBe(before);
          return recommendation;
        }

        const progress = await read(base + '/progress');
        const beforeFirstCheck: string[] = progress.study_path.slice(0, progress.study_path.indexOf('check-plan'));
        expect(beforeFirstCheck).toEqual(['group-01', 'group-02', 'group-03', 'group-04']);
        for (const lesson of beforeFirstCheck) {
          await save('put', base + '/lessons/' + lesson + '/completion', { completed: true });
        }

        const pass = await test.step('submit a pass and open the next unstudied lesson', async () => {
          await open('check-plan');
          const form = await startCheck(page, base);
          for (const question of form.questions) await answer(page, question, course.activities, true);
          const result = await submit(page, base, form, form.total);
          await expect(page).toHaveURL(formUrl(url, base, result));
          const next = await followRecommendation('study_lesson');
          expect(next.href).toBe(root + '/lessons/group-05');
          await expect(button(page, 'Start practice')).toBeVisible();
          await expect(page.locator('time[datetime]')).toHaveCount(0);
          return result;
        });

        const miss = await test.step('submit one miss and open its reviewed remediation lesson', async () => {
          await open('check-gen');
          const form = await startCheck(page, base);
          for (const [index, question] of form.questions.entries()) {
            await answer(page, question, course.activities, index !== 0);
          }
          const result = await submit(page, base, form, form.total - 1);
          await expect(page).toHaveURL(formUrl(url, base, result));
          const next = await followRecommendation('review_lesson');
          expect(next.evidence_href).toBe(root + '/attempts/' + form.id + '/findings/' + form.questions[0].id);
          await expect(button(page, 'Start practice')).toBeVisible();
          await expect(page.locator('time[datetime]')).toHaveCount(0);
          return result;
        });

        await test.step('reopen the older pass and resume the newer saved draft', async () => {
          const { recommendation, decision_key, session_revision } = await read(coachPath);
          const session = await save('post', coachPath, { command: 'start', decision_key, session_revision });
          expect(session.active).toEqual(recommendation);

          await open('check-vision');
          const draft = await startCheck(page, base);
          const selected = await answer(page, draft.questions[0], course.activities, false);
          await button(page, 'Save answers').click();
          await expect(page.getByRole('status')).toHaveText('Answers saved to your account.');
          const draftPath = base + '/attempts/' + draft.id;
          const savedDraft = await read(draftPath);
          const unchanged = learnerState(databasePath);

          await page.goto(formUrl(url, base, pass));
          await expect(page.getByRole('heading', { name: pass.score + ' / ' + pass.total })).toBeVisible();
          const next = await followRecommendation('resume_assessment');
          expect(next.href).toBe(root + '/attempts/' + draft.id);
          await expect(page.locator('time')).toHaveAttribute('datetime', draft.deadline_at);
          await expect(page.getByRole('radio', { name: selected, exact: true })).toBeChecked();
          expect(frozen(await read(draftPath))).toEqual(frozen(savedDraft));
          expect(frozen(await read(base + '/attempts/' + pass.id))).toEqual(frozen(pass));
          expect(frozen(await read(base + '/attempts/' + miss.id))).toEqual(frozen(miss));
          expect(learnerState(databasePath)).toBe(unchanged);
        });
      });

    test('studies all five domains, resumes a saved answer and verifies the cumulative and capstone results',
      { tag: '@restart-web' }, async ({ page, coachApp }, testInfo) => {
        // Fourteen modules, seven assessments, a capstone retry and two real service restarts.
        test.setTimeout(180_000);
        const { url, packageRegistryPath } = coachApp;
        const { read } = account(page, url);
        const course = manifest();
        const external: string[] = [];
        page.on('request', req => { if (new URL(req.url()).origin !== url) external.push(req.url()); });
        install(packageRegistryPath, 3);
        await setupOwner(page, url);
        await link(page, 'Certification catalog').click();
        const base = await enroll(page, course.title);
        const progress = () => read(base + '/progress');
        const state = await progress();
        const lessons = new Map<string, Lesson>((state.lessons as Lesson[]).map(l => [l.id, l]));
        expect(state.study_path[0]).toBe('group-01');
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await button(page, 'Start course').click();
        await expect(page).toHaveURL(u => u.hash.endsWith('/lessons/group-01'));
        const overview = url + '/#' + base.slice(1);
        const open = async (lesson: string) => {
          await page.goto(overview);
          await article(page, lessons.get(lesson)!.title).getByRole('button', { name: /^Open (lesson|practice)$/ }).click();
          await expect(page.getByRole('heading', { name: lessons.get(lesson)!.title, level: 1, exact: true })).toBeVisible();
        };
        const units = [...lessons.keys()].filter(id => /^group-\d{2}$/.test(id)).sort();
        expect(units).toHaveLength(14);
        for (const id of units) {
          if (id !== 'group-01') await open(id);
          await expect(page.getByRole('heading', { name: 'Worked example', exact: true })).toBeVisible();
          const reading = await read(base + '/lessons/' + id);
          expect(reading.worked_example.trim().length).toBeGreaterThan(35);
          expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), id).toBe(true);
          await button(page, 'Mark as studied').click();
          await expect(button(page, 'Mark as unread')).toBeVisible();
        }
        const studied = await progress();
        expect(studied.attempts).toHaveLength(0);
        expect(studied.lessons.filter((l: Lesson) => units.includes(l.id) && l.completed)).toHaveLength(14);
        const results: Form[] = [];
        for (const id of checks) {
          await open(id);
          const form = await startCheck(page, base);
          expect(form.lesson_id).toBe(id);
          expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), id).toBe(true);
          const capstone = id === 'integrated-capstone';
          for (const [i, q] of form.questions.entries()) {
            const chosen = await answer(page, q, course.activities, !capstone || i > 0);
            if (id === checks[0] && i === 0) {
              await button(page, 'Save answers').click();
              await expect(page.getByRole('status')).toHaveText('Answers saved to your account.');
              await link(page, 'Switch course').click();
              await article(page, 'Certified Kubernetes Administrator').getByRole('link', { name: 'Resume course' }).click();
              await expect(page).toHaveURL(u => u.searchParams.get('course') === 'cka');
              await coachApp.restartApp();
              await page.goto(url + '/#certifications');
              await article(page, course.title).getByRole('link', { name: 'Resume course' }).click();
              await expect(page).toHaveURL(formUrl(url, base, form));
              await expect(page.getByRole('group', { name: q.prompt, exact: true }).getByRole('radio', { name: chosen, exact: true })).toBeChecked();
              await expect(page.locator('time')).toHaveAttribute('datetime', form.deadline_at);
            }
          }
          const result = await submit(page, base, form, form.total - Number(capstone));
          results.push(result);
          if (capstone) {
            const missed = form.questions[0];
            await expect(page.getByRole('group', { name: missed.prompt, exact: true })).toContainText(blob(course.activities[missed.item_id].private_grading_sha256).explanation);
            await expect(page.getByRole('heading', { name: 'Scored criteria', exact: true })).toBeVisible();
            const missedCriterion = page.getByRole('group', { name: missed.prompt, exact: true });
            await expect(missedCriterion).toContainText('Revisit this criterion');
            const related = missedCriterion.getByRole('link', { name: /^Review / }).first();
            const destination = await related.getAttribute('href');
            expect(destination).toMatch(/\/lessons\/group-\d\d$/);
            await related.click();
            await expect(page).toHaveURL(u => u.hash === destination);
            await open(id);
            const retry = await startCheck(page, base);
            expect(retry.id).not.toBe(form.id);
            for (const q of retry.questions) await answer(page, q, course.activities, true);
            results.push(await submit(page, base, retry, retry.total));
          }
        }
        await coachApp.restartApp();
        for (const result of results) {
          await page.goto(formUrl(url, base, result));
          await expect(page.getByRole('heading', { name: result.score + ' / ' + result.total, exact: true })).toBeVisible();
          expect(frozen(await read(base + '/attempts/' + result.id))).toEqual(frozen(result));
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        expect(external).toEqual([]);
        await testInfo.attach('local-course-results', { contentType: 'application/json', body: JSON.stringify({
          studiedModules: units, results: results.map(({ id, lesson_id, score, total }) => ({ id, lesson_id, score, total })),
          device: mobile ? 'emulated touch Pixel 7 390 × 844' : 'Chromium 1440 × 900',
          externalBrowserRequests: external.length,
        }, null, 2) });
      });

    test('upgrades explicitly, preserves both pilot revisions and CKA evidence, and expires only the new timed form',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
        test.setTimeout(90_000);
        const { url, packageRegistryPath, databasePath } = coachApp;
        const { read, save } = account(page, url);
        install(packageRegistryPath, 1);
        await setupOwner(page, url);
        const cka = await save('post', '/attempts', { lesson_id: 'cka-contexts' }, { 'Idempotency-Key': crypto.randomUUID() });
        const ckaClosed = await save('post', '/attempts/' + cka.id + '/submit', {});
        const run = await save('post', '/checkpoints/outage/start', {});
        const path = '/checkpoints/outage/' + run.id;
        const inspected = await save('post', path + '/inspect', { snapshot_id: 'endpointslice' });
        const draft = await save('put', path + '/draft', { ...inspected.draft, observation: 'endpoints' });
        const finding = await save('post', path + '/check', { draft_revision: draft.draft.revision });
        await link(page, 'Certification catalog').click();
        const base = await enroll(page, pilotTitle);
        const overview = url + '/#' + base.slice(1);
        const attempts = base + '/attempts';
        const savedHistory: Form[] = [], savedDrafts: Form[] = [];
        for (const revision of [1, 2]) {
          const lesson = revision === 1 ? 'evaluate-grounded-answers' : 'supported-claims';
          const create = () => save('post', attempts, { lesson_id: lesson }, { 'Idempotency-Key': crypto.randomUUID() });
          const initial = await create();
          savedHistory.push(await save('post', attempts + '/' + initial.id + '/submit', { revision: initial.revision }));
          const active = await create();
          const q = active.questions[0] as Item;
          const selection = revision === 1 ? { option_id: q.options[0].id } : { option_ids: [q.options[0].id] };
          const partial: Form = await save('put', attempts + '/' + active.id + '/responses/' + q.id, { ...selection, revision: active.revision });
          savedDrafts.push(partial);
          install(packageRegistryPath, revision + 1);
          await page.goto(url + '/#certifications');
          expect((await read(base + '/progress')).course.enrolled_revision).toBe(revision);
          if (revision === 2) {
            await page.goto(overview);
            const mapping = page.getByRole('region', { name: 'Related practice from another course' });
            await expect(mapping).toContainText('Supporting observation met');
            await mapping.getByRole('link', { name: 'Open original checkpoint result' }).click();
            await expect(page).toHaveURL(u => u.hash === '#checkpoint/' + run.id + '/result/' + finding.id);
            await expect(page.getByTestId('checkpoint-feedback-evidence')).toContainText('Met');
            await page.goto(url + '/#certifications');
          }
          const upgraded = saved(page, base + '/upgrade');
          await button(page, 'Use release ' + (revision + 1)).click();
          expect((await upgraded).enrollment_id).toBe(base.split('/').pop());
          await expect(page).toHaveURL(overview);
        }

        const connection = page.getByRole('region', { name: 'Related practice from another course' });
        await expect(connection).toContainText('Supporting observation met');
        await connection.getByText('Mapping and evidence versions').click();
        await expect(connection).toContainText('Mapping revision 2');
        await expect(connection).toContainText('Package release 3');
        await expect(connection.getByRole('link', { name: 'Open original checkpoint result' }))
          .toHaveAttribute('href', new RegExp('#checkpoint/' + run.id + '/result/' + finding.id + '$'));
        await expect(connection.getByRole('link', { name: 'Preview related practice' }))
          .toHaveAttribute('href', '#' + base.slice(1) + '/lessons/supported-claims');
        const lesson = 'check-plan';
        const started = await save('post', attempts, { lesson_id: lesson }, { 'Idempotency-Key': crypto.randomUUID() });
        await page.goto(formUrl(url, base, started));
        await answer(page, started.questions[0], manifest().activities, true);
        await button(page, 'Save answers').click();
        await expect(page.getByRole('status')).toHaveText('Answers saved to your account.');
        // Move only this disposable form beyond its deadline. The two pilot drafts retain their actual server clocks.
        fixtureSql(databasePath, 'db.execute("UPDATE attempts SET deadline_at=started_at-1 WHERE id=?", (sys.argv[2],))\ndb.commit()', started.id);
        await coachApp.restartApp();
        await page.reload();
        await expect(page.getByText(/Time expired/)).toBeVisible();
        await expect(page.getByRole('heading', { name: '1 / ' + started.total, exact: true })).toBeVisible();
        await expect(button(page, 'Submit practice')).toHaveCount(0);
        const expired = await read(attempts + '/' + started.id);
        expect(expired).toMatchObject({ pack_revision: 3, score: 1, total: started.total, status: 'expired' });
        expect(expired.review.filter((r: { correct: boolean }) => r.correct)).toHaveLength(1);
        const session = await read('/auth/session');
        const late = await page.request.put(url + '/api/v1' + attempts + '/' + started.id + '/responses/' + started.questions[0].id, {
          headers: { Origin: url, 'X-CSRF-Token': session.csrf_token },
          data: { option_id: started.questions[0].options[0].id, revision: expired.revision },
        });
        expect(late.status()).toBe(409);
        expect((await late.json()).code).toBe('attempt_closed');

        for (const form of savedHistory) {
          await page.goto(formUrl(url, base, form));
          await expect(page.getByRole('heading', { name: '0 / ' + form.total, exact: true })).toBeVisible();
          expect(frozen(await read(attempts + '/' + form.id))).toEqual(frozen(form));
        }
        for (const form of savedDrafts) {
          await page.goto(formUrl(url, base, form));
          await expect(page.locator('time')).toHaveAttribute('datetime', form.deadline_at);
          await expect(page.locator('input:checked')).toHaveCount(1);
          expect(frozen(await read(attempts + '/' + form.id))).toEqual(frozen(form));
        }
        await page.goto(url + '/#history/' + cka.id + '/' + cka.lesson_id);
        await expect(page.getByTestId('archived-attempt-' + cka.id)).toContainText(cka.questions[0].prompt);
        expect((await read('/attempts/' + cka.id)).review).toEqual(ckaClosed.review);
        await page.goto(url + '/?fromEnrollment=' + base.split('/').pop() + '#checkpoint/' + run.id + '/result/' + finding.id);
        await expect(page.getByTestId('checkpoint-feedback-evidence')).toContainText('Met');
        expect((await read(path + '/results/' + finding.id)).feedback).toEqual(finding.feedback);
      });
  });
}

test('every assigned release 3 form withholds private grading before submission', { tag: '@restart-web' }, async ({ page, coachApp }) => {
  test.setTimeout(90_000);
  const { url, packageRegistryPath } = coachApp;
  const { read, save } = account(page, url);
  install(packageRegistryPath, 3);
  await setupOwner(page, url);
  await link(page, 'Certification catalog').click();
  const course = manifest();
  const base = await enroll(page, course.title);
  const progress = await read(base + '/progress');
  const assigned = new Set<string>();
  const hashes: string[] = [], explanations: string[] = [];
  const questions = Object.entries(course.activities).filter(([, a]) => a.kind === 'question');
  for (const [, { private_grading_sha256: hash }] of questions) {
    const key = blob(hash);
    hashes.push(hash);
    if (key.explanation) explanations.push(key.explanation);
    else explanations.push(...Object.values<string>(key.option_explanations));
  }
  const publicViews = [progress, await read('/certifications/releases')];
  for (const lesson of progress.lessons) {
    publicViews.push(await read(base + '/lessons/' + lesson.id));
    if (!lesson.question_count) continue;
    const form: Form = await save('post', base + '/attempts', { lesson_id: lesson.id }, { 'Idempotency-Key': crypto.randomUUID() });
    expect(form).toMatchObject({ pack_revision: 3, score: null, review: null, status: 'in_progress' });
    const reopened = await read(base + '/attempts/' + form.id);
    expect(frozen(reopened)).toEqual(frozen(form));
    publicViews.push(reopened);
    for (const q of form.questions) assigned.add(q.item_id);
  }
  expect([...assigned].sort()).toEqual(questions.map(([id]) => id).sort());
  const projected = JSON.stringify(publicViews);
  expect(projected).not.toMatch(/"correct_option_ids?"|"private_grading_sha256"|"option_explanations"|"review_lessons"/);
  for (const text of [...hashes, ...explanations]) expect(projected.includes(JSON.stringify(text))).toBe(false);
  // Production JS and generated client chunks must not contain answers that were withheld by the API.
  const build = process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR;
  if (build) {
    const folder = join(build, '.next', 'static');
    const files = readdirSync(folder, { recursive: true, encoding: 'utf8' }).filter(name => name.endsWith('.js'));
    expect(files.length).toBeGreaterThan(0);
    for (const file of files) {
      const script = readFileSync(join(folder, file), 'utf8');
      for (const text of [...hashes, ...explanations]) {
        expect(script.includes(text) || script.includes(JSON.stringify(text).slice(1, -1)), file).toBe(false);
      }
    }
  }
});
