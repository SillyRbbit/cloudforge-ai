import { spawn, spawnSync } from 'node:child_process';
import { mkdirSync, existsSync, readFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
if (process.argv.includes('--test')) {
  const { runTests } = await import('./test-e2e.mjs');
  const build = process.argv.includes('--production') && !process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR;
  try { process.exitCode = await runTests(build ? ['--build'] : [], true); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
  process.exit(process.exitCode);
}
const production = process.argv.includes('--production');
const apiPort = Number(process.env.CLOUDFORGE_API_PORT || 8000);
const webPort = Number(process.env.CLOUDFORGE_WEB_PORT || 3000);
if (![apiPort, webPort].every(p => Number.isInteger(p) && p > 1024 && p < 65536)) throw new Error('Use valid unprivileged ports.');
const python = resolve(root, '.venv/bin/python');
if (!existsSync(python) || !existsSync(resolve(root, 'node_modules/next/dist/bin/next'))) {
  console.error('Dependencies are missing. Run ./scripts/setup.sh first.');
  process.exit(1);
}
mkdirSync(resolve(root, '.data'), { recursive: true, mode: 0o700 });
const env = {
  ...process.env,
  PYTHONPATH: resolve(root, 'services/api'),
  CLOUDFORGE_DATABASE_URL: process.env.CLOUDFORGE_DATABASE_URL || `sqlite:///${resolve(root, '.data/cloudforge.sqlite3')}`,
  CLOUDFORGE_ALLOWED_ORIGINS: `http://127.0.0.1:${webPort},http://localhost:${webPort}`,
  CLOUDFORGE_API_URL: `http://127.0.0.1:${apiPort}`,
  NEXT_TELEMETRY_DISABLED: '1',
};
// Only the separate terminal verifier uses the operator's kubeconfig and run approval.
env.KUBECONFIG = '/dev/null';
for (const name of ['LAB_APPROVED_RUN', 'LAB_CONTEXT', 'LAB_API_ENDPOINT', 'LAB_CLUSTER_UID', 'LAB_WITNESS_NAMESPACE', 'LAB_STORAGE_CLASS', 'LAB_STORAGE_CLASS_UID']) delete env[name];
// Next freezes the API target at build time. A private demo must use its own API.
if (production) {
  const manifest = resolve(root, 'apps/web/.next/routes-manifest.json');
  const target = env.CLOUDFORGE_API_URL + '/v1/:path*';
  const rules = existsSync(manifest) && JSON.parse(readFileSync(manifest, 'utf8')).rewrites.afterFiles;
  if (!rules || !rules.some(rule => rule.source === '/api/v1/:path*' && rule.destination === target)) {
    console.error('Build the demo frontend with CLOUDFORGE_API_URL=' + env.CLOUDFORGE_API_URL + ' npm run build before starting it.');
    process.exit(1);
  }
}
// Explicit initialization precedes application startup; never performs destructive migration.
const init = spawnSync(python, ['-m', 'cloudforge', 'init-db'], { cwd: root, env, stdio: 'inherit' });
if (init.status !== 0) process.exit(init.status || 1);
const children = [];
let stopping = false;
function stop(code = 0) {
  if (stopping) return;
  stopping = true;
  for (const child of children) child.kill('SIGTERM');
  const timer = setTimeout(() => { for (const child of children) child.kill('SIGKILL'); process.exit(code); }, 3000);
  timer.unref();
  Promise.all(children.map(child => new Promise(r => child.exitCode !== null ? r() : child.once('exit', r)))).then(() => process.exit(code));
}
process.on('SIGINT', () => stop());
process.on('SIGTERM', () => stop());
function start(command, args, cwd) {
  const child = spawn(command, args, { cwd, env, stdio: 'inherit' });
  children.push(child);
  child.on('error', error => { console.error(error.message); stop(1); });
  child.on('exit', code => { if (!stopping) stop(code || 1); });
  return child;
}
start(python, ['-m', 'uvicorn', 'cloudforge.main:app', '--host', '127.0.0.1', '--port', String(apiPort)], root);
let ready = false;
for (let i = 0; i < 60 && !stopping; i++) {
  try { const r = await fetch(`http://127.0.0.1:${apiPort}/health`, { signal: AbortSignal.timeout(500) }); if (r.ok) { ready = true; break; } } catch {}
  await new Promise(r => setTimeout(r, 250));
}
if (!ready) { console.error('The API did not become ready. Check its error above.'); stop(1); }
else {
  start(process.execPath, [resolve(root, 'node_modules/next/dist/bin/next'), production ? 'start' : 'dev',
    '--hostname', '127.0.0.1', '--port', String(webPort)], resolve(root, 'apps/web'));
  console.log(`\nCloudForge AI: http://127.0.0.1:${webPort}\nCreate your personal owner account on first visit. Press Ctrl+C to stop.\n`);
}
