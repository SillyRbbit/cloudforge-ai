// No Playwright test runner, persisted session, traces, screenshots or reporters.
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { symlinkSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { once } from 'node:events';
import { createRequire } from 'node:module';
import { configureBuild, prepareWeb } from './e2e/workspace.mjs';

const require = createRequire(import.meta.url);
const [mode, source, run, fd, origin] = process.argv.slice(2);
// Exit codes 10–15 correspond to the public labels in recovery_browser.STAGES.
let failureCode = 10;
let browser, server, app;
async function close() {
  if (browser) await browser.close();
  if (server?.listening) {
    server.closeAllConnections();
    await new Promise(done => server.close(done));
  }
  if (app) await app.close();
}
process.once('SIGTERM', () => close().finally(() => process.exit(143)));

async function journey() {
  const { chromium, expect } = require('@playwright/test');
  const next = require('next');
  // The asynchronous Next build can download a missing compiler. Its sync
  // transform uses only the installed native binding, so check it first.
  require('next/dist/build/swc').transformSync('const available = true', {});
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  const { credentials, expected, bookmarks } = JSON.parse(Buffer.concat(chunks));
  browser = await chromium.launch({ timeout: 12000 });
  failureCode = 11;
  const web = prepareWeb(source, run);
  symlinkSync(dirname(dirname(require.resolve('next/package.json'))),
    join(run, 'runtime/node_modules'), 'dir');
  const build = spawn(process.execPath, [require.resolve('next/dist/bin/next'), 'build', '--webpack'],
    { cwd: web, stdio: 'ignore' });
  const [status] = await once(build, 'exit');
  if (status !== 0) throw new Error();
  configureBuild(web, process.env.CLOUDFORGE_API_URL, false);
  const port = Number(new URL(origin).port);
  app = next({ dev: false, dir: web, hostname: '127.0.0.1', port });
  await app.prepare();
  server = createServer(app.getRequestHandler());
  server.listen({ fd: Number(fd) });
  await once(server, 'listening');

  failureCode = 12;
  const context = await browser.newContext({ serviceWorkers: 'block' });
  await context.route('**/*', route => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(7000);
  await page.goto(origin);
  await page.getByLabel('Email', { exact: true }).fill(credentials.email);
  await page.getByLabel('Password', { exact: true }).fill(credentials.password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('link', { name: 'Certification catalog', exact: true })).toBeVisible();

  failureCode = 13;
  if (mode === 'capture') {
    await page.goto(origin + '/#enrollments/' + expected.enrollment);
    const saved = page.getByRole('region', { name: 'Saved practice' });
    const paths = {};
    for (const [key, label] of [['result', 'Open result'], ['draft', 'Resume practice']]) {
      const link = saved.getByRole('link', { name: label, exact: true });
      await expect(link).toBeVisible();
      const url = new URL(await link.getAttribute('href'), page.url());
      if (url.origin !== origin) throw new Error();
      paths[key] = url.pathname + url.search + url.hash;
    }
    writeFileSync(join(run, 'bookmarks.json'), JSON.stringify(paths), { flag: 'wx', mode: 0o600 });
    return;
  }

  for (const key of ['result', 'draft']) {
    // Check identity independently of the route we are about to navigate to.
    const canonical = '/#enrollments/' + expected.enrollment + '/attempts/' + expected[key];
    failureCode = 13;
    const target = new URL(bookmarks[key], origin);
    if (target.origin !== origin) throw new Error();
    await page.goto(target.href);
    for (const reload of [false, true]) {
      failureCode = 13;
      if (reload) await page.reload();
      await expect(page).toHaveURL(origin + canonical);
      const practice = page.getByRole('region', { name: 'Course practice' });
      if (key === 'result') {
        failureCode = 14;
        await expect(practice.getByRole('heading', { name: 'Practice result', exact: true })).toBeVisible();
        await expect(practice.getByRole('heading', { name: expected.score + ' / ' + expected.total, exact: true })).toBeVisible();
        await expect(practice.getByText('Submitted · Knowledge check', { exact: true })).toBeVisible();
      } else {
        failureCode = 15;
        await expect(practice.getByRole('heading', { name: 'Knowledge practice', exact: true })).toBeVisible();
        const answer = practice.getByRole('group', { name: expected.question, exact: true })
          .getByRole('radio', { name: expected.answer, exact: true });
        await expect(answer).toBeVisible();
        await expect(answer).toBeChecked();
        await expect(practice.getByRole('button', { name: 'Submit practice', exact: true })).toBeEnabled();
        await expect(practice.locator('time')).toHaveAttribute('datetime', expected.deadline);
      }
    }
  }
}

try {
  await journey();
  await close();
  process.exit(0);
} catch {
  // Never forward assertion diagnostics containing page content or credentials.
  await close().catch(() => {});
  process.exit(failureCode);
}
