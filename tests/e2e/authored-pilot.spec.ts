import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
import { basename, dirname, join, resolve } from 'node:path';
import { devices, type Page } from '@playwright/test';
import type { EnrollmentAttempt } from '../../apps/web/lib/types';
import { expect, test } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';
import { learnerState } from './learner-database';

const edition = ['cloudforge', 'evidence-reading', 'local-1', '1'];
const reviews = resolve('services/api/cloudforge/authoring_reviews');
const python = resolve('.venv/bin/python');

function run(args: string[]) {
  return JSON.parse(execFileSync(python, args, {
    encoding: 'utf8', env: { ...process.env, PYTHONPATH: resolve('services/api') },
  }));
}

function json(path: string) { return JSON.parse(readFileSync(path, 'utf8')); }

function operator(registry: string) {
  const directory = dirname(registry);
  expect(basename(directory)).toMatch(/^cloudforge-coach-e2e-/);
  expect(basename(registry)).toBe('certifications.sqlite3');
  const workspace = join(directory, 'author');
  const policy = join(directory, 'sources.json');
  writeFileSync(policy, JSON.stringify({ cloudforge: ['learn.microsoft.com'], microsoft: ['learn.microsoft.com'] }), { mode: 0o600 });
  const author = (...args: string[]) => run([resolve('scripts/author-course.py'), '--workspace', workspace, ...args]);
  const packages = (...args: string[]) => run(['-m', 'cloudforge.packages', '--registry', registry, '--policy', policy, ...args]);
  author('init');
  author('edit', '--expected-revision', '1', '--body-variant', '2');
  const exported = author('export');
  const manifest = json(join(exported.bundle, 'descriptor.json')).manifest;
  const question = manifest.activities['classify-evidence'];
  const privateGrade = json(join(exported.bundle, 'blobs', question.private_grading_sha256));
  const stage = packages('import', exported.bundle).candidate;
  const material = packages('validate', stage);
  expect(material.digest).toBe(exported.digest);
  for (const role of ['technical', 'editorial']) {
    const record = json(join(reviews, material.digest, role + '.json'));
    expect(record).toMatchObject({ role, digest: material.digest });
    packages('review', stage, '--digest', record.digest, '--role', role, '--reviewer', record.reviewer, '--evidence', record.evidence);
  }
  packages('publish', stage);
  const backup = join(directory, 'published-before-activation.sqlite3');
  function copy(from: string, to: string) {
    execFileSync(python, ['-c', [
      'import sqlite3, sys',
      'from pathlib import Path',
      'with sqlite3.connect(Path(sys.argv[1]).resolve().as_uri()+"?mode=ro", uri=True) as src, sqlite3.connect(sys.argv[2]) as dst:',
      '    src.backup(dst)',
      '    assert dst.execute("PRAGMA integrity_check").fetchone()==("ok",)',
    ].join('\n'), from, to]);
  }
  copy(registry, backup);
  return {
    title: material.title as string, digest: material.digest as string,
    privateDigest: question.private_grading_sha256 as string, explanation: privateGrade.explanation as string,
    activate: () => packages('activate', ...edition, '--expected-generation', '0'),
    restore: () => copy(backup, registry),
  };
}

function withoutClock(result: EnrollmentAttempt) {
  const { server_now, ...snapshot } = result;
  return snapshot;
}

