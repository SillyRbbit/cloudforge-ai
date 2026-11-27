import { spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, openSync, closeSync, readFileSync, rmSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const work = resolve(root, 'work');
mkdirSync(work, { recursive: true });
async function occupied(port) {
  return new Promise(resolve => {
    const socket = net.createConnection({ host: '127.0.0.1', port });
    socket.once('connect', () => { socket.destroy(); resolve(true); });
    socket.once('error', () => resolve(false));
  });
}
if (await occupied(3001) || await occupied(8001)) {
  console.error('Test ports 3001/8001 are in use. Stop the previous test server before running this command.');
  process.exit(1);
}
const forwarded = process.argv.slice(2).filter(arg => arg !== '--smoke');
const smoke = process.argv.slice(2).includes('--smoke');
if (smoke && forwarded.length) throw new Error('--smoke cannot be combined with other test selectors.');
const builtWeb = process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR;
if (smoke && !builtWeb) throw new Error('Set CLOUDFORGE_TEST_BUILT_WEB_DIR to the production test build for the smoke check.');
if (builtWeb) {
  // Next.js freezes rewrites at build time. Never send fixture accounts to the personal API.
  const manifest = JSON.parse(readFileSync(resolve(builtWeb, '.next/routes-manifest.json'), 'utf8'));
  const apiRoute = manifest.rewrites.afterFiles.find(rule => rule.source === '/api/v1/:path*');
  if (apiRoute?.destination !== 'http://127.0.0.1:8001/v1/:path*') {
    throw new Error('Rebuild the test frontend with CLOUDFORGE_API_URL=http://127.0.0.1:8001.');
  }
}
const directory = mkdtempSync(resolve(work, 'browser-test-'));
const logPath = resolve(work, 'e2e-server.log');
const log = openSync(logPath, 'w', 0o600);
const server = spawn(process.execPath, [resolve(root, 'scripts/dev.mjs'), '--test'], {
  cwd: root, stdio: ['ignore', log, log],
  env: { ...process.env, CLOUDFORGE_TEST_DATABASE_URL: `sqlite:///${resolve(directory, 'state.sqlite3')}` },
});
let result = 1;
let testProcess;
let cleaning = false;
async function cleanup() {
  if (cleaning) return;
  cleaning = true;
  testProcess?.kill('SIGTERM');
  server.kill('SIGTERM');
  await Promise.race([new Promise(r => server.exitCode !== null ? r() : server.once('exit', r)), new Promise(r => setTimeout(r, 4000))]);
  closeSync(log);
  // Only this invocation's freshly generated directory is removed.
  rmSync(directory, { recursive: true, force: true });
}
process.on('SIGINT', () => void cleanup().then(() => process.exit(130)));
process.on('SIGTERM', () => void cleanup().then(() => process.exit(143)));
try {
  console.log('Starting a fresh disposable learning workspace for browser tests…');
  let ready = false;
  for (let i = 0; i < 120; i++) {
    if (server.exitCode !== null) break;
    try {
      const response = await fetch('http://127.0.0.1:3001/api/v1/auth/session', { signal: AbortSignal.timeout(1000) });
      if (response.ok) { ready = true; break; }
    } catch {}
    await new Promise(r => setTimeout(r, 500));
  }
  if (!ready) throw new Error(`Test server did not start. Inspect ${logPath}`);
  const args = [resolve(root, 'node_modules/@playwright/test/cli.js'), 'test'];
  if (smoke) args.push('--grep', '@smoke');
  else args.push(...forwarded);
  testProcess = spawn(process.execPath, args, {
    cwd: root, stdio: 'inherit', env: { ...process.env, TEST_BASE_URL: 'http://127.0.0.1:3001' },
  });
  result = await new Promise(r => { testProcess.once('exit', code => r(code ?? 1)); testProcess.once('error', () => r(1)); });
} catch (error) { console.error(error.message); }
finally { await cleanup(); }
process.exit(result);
