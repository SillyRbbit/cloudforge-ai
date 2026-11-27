import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

export const json = path => JSON.parse(readFileSync(path, 'utf8'));

// Start the real launcher. The child prints its own unique diagnostics path,
// so parallel test processes never have to discover the "latest" run.
export function launch(t, args, settings = {}) {
  const env = { PATH: process.env.PATH, HOME: process.env.HOME, ...settings };
  if (process.env.PLAYWRIGHT_BROWSERS_PATH) env.PLAYWRIGHT_BROWSERS_PATH = process.env.PLAYWRIGHT_BROWSERS_PATH;
  const child = spawn(process.execPath, ['scripts/test-e2e.mjs', ...args], { env, stdio: ['ignore', 'pipe', 'pipe'] });
  let output = '';
  for (const stream of [child.stdout, child.stderr]) stream.on('data', chunk => { output += chunk; });
  const finished = new Promise((done, reject) => {
    child.once('error', reject);
    child.once('close', done);
  });
  t.after(async () => {
    if (child.exitCode === null && child.signalCode === null) child.kill('SIGTERM');
    await finished;
  });
  return {
    child, finished, get output() { return output; },
    get diagnostics() {
      const path = output.match(/^Browser test diagnostics: (.+)$/m)?.[1];
      assert.ok(path?.startsWith(resolve('work/e2e/run-')) && path.endsWith('/diagnostics'), output);
      return path;
    },
    get runtime() { return join(dirname(this.diagnostics), 'runtime'); },
    async waitFor(pattern) {
      const deadline = Date.now() + 150000;
      while (!pattern.test(output) && child.exitCode === null && child.signalCode === null && Date.now() < deadline) await delay(25);
      assert.match(output, pattern, output);
    },
    async running() {
      await this.waitFor(/Running \d+ tests? using/);
      return json(join(this.diagnostics, 'ready.json'));
    },
    async ended(code) {
      assert.equal(await finished, code, output);
      assert.equal(existsSync(this.runtime), false, output);
      const timings = json(join(this.diagnostics, 'timings.json'));
      assert.equal(timings.exitCode, code);
      return timings;
    },
  };
}
