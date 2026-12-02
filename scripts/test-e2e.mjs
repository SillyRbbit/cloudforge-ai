import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { appendFileSync, closeSync, mkdirSync, mkdtempSync, openSync, rmSync, writeFileSync, writeSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { stripVTControlCharacters } from 'node:util';
import { options, prepareWeb, configureBuild, testEnvironment } from './e2e/workspace.mjs';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');

function groupExists(pid) {
  try {
    process.kill(-pid, 0);
    return true;
  } catch (error) {
    if (error.code === 'ESRCH') return false;
    // Darwin can report EPERM while the last child is waiting to be reaped.
    // Keep tracking the group until the kernel reports that it is gone.
    if (error.code === 'EPERM') return true;
    throw error;
  }
}

export async function stopGroup(pid) {
  for (const signal of ['SIGTERM', 'SIGKILL']) {
    let denied;
    try {
      process.kill(-pid, signal);
    } catch (error) {
      if (error.code === 'ESRCH') return;
      if (error.code !== 'EPERM') throw error;
      denied = error;
    }

    const deadline = performance.now() + 4000;
    for (;;) {
      if (!groupExists(pid)) return;
      if (performance.now() >= deadline) break;
      await delay(50);
    }
    if (denied) throw new Error(`${signal} to process group ${pid}: ${denied.message}`, { cause: denied });
  }
  throw new Error(`Process group ${pid} still exists after SIGKILL`);
}

export async function runTests(args, serveOnly = false, bookmarkPostgres) {
  const config = options(process.env, args);
  const base = join(root, 'work/e2e');
  mkdirSync(base, { recursive: true });
  const run = mkdtempSync(join(base, 'run-'));
  const diagnostics = join(run, 'diagnostics');
  mkdirSync(diagnostics);
  console.log('Browser test diagnostics: ' + diagnostics);
  if (process.env.GITHUB_ACTIONS === 'true' && process.env.GITHUB_OUTPUT) appendFileSync(process.env.GITHUB_OUTPUT, 'diagnostics=' + relative(root, diagnostics) + '\n');
  const log = openSync(join(diagnostics, 'server.log'), 'wx', 0o600);
  const temp = mkdtempSync('/tmp/cf-e2e-'); // Short enough for Chromium's Unix socket paths.
  const children = new Set();
  const controller = new AbortController();
  const { signal } = controller;
  const aborted = new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }));
  aborted.catch(() => {});
  const started = performance.now();
  let buildMs, readyAt, testsAt, testsEnd, webURL, apiURL, closing = false, exitCode = 1;
  const interrupt = name => { exitCode = name === 'SIGINT' ? 130 : 143; controller.abort(new Error('Received ' + name)); };
  process.on('SIGINT', interrupt);
  process.on('SIGTERM', interrupt);
  const startupTimer = setTimeout(() => controller.abort(new Error('Browser-test startup timed out.')), config.timeout);
  function launch(command, argv, env, cwd, service, stdio) {
    const child = spawn(command, argv, { cwd, env, detached: true, stdio: stdio ?? (service ? ['pipe', 'pipe', log] : 'inherit') });
    if (child.pid) children.add(child);
    child.once('exit', () => {
      if (!groupExists(child.pid)) children.delete(child);
    });
    child.on('error', err => controller.abort(err));
    if (service) {
      child.stdin.on('error', err => { if (!closing) controller.abort(err); });
      child.once('exit', (code, sig) => {
        if (!closing) controller.abort(new Error(service + ' exited (' + (sig || code) + '). See server.log.'));
      });
    }
    return child;
  }
  function announced(child, pattern) {
    return Promise.race([aborted, new Promise(resolvePort => {
      createInterface({ input: child.stdout }).on('line', line => {
        if (closing) return;
        writeSync(log, line + '\n');
        const match = stripVTControlCharacters(line).match(pattern);
        if (match) resolvePort(Number(match[1]));
      });
    })]);
  }
  try {
    const env = testEnvironment(root, run, temp);
    const challenge = randomUUID();
    const api = launch(join(root, '.venv/bin/python'), ['-B', join(root, 'scripts/e2e/api.py'), String(config.api), String(config.web), challenge],
      env, root, 'API');
    apiURL = 'http://127.0.0.1:' + await announced(api, /^Bound API (\d+)$/);
    const web = prepareWeb(root, run, config.build);
    env.CLOUDFORGE_API_URL = apiURL;
    if (config.freshBuild) {
      const building = performance.now();
      const builder = launch(process.execPath, [join(root, 'node_modules/next/dist/bin/next'), 'build'],
        env, web, null, ['ignore', log, log]);
      const code = await Promise.race([aborted, new Promise(done => builder.once('exit', done))]);
      if (code !== 0) throw new Error('Production build failed. See server.log.');
      buildMs = Math.round(performance.now() - building);
    }
    if (config.build || config.freshBuild) {
      configureBuild(web, apiURL, Boolean(config.build));
      env.CLOUDFORGE_TEST_BUILT_WEB_DIR = web;
    }
    const next = launch(process.execPath, [join(root, 'node_modules/next/dist/bin/next'), env.CLOUDFORGE_TEST_BUILT_WEB_DIR ? 'start' : 'dev',
      '--hostname', '127.0.0.1', '--port', String(config.web)], env, web, 'Next');
    const webPort = await announced(next, /Local:\s+http:\/\/127\.0\.0\.1:(\d+)/);
    if (config.web && webPort !== config.web) throw new Error('Next did not bind the requested web port.');
    webURL = 'http://127.0.0.1:' + webPort;
    api.stdin.end(String(webPort) + '\n');
    // Responses must come through our frontend and match the disposable API.
    for (;;) {
      signal.throwIfAborted();
      let response;
      try {
        response = await fetch(webURL + '/api/v1/__e2e_ready', { redirect: 'error',
          signal: AbortSignal.any([signal, AbortSignal.timeout(1500)]) });
      } catch { signal.throwIfAborted(); }
      if (response?.ok) {
        if (await response.text() !== challenge) throw new Error('Wrong API behind the test frontend.');
        break;
      }
      await delay(100, undefined, { signal });
    }
    clearTimeout(startupTimer);
    readyAt = performance.now();
    env.TEST_BASE_URL = webURL;
    const ready = { webURL, apiURL, startupMs: Math.round(readyAt - started) };
    writeFileSync(join(diagnostics, 'ready.json'), JSON.stringify(ready) + '\n');
    console.log(`Test frontend ${webURL}, API ${apiURL}, startup ${ready.startupMs} ms.`);
    if (serveOnly) await aborted;
    testsAt = performance.now();
    const runnerEnv = bookmarkPostgres ? {
      ...env, CLOUDFORGE_E2E_BOOKMARK_POSTGRES: bookmarkPostgres.url, PGPASSFILE: bookmarkPostgres.passfile,
    } : env;
    const runner = launch(process.execPath, [join(root, 'node_modules/@playwright/test/cli.js'), 'test', ...config.args], runnerEnv, root);
    exitCode = await Promise.race([aborted, new Promise(done => runner.once('exit', code => done(code ?? 1)))]);
  } catch (error) {
    const message = signal.aborted ? signal.reason.message : error.message;
    console.error(message);
    writeSync(log, message + '\n');
  } finally {
    testsEnd = performance.now();
    closing = true;
    clearTimeout(startupTimer);
    const stopped = await Promise.allSettled([...children].map(child => stopGroup(child.pid)));
    const failures = stopped.filter(result => result.status === 'rejected');
    if (failures.length) {
      exitCode = 1;
      for (const { reason } of failures) {
        console.error(reason.message);
        writeSync(log, reason.message + '\n');
      }
    } else {
      rmSync(temp, { recursive: true, force: true });
      rmSync(join(run, 'runtime'), { recursive: true, force: true });
    }
    closeSync(log);
    const timings = { buildMs: buildMs ?? null, startupMs: Math.round((readyAt ?? testsEnd) - started),
      testMs: testsAt === undefined ? null : Math.round(testsEnd - testsAt), exitCode };
    writeFileSync(join(diagnostics, 'timings.json'), JSON.stringify(timings) + '\n');
    console.log('Browser test timing: ' + JSON.stringify(timings));
    process.off('SIGINT', interrupt);
    process.off('SIGTERM', interrupt);
  }
  return exitCode;
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  try { process.exitCode = await runTests(process.argv.slice(2)); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