function record(page: Page, path: string) {
  return page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1' + path && r.request().method() === 'POST')
    .then(async r => { expect(r.ok(), await r.text()).toBe(true); return r.json(); });
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' reviewed offline authoring pilot', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('opens reviewed practice, preserves exact results across restart and rolls back only the disposable default',
      { tag: '@restart-web' }, async ({ page, browser, coachApp }) => {
        test.setTimeout(120_000);
        const { url, databasePath, packageRegistryPath } = coachApp;
        const { read, save } = account(page, url);
        const button = (name: string) => page.getByRole('button', { name, exact: true });
        const link = (name: string) => page.getByRole('link', { name, exact: true });
        await setupOwner(page, url);
        const extraOwner = coachApp.seedSecondOwner();
        const cka = await save('post', '/attempts', { lesson_id: 'cka-contexts' }, { 'Idempotency-Key': crypto.randomUUID() });
        const ckaGrade = await save('post', '/attempts/' + cka.id + '/submit', {});
        const run = await save('post', '/checkpoints/outage/start', {});
        const path = '/checkpoints/outage/' + run.id;
        const inspected = await save('post', path + '/inspect', { snapshot_id: 'endpointslice' });
        const draft = await save('put', path + '/draft', { ...inspected.draft, observation: 'endpoints' });
        const finding = await save('post', path + '/check', { draft_revision: draft.draft.revision });

        const history: EnrollmentAttempt[] = [];
        let ai = '';
        for (const [i, lesson] of ['evaluate-grounded-answers', 'supported-claims', 'integrated-capstone'].entries()) {
          const revision = i + 1;
          runInstaller(packageRegistryPath, revision);
          const card = (await read('/certifications')).courses.find((c: { certification_id: string }) => c.certification_id === 'ai-103');
          if (!ai) {
            const { vendor_id, certification_id, exam_version, package_revision, generation } = card;
            const enrolled = await save('post', '/enrollments', { vendor_id, certification_id, exam_version, package_revision, generation });
            ai = '/enrollments/' + enrolled.enrollment_id;
          } else {
            await save('post', ai + '/upgrade', { package_revision: revision, generation: card.generation });
          }
          const started = await save('post', ai + '/attempts', { lesson_id: lesson }, { 'Idempotency-Key': crypto.randomUUID() });
          history.push(await save('post', ai + '/attempts/' + started.id + '/submit', { revision: started.revision }));
        }
        const mapping = await read(ai + '/competency-connections');
        expect(mapping.connections[0].evidence.result_id).toBe(finding.id);
        const originalCatalog = await read('/certifications/releases');
        const beforePublication = learnerState(databasePath);
        const pilot = operator(packageRegistryPath);
        expect((await read('/certifications/releases')).active).toEqual(originalCatalog.active);
        expect(learnerState(databasePath)).toBe(beforePublication);
        pilot.activate();
        await link('Certification catalog').click();
        const card = page.getByRole('article', { name: pilot.title, exact: true });
        await expect(card).toContainText('1 question');
        const enrollment = record(page, '/enrollments');
        await card.getByRole('button', { name: 'Enroll', exact: true }).click();
        const base = '/enrollments/' + (await enrollment).enrollment_id;
        await button('Open lesson').click();
        await expect(page.getByRole('heading', { name: 'Worked example', exact: true })).toBeVisible();
        const started = record(page, base + '/attempts');
        await button('Start practice').click();
        const active: EnrollmentAttempt = await started;
        expect(active).toMatchObject({ total: 1, review: null, score: null, status: 'in_progress' });
        expect(active.questions[0].item_id).toBe('classify-evidence');
        const attemptPath = base + '/attempts/' + active.id;
        const activeOutputs = JSON.stringify([active, await read(base + '/progress'), await read(base + '/lessons/read-evidence'), await read('/certifications/releases')]);
        expect(activeOutputs).not.toMatch(/"private_grading_sha256"|"correct_option_ids?"|"option_explanations"/);
        expect(activeOutputs).not.toContain(pilot.privateDigest);
        expect(activeOutputs).not.toContain(pilot.explanation);
        await expect(page.getByRole('main')).not.toContainText(pilot.explanation);
        await page.getByRole('radio', { name: 'The duration is supported, but the reply leaves the germinated-seed count unanswered.', exact: true }).check();
        await button('Save answers').click();
        await expect(page.getByRole('status')).toHaveText('Answers saved to your account.');
        const closed = record(page, attemptPath + '/submit');
        await button('Submit practice').click();
        const result: EnrollmentAttempt = await closed;
        expect(result).toMatchObject({ id: active.id, score: 1, total: 1, status: 'submitted' });
        const bookmark = url + '/#' + attemptPath.slice(1);
        await expect(page).toHaveURL(bookmark);
        await expect(page.getByRole('main')).toContainText(pilot.explanation);
        await coachApp.restartApp();
        await page.reload();
        await expect(page).toHaveURL(bookmark);
        await expect(page.getByRole('heading', { name: '1 / 1', exact: true })).toBeVisible();
        expect(withoutClock(await read(attemptPath))).toEqual(withoutClock(result));

        const beforeRollback = learnerState(databasePath);
        await coachApp.restartApp(pilot.restore);
        await page.reload();
        const rolledBackCatalog = await read('/certifications/releases');
        expect(rolledBackCatalog.active).toEqual(originalCatalog.active);
        expect(rolledBackCatalog.releases).toContainEqual(expect.objectContaining({ certification_id: 'evidence-reading', digest: pilot.digest }));
        await expect(page.getByRole('main')).toContainText(pilot.explanation);
        expect(withoutClock(await read(attemptPath))).toEqual(withoutClock(result));
        for (const grade of history) {
          const old = ai + '/attempts/' + grade.id;
          await page.goto(url + '/#' + old.slice(1));
          await expect(page.getByRole('heading', { name: '0 / ' + grade.total, exact: true })).toBeVisible();
          expect(withoutClock(await read(old))).toEqual(withoutClock(grade));
        }
        expect(await read(ai + '/competency-connections')).toEqual(mapping);
        await page.goto(url + '/#' + ai.slice(1));
        await page.getByRole('link', { name: 'Open original checkpoint result' }).click();
        await expect(page).toHaveURL(u => u.hash === '#checkpoint/' + run.id + '/result/' + finding.id);
        await expect(page.getByTestId('checkpoint-feedback-evidence')).toContainText('Met');
        await page.goto(url + '/#history/' + cka.id + '/' + cka.lesson_id);
        await expect(page.getByTestId('archived-attempt-' + cka.id)).toContainText(cka.questions[0].prompt);
        expect((await read('/attempts/' + cka.id)).review).toEqual(ckaGrade.review);
        expect(learnerState(databasePath)).toBe(beforeRollback);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

        const other = await browser.newContext();
        try {
          const fresh = await other.newPage();
          await fresh.goto(url);
          await fresh.getByLabel('Email', { exact: true }).fill(extraOwner.email);
          await fresh.getByLabel('Password', { exact: true }).fill(extraOwner.password);
          // Hold the signed-in workspace load so its navigation readiness is deterministic.
          let finishLoading!: () => void;
          const loading = new Promise<void>(resolve => { finishLoading = resolve; });
          await fresh.route(url => url.pathname === '/api/v1/progress', async route => {
            await loading;
            await route.continue();
          }, { times: 1 });
          try {
            await fresh.getByRole('button', { name: 'Sign in', exact: true }).click();
            await expect(fresh.getByRole('heading', { name: 'Opening your workspace' })).toBeVisible();
            await expect(fresh.getByRole('link', { name: 'Certification catalog' })).toHaveCount(0);
          } finally {
            finishLoading();
          }
          await fresh.getByRole('link', { name: 'Certification catalog' }).click();
          await expect(fresh.getByRole('article', { name: 'Certified Kubernetes Administrator' })).toBeVisible();
          await expect(fresh.getByRole('article', { name: pilot.title, exact: true })).toHaveCount(0);
          const freshSession = await account(fresh, url).read('/auth/session');
          const unavailable = await fresh.request.post(url + '/api/v1/enrollments', {
            headers: { Origin: url, 'X-CSRF-Token': freshSession.csrf_token },
            data: { vendor_id: edition[0], certification_id: edition[1], exam_version: edition[2], package_revision: 1, generation: 1 },
          });
          expect(unavailable.status()).toBe(404);
          expect((await unavailable.json()).code).toBe('course_not_found');
          expect((await fresh.request.get(url + '/api/v1' + attemptPath)).status()).toBe(404);
        } finally {
          await other.close();
        }
      });
  });
}

function runInstaller(registry: string, revision: number) {
  run([resolve('scripts/install-ai103-pilot.py'), '--registry', registry, '--revision', String(revision)]);
}
