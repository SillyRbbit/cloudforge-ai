// Run on demand with the same read-only production template used by both launchers.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { createConnection } from 'node:net';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import test from 'node:test';
import { json, launch } from './e2e-harness.mjs';

async function closed(origin) {
  const socket = createConnection(Number(new URL(origin).port), '127.0.0.1');
  const result = await new Promise(done => {
    socket.once('connect', () => done('connected'));
    socket.once('error', error => done(error.code));
  });
  socket.destroy();
  assert.equal(result, 'ECONNREFUSED', origin);
}

async function owner(origin) {
  const base = origin + '/api/v1';
  const response = await fetch(base + '/auth/session');
  const session = await response.json();
  assert.equal(session.setup_required, true);
  const setup = await fetch(base + '/auth/setup', { method: 'POST', headers: {
    origin, 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf_token,
    cookie: response.headers.get('set-cookie').split(';')[0],
  }, body: JSON.stringify({ email: 'isolation@cloudforge.test', password: 'Synthetic-test-only-2026!', display_name: 'Isolation' }) });
  assert.equal(setup.status, 200);
  return setup.headers.get('set-cookie').split(';')[0];
}

test('interrupting a production test preserves a concurrent real browser run', { timeout: 180000 }, async t => {
  const template = resolve(process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR ?? 'apps/web');
  const routesFile = join(template, '.next/routes-manifest.json');
  const routesBefore = readFileSync(routesFile, 'utf8');
  const personal = mkdtempSync(join(tmpdir(), 'cf-synthetic-personal-'));
  t.after(() => rmSync(personal, { recursive: true, force: true }));
  const sentinel = join(personal, 'untouched');
  writeFileSync(sentinel, 'synthetic personal data');
  const env = { CLOUDFORGE_TEST_BUILT_WEB_DIR: template, CLOUDFORGE_PACKAGE_REGISTRY: sentinel,
    CLOUDFORGE_DATABASE_URL: 'sqlite:///' + sentinel, CLOUDFORGE_TEST_DATABASE_URL: 'sqlite:///' + sentinel,
    TEST_BASE_URL: 'http://invalid.invalid', PLAYWRIGHT_HTML_OUTPUT_DIR: sentinel };

  const stopped = launch(t, ['course-switching.spec.ts', '--repeat-each=2'], env);
  const survivor = launch(t, ['course-switching.spec.ts'], env);
  const [a, b] = await Promise.all([stopped.running(), survivor.running()]);
  assert.equal(new Set([a.apiURL, a.webURL, b.apiURL, b.webURL]).size, 4);
  assert.notEqual(stopped.diagnostics, survivor.diagnostics);
  for (const [run, urls] of [[stopped, a], [survivor, b]]) {
    const routes = json(join(run.runtime, 'apps/web/.next/routes-manifest.json'));
    assert.equal(routes.rewrites.afterFiles[0].destination, urls.apiURL + '/v1/:path*');
  }
  assert.notEqual(statSync(join(stopped.runtime, 'learner.sqlite3')).ino, statSync(join(survivor.runtime, 'learner.sqlite3')).ino);
  execFileSync(resolve('.venv/bin/python'), ['-B', 'scripts/install-ai103-pilot.py', '--registry', join(stopped.runtime, 'registry.sqlite3')]);
  const catalog = async (origin, cookie) => {
    const res = await fetch(origin + '/api/v1/certifications', { headers: { cookie } });
    assert.equal(res.status, 200);
    return res.text();
  };
  const cookieA = await owner(a.webURL);
  const cookieB = await owner(b.webURL); // The same account can only be created once in each database.
  assert.match(await catalog(a.webURL, cookieA), /ai-103/);
  assert.doesNotMatch(await catalog(b.webURL, cookieB), /ai-103/);

  // Let a real browser journey finish before interrupting the remaining work.
  await stopped.waitFor(/✓.*@restart-web/);
  assert.ok(stopped.child.kill('SIGTERM'));
  const interrupted = await stopped.ended(143);
  await Promise.all([closed(a.apiURL), closed(a.webURL)]);
  assert.equal((await fetch(b.webURL + '/api/v1/auth/session', { headers: { cookie: cookieB } })).status, 200);
  const completed = await survivor.ended(0);
  assert.match(survivor.output, /4 passed/);
  await Promise.all([closed(b.apiURL), closed(b.webURL)]);
  assert.ok(existsSync(join(survivor.diagnostics, 'playwright-report/index.html')));
  assert.ok(existsSync(join(survivor.diagnostics, 'test-results/.last-run.json')));
  assert.equal(readFileSync(sentinel, 'utf8'), 'synthetic personal data');
  assert.equal(readFileSync(routesFile, 'utf8'), routesBefore);
  t.diagnostic(JSON.stringify({ interrupted: { ...a, ...interrupted }, completed: { ...b, ...completed } }));
});
