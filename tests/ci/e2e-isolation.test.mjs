import assert from 'node:assert/strict';
import { once } from 'node:events';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import test from 'node:test';
import { configureBuild, options, prepareWeb, testEnvironment } from '../../scripts/e2e/workspace.mjs';
import { launch } from './e2e-harness.mjs';
import { stopGroup } from '../../scripts/test-e2e.mjs';

function scratch(t) {
  const dir = mkdtempSync(join(tmpdir(), 'cf-isolation-check-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test('ports, timeouts, production modes and forwarded selectors', () => {
  for (const value of ['0', '-1', '1024', '65536', '1.5', '1e4', '4200x', '']) {
    assert.throws(() => options({ CLOUDFORGE_TEST_WEB_PORT: value }, []), /integer/);
    assert.throws(() => options({ CLOUDFORGE_TEST_API_PORT: value }, []), /integer/);
  }
  assert.throws(() => options({ CLOUDFORGE_TEST_WEB_PORT: '4242', CLOUDFORGE_TEST_API_PORT: '4242' }, []), /distinct/);
  assert.throws(() => options({ CLOUDFORGE_TEST_STARTUP_TIMEOUT_MS: '0' }, []), /timeout/);
  assert.throws(() => options({ CLOUDFORGE_TEST_BUILT_WEB_DIR: 'apps/web' }, ['--build']), /Choose/);
  assert.throws(() => options({}, ['--smoke']), /production/);
  assert.throws(() => options({}, ['--build', '--smoke', '--shard=1/4']), /selectors/);
  for (const flag of ['--output=/tmp', '-c', '--config', '--reporter=html', '--last-failed-file']) {
    assert.throws(() => options({}, [flag]), /owns/);
  }
  const args = ['course-switching.spec.ts', '--grep', 'desktop', '--shard=1/4'];
  assert.deepEqual(options({}, ['--build', ...args]).args, args);
  assert.deepEqual(options({}, ['--build', '--smoke']).args, ['--grep', '@smoke']);
  assert.equal(options({}, []).api, 0);
  assert.equal(options({ CLOUDFORGE_TEST_WEB_PORT: '45555' }, []).web, 45555);
});

test('child configuration confines writable state to the invocation', t => {
  const run = scratch(t);
  for (const key of ['CLOUDFORGE_PACKAGE_REGISTRY', 'CLOUDFORGE_DATABASE_URL', 'CLOUDFORGE_TEST_DATABASE_URL',
    'LAB_APPROVED_RUN', 'TEST_BASE_URL', 'PWTEST_CACHE_DIR', 'PLAYWRIGHT_HTML_OUTPUT_DIR', 'NODE_OPTIONS', 'PGHOST']) {
    const old = process.env[key];
    process.env[key] = 'personal-sentinel';
    t.after(() => { if (old === undefined) delete process.env[key]; else process.env[key] = old; });
  }
  const env = testEnvironment(resolve('.'), run, run);
  assert.ok(!Object.values(env).includes('personal-sentinel'));
  assert.equal(env.CLOUDFORGE_PACKAGE_REGISTRY, join(run, 'runtime/registry.sqlite3'));
  assert.equal(env.CLOUDFORGE_DATABASE_URL, 'sqlite:///' + join(run, 'runtime/learner.sqlite3'));
  assert.equal(env.KUBECONFIG, '/dev/null');
  assert.equal(env.TMPDIR, run);
});

test('private frontend copies omit dotenv files and writable build caches', t => {
  const source = scratch(t);
  const run = scratch(t);
  mkdirSync(join(source, '.next/cache'), { recursive: true });
  writeFileSync(join(source, 'package.json'), JSON.stringify({ name: '@cloudforge/web' }));
  writeFileSync(join(source, '.env.production.local'), 'CLOUDFORGE_API_URL=http://personal.invalid');
  writeFileSync(join(source, '.next/cache/old'), 'shared cache');
  writeFileSync(join(source, '.next/BUILD_ID'), 'synthetic');
  const privateWeb = prepareWeb(resolve('.'), run, source);
  assert.equal(existsSync(join(privateWeb, '.env.production.local')), false);
  assert.equal(existsSync(join(privateWeb, '.next/cache')), false);
  writeFileSync(join(privateWeb, '.next/BUILD_ID'), 'private copy');
  assert.equal(readFileSync(join(source, '.next/BUILD_ID'), 'utf8'), 'synthetic');
});

test('both frozen rewrite manifests must match before rebinding', t => {
  const dir = scratch(t);
  const dist = join(dir, '.next');
  mkdirSync(dist);
  const rules = port => ({ beforeFiles: [], afterFiles: [{ source: '/api/v1/:path*',
    destination: 'http://127.0.0.1:' + port + '/v1/:path*' }], fallback: [] });
  const write = (name, value) => writeFileSync(join(dist, name), JSON.stringify(value));
  write('routes-manifest.json', { version: 3, rewrites: rules(8001) });
  const server = { version: 1, config: { distDir: '.next', _originalRewrites: rules(8000) } };
  write('required-server-files.json', server);
  assert.throws(() => configureBuild(dir, 'http://127.0.0.1:49000', true), /Incompatible/);
  server.config._originalRewrites = rules(8001);
  write('required-server-files.json', server);
  assert.throws(() => configureBuild(dir, 'http://127.0.0.1:49000', false), /Incompatible/);
  configureBuild(dir, 'http://127.0.0.1:49000', true);
  for (const name of ['routes-manifest.json', 'required-server-files.json', 'required-server-files.js'])
    assert.match(readFileSync(join(dist, name), 'utf8'), /127\.0\.0\.1:49000\/v1/);
});

test('cleanup waits through a denied group probe until the child is reaped', async t => {
  const signals = [];
  t.mock.method(process, 'kill', (id, signal) => {
    assert.equal(id, -23456);
    signals.push(signal);
    if (signal === 'SIGTERM') return true;
    assert.equal(signal, 0);
    const code = signals.length === 2 ? 'EPERM' : 'ESRCH';
    throw Object.assign(new Error('kill ' + code), { code });
  });
  await stopGroup(23456);
  assert.deepEqual(signals, ['SIGTERM', 0, 0]);
});

test('cleanup reports a permission failure when the group persists', async t => {
  const denied = Object.assign(new Error('kill EPERM'), { code: 'EPERM' });
  t.mock.method(process, 'kill', (id, signal) => {
    assert.equal(id, -23456);
    assert.ok(signal === 'SIGTERM' || signal === 0);
    throw denied;
  });
  await assert.rejects(stopGroup(23456), { message: /SIGTERM.*23456.*EPERM/, cause: denied });
});

test('occupied explicit ports leave the existing listener running and untouched', async t => {
  let hits = 0;
  const listener = createServer((_, res) => { hits++; res.end('unrelated'); });
  listener.listen(0, '127.0.0.1');
  await once(listener, 'listening');
  t.after(() => new Promise(done => listener.close(done)));
  const port = String(listener.address().port);
  for (const key of ['CLOUDFORGE_TEST_API_PORT', 'CLOUDFORGE_TEST_WEB_PORT']) {
    const run = launch(t, ['--list'], { [key]: port });
    assert.equal((await run.ended(1)).testMs, null);
    assert.match(readFileSync(join(run.diagnostics, 'server.log'), 'utf8'), /[Aa]ddress already in use|EADDRINUSE/);
    assert.equal(existsSync(join(run.diagnostics, 'ready.json')), false);
  }
  assert.equal(hits, 0);
  assert.equal(await (await fetch('http://127.0.0.1:' + port)).text(), 'unrelated');
});

test('startup timeout and missing template retain diagnostics and remove runtime', async t => {
  const dir = scratch(t);
  for (const [env, message] of [
    [{ CLOUDFORGE_TEST_STARTUP_TIMEOUT_MS: '1' }, /timed out/],
    [{ CLOUDFORGE_TEST_BUILT_WEB_DIR: dir }, /package\.json/],
  ]) {
    const run = launch(t, ['--list'], env);
    assert.equal((await run.ended(1)).testMs, null);
    assert.match(readFileSync(join(run.diagnostics, 'server.log'), 'utf8'), message);
  }
});

test('a failing Playwright selection preserves its report and releases explicit ports', async t => {
  const listeners = [createServer(), createServer()];
  await Promise.all(listeners.map(server => new Promise(done => server.listen(0, '127.0.0.1', done))));
  const [api, web] = listeners.map(server => server.address().port);
  await Promise.all(listeners.map(server => new Promise(done => server.close(done))));
  const run = launch(t, ['fixture-that-does-not-exist.spec.ts'], {
    CLOUDFORGE_TEST_API_PORT: String(api), CLOUDFORGE_TEST_WEB_PORT: String(web),
  });
  const timing = await run.ended(1);
  assert.ok(timing.testMs > 0);
  assert.match(run.output, /No tests found/);
  const ready = JSON.parse(readFileSync(join(run.diagnostics, 'ready.json'), 'utf8'));
  assert.equal(ready.apiURL, 'http://127.0.0.1:' + api);
  assert.equal(ready.webURL, 'http://127.0.0.1:' + web);
  assert.ok(existsSync(join(run.diagnostics, 'playwright-report/index.html')));
  for (const origin of [ready.webURL, ready.apiURL])
    await assert.rejects(fetch(origin), error => error.cause?.code === 'ECONNREFUSED');
});
