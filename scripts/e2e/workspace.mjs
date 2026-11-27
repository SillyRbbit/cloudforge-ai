import { cpSync, lstatSync, mkdirSync, readFileSync, readdirSync, symlinkSync, writeFileSync } from 'node:fs';
import { basename, join, resolve } from 'node:path';
import { homedir, platform } from 'node:os';

function integerSetting(value, name, min, max) {
  if (!/^\d+$/.test(value) || Number(value) < min || Number(value) > max)
    throw new Error(`${name} must be an integer from ${min} through ${max}.`);
  return Number(value);
}

export function options(env, args) {
  const port = name => env[name] === undefined ? 0 : integerSetting(env[name], name, 1025, 65535);
  const api = port('CLOUDFORGE_TEST_API_PORT');
  const web = port('CLOUDFORGE_TEST_WEB_PORT');
  if (api && api === web) throw new Error('Test API and web ports must be distinct.');
  const build = env.CLOUDFORGE_TEST_BUILT_WEB_DIR;
  const freshBuild = args.includes('--build');
  if (freshBuild && build) throw new Error('Choose --build or CLOUDFORGE_TEST_BUILT_WEB_DIR.');
  args = args.filter(arg => arg !== '--build');
  if (args.some(arg => /^(--(config|output|reporter|last-failed-file)(=|$)|-c)/.test(arg)))
    throw new Error('The isolated launcher owns the Playwright config, reporters and output paths.');
  const smoke = args.includes('--smoke');
  if (smoke && (!(freshBuild || build) || args.length !== 1)) throw new Error('--smoke requires a production test build and no other selectors.');
  return { api, web, build, freshBuild, args: smoke ? ['--grep', '@smoke'] : args,
    timeout: integerSetting(env.CLOUDFORGE_TEST_STARTUP_TIMEOUT_MS ?? '180000', 'Startup timeout (ms)', 1, 300000) };
}

export function testEnvironment(root, run, temp) {
  const home = join(temp, 'home');
  mkdirSync(home, { recursive: true });
  const cache = platform() === 'darwin' ? join(homedir(), 'Library/Caches') :
    process.env.XDG_CACHE_HOME || join(homedir(), '.cache');
  // Only carry execution prerequisites. In particular, no personal database,
  // registry, approval, dotenv, proxy, debugger or Playwright output overrides.
  const inherited = {};
  for (const key of ['PATH', 'LANG', 'LC_ALL', 'TZ', 'CI'])
    if (process.env[key]) inherited[key] = process.env[key];
  return { ...inherited, HOME: home, TMPDIR: temp, TMP: temp, TEMP: temp,
    PYTHONPATH: join(root, 'services/api'), PYTHONDONTWRITEBYTECODE: '1',
    NEXT_TELEMETRY_DISABLED: '1', KUBECONFIG: '/dev/null', CLOUDFORGE_E2E_RUN_DIR: run,
    CLOUDFORGE_DATABASE_URL: 'sqlite:///' + join(run, 'runtime/learner.sqlite3'),
    CLOUDFORGE_PACKAGE_REGISTRY: join(run, 'runtime/registry.sqlite3'),
    PLAYWRIGHT_BROWSERS_PATH: process.env.PLAYWRIGHT_BROWSERS_PATH || join(cache, 'ms-playwright') };
}

function validateRewrite(rules, expected) {
  const entry = rules?.afterFiles?.[0];
  if (rules?.beforeFiles?.length !== 0 || rules?.fallback?.length !== 0 || rules?.afterFiles?.length !== 1 ||
      entry?.source !== '/api/v1/:path*' || entry.destination !== expected + '/v1/:path*')
    throw new Error('Incompatible build. Expected one /api/v1 rewrite to ' + expected + '/v1/:path*.');
  return entry;
}

export function prepareWeb(root, run, build) {
  const web = join(run, 'runtime/apps/web');
  const source = resolve(build || join(root, 'apps/web'));
  const skip = new Set(['node_modules', '.next', '.git', '.data', 'work']);
  mkdirSync(web, { recursive: true });
  function copy(from, to) {
    cpSync(from, to, { recursive: true, filter: file => {
      const name = basename(file);
      if (skip.has(name) || name.startsWith('.env') || name.endsWith('.tsbuildinfo')) return false;
      if (lstatSync(file).isSymbolicLink()) throw new Error('Unsupported symlink in the frontend template: ' + file);
      return true;
    } });
  }
  if (JSON.parse(readFileSync(join(source, 'package.json'), 'utf8')).name !== '@cloudforge/web')
    throw new Error('Expected a CloudForge frontend directory.');
  for (const name of readdirSync(source)) copy(join(source, name), join(web, name));
  symlinkSync(join(root, 'packages'), join(run, 'runtime/packages'), 'dir');
  if (build) {
    const dist = join(web, '.next');
    mkdirSync(dist);
    for (const name of readdirSync(join(source, '.next'))) {
      if (name !== 'dev' && name !== 'cache') copy(join(source, '.next', name), join(dist, name));
    }
  }
  return web;
}

// Next start consumes the frozen rewrites. Only rebind a copy of a build
// explicitly compiled for the test marker, and validate fresh builds as well.
export function configureBuild(web, api, fromTemplate) {
  const dist = join(web, '.next');
  const routesFile = join(dist, 'routes-manifest.json');
  const serverFile = join(dist, 'required-server-files.json');
  const routes = JSON.parse(readFileSync(routesFile, 'utf8'));
  const server = JSON.parse(readFileSync(serverFile, 'utf8'));
  if (routes.version !== 3 || server.version !== 1 || server.config?.distDir !== '.next')
    throw new Error('Unsupported Next.js build manifests. Use a compatible CloudForge build.');
  const expected = fromTemplate ? 'http://127.0.0.1:8001' : api;
  const route = validateRewrite(routes.rewrites, expected);
  const original = validateRewrite(server.config._originalRewrites, expected);
  if (fromTemplate) {
    route.destination = original.destination = api + '/v1/:path*';
    server.appDir = web;
    writeFileSync(routesFile, JSON.stringify(routes));
    writeFileSync(serverFile, JSON.stringify(server));
    writeFileSync(join(dist, 'required-server-files.js'), 'self.__SERVER_FILES_MANIFEST=' + JSON.stringify(server));
  }
}
