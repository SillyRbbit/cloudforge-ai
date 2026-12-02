import { type ChildProcess, spawn, execFileSync } from 'node:child_process';
import { once } from 'node:events';
import { randomUUID } from 'node:crypto';
import { mkdtemp, rm } from 'node:fs/promises';
import { createServer, request } from 'node:http';
import type { AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { expect, test as base } from '@playwright/test';

type LocalCoachApp = {
  url: string;
  databasePath: string;
  packageRegistryPath: string;
  issueBetaInvite: (email: string) => string;
  restart: (daysLater?: number) => Promise<void>;
  restartApp: (whileStopped?: () => void) => Promise<void>;
  seedSecondOwner: () => { email: string; password: string };
};

// Each device needs its own first-ever transfer result and a real process restart.
// Forward the normal Next.js pages and the temporary owner’s API on one loopback origin.
export const test = base.extend<{ coachApp: LocalCoachApp }>({
  coachApp: async ({ baseURL }, use, testInfo) => {
    let frontend = new URL(baseURL!);
    const build = process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR;
    let web: ChildProcess | undefined;
    if (frontend.protocol !== 'http:' || !['127.0.0.1', 'localhost', '[::1]'].includes(frontend.hostname)) {
      throw new Error('The coach fixture requires a loopback HTTP frontend.');
    }
    const postgres = testInfo.tags.includes('@beta-bookmarks') ? process.env.CLOUDFORGE_E2E_BOOKMARK_POSTGRES : undefined;
    if (postgres && (!build || !/^postgresql\+psycopg:\/\/postgres@127\.0\.0\.1:\d+\/cloudforge_test_backup_[0-9a-f]{32}$/.test(postgres))) {
      throw new Error('Bookmark PostgreSQL tests require a production build and a disposable loopback database.');
    }
    const directory = await mkdtemp(join(tmpdir(), 'cloudforge-coach-e2e-'));
    const python = resolve('.venv/bin/python');
    let apiURL = '';
    let child: ChildProcess | undefined;
    const proxy = createServer((incoming, outgoing) => {
      const path = incoming.url ?? '/';
      if (!path.startsWith('/') || path.startsWith('//') || path.includes('\\')) {
        outgoing.writeHead(400); outgoing.end(); return;
      }
      const isAPI = path.startsWith('/api/v1/');
      const upstreamOrigin = isAPI ? new URL(apiURL) : frontend;
      const upstream = request(upstreamOrigin, {
        method: incoming.method, path: isAPI ? path.slice(4) : path,
        headers: { ...incoming.headers, host: upstreamOrigin.host },
      }, reply => {
        outgoing.writeHead(reply.statusCode!, reply.headers);
        reply.pipe(outgoing);
      });
      upstream.on('error', () => { outgoing.writeHead(502); outgoing.end(); });
      incoming.pipe(upstream);
    });
    // The Next development runtime waits for its HMR handshake before hydration.
    const webSockets = new Set<import('node:net').Socket>();
    proxy.on('upgrade', (incoming, browserSocket, head) => {
      const path = incoming.url ?? '';
      if (path.split('?')[0] !== '/_next/hmr') { browserSocket.destroy(); return; }
      const upgrade = request(frontend, {
        path, headers: { ...incoming.headers, host: frontend.host, origin: frontend.origin },
      });
      upgrade.on('upgrade', (reply, devSocket, initial) => {
        webSockets.add(devSocket);
        devSocket.on('close', () => { webSockets.delete(devSocket); browserSocket.destroy(); });
        browserSocket.on('close', () => devSocket.destroy());
        browserSocket.on('error', () => devSocket.destroy());
        devSocket.on('error', () => browserSocket.destroy());
        const headers = reply.rawHeaders.reduce<string[]>((lines, value, i, raw) => {
          if (i % 2 === 0) lines.push(value + ': ' + raw[i + 1]);
          return lines;
        }, []);
        browserSocket.write(['HTTP/1.1 101 Switching Protocols', ...headers, '', ''].join('\r\n'));
        if (head.length) devSocket.write(head);
        if (initial.length) browserSocket.write(initial);
        browserSocket.pipe(devSocket).pipe(browserSocket);
      });
      upgrade.on('error', () => browserSocket.destroy());
      upgrade.on('response', response => { response.resume(); browserSocket.destroy(); });
      upgrade.end();
    });
    proxy.listen(0, '127.0.0.1');
    await once(proxy, 'listening');
    const url = `http://127.0.0.1:${(proxy.address() as AddressInfo).port}`;
    const env = {
      ...process.env,
      ...(testInfo.tags.includes('@missing-kubectl')
        ? { CLOUDFORGE_KUBECTL: join(directory, 'kubectl-unavailable') } : {}),
      PYTHONPATH: resolve('services/api'),
      CLOUDFORGE_DATABASE_URL: postgres ?? 'sqlite:///' + join(directory, 'account.sqlite3'),
      CLOUDFORGE_ALLOWED_ORIGINS: url,
      CLOUDFORGE_PACKAGE_REGISTRY: join(directory, 'certifications.sqlite3'),
      ...(testInfo.tags.includes('@beta-invites') ? { CLOUDFORGE_BETA_INVITES: 'true' } : {}),
    };
    async function stop(process: ChildProcess | undefined) {
      if (process && process.exitCode === null && process.signalCode === null) {
        const stopped = once(process, 'exit');
        process.kill('SIGTERM');
        await stopped;
      }
    }
    // Full-restart QA uses its own optimized web process. The proxy URL stays
    // stable so bookmarked routes and account cookies survive both restarts.
    async function startWeb() {
      if (!build) return;
      web = spawn(process.execPath, [resolve('node_modules/next/dist/bin/next'), 'start', '--hostname', '127.0.0.1', '--port', '0'], {
        cwd: build, env: { ...process.env, CLOUDFORGE_API_URL: url + '/api', NEXT_TELEMETRY_DISABLED: '1' }, stdio: ['ignore', 'pipe', 'inherit'],
      });
      for await (const line of createInterface({ input: web.stdout! })) {
        const local = line.match(/http:\/\/127\.0\.0\.1:\d+/);
        if (local) { frontend = new URL(local[0]); return; }
      }
      throw new Error('The isolated production frontend did not start.');
    }
    let offsetDays = 0;
    async function start() {
      // Use the real application clock entry point. Only this disposable process
      // moves forward, so the scheduled return also exercises session expiry.
      const launch = [
        'import sys, time, uvicorn',
        'from sqlalchemy import inspect',
        'from cloudforge import live_practical, main',
        'seconds = int(sys.argv[1]) * 86400',
        'main.now = lambda: time.time() + seconds',
        'live_practical.now = main.now',
        'if sys.argv[2] == "postgres":',
        '    from cloudforge.database import initialize',
        '    engine = main.app.state.engine',
        '    with engine.connect() as db:',
        '        if db.exec_driver_sql("SELECT current_database()").scalar_one() != engine.url.database or inspect(db).get_table_names():',
        '            raise RuntimeError("Expected an empty disposable PostgreSQL database")',
        '        print("Bookmark API verified PostgreSQL " + db.exec_driver_sql("SHOW server_version").scalar_one(), file=sys.stderr, flush=True)',
        '    initialize(engine)',
        'uvicorn.run(main.app, host="127.0.0.1", port=0)',
      ].join('\n');
      child = spawn(python, ['-c', launch, String(offsetDays), postgres ? 'postgres' : 'sqlite'], { env, stdio: ['ignore', 'ignore', 'pipe'] });
      const lines = createInterface({ input: child.stderr! });
      const messages: string[] = [];
      for await (const line of lines) {
        messages.push(line);
        if (line.startsWith('Bookmark API verified PostgreSQL ')) console.log(line);
        const ready = line.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/);
        if (ready) { apiURL = ready[1]; return; }
      }
      throw new Error('Temporary API did not start. ' + messages.join('\n'));
    }
    try {
      if (!postgres) execFileSync(python, ['-m', 'cloudforge', 'init-db'], { env, stdio: 'pipe' });
      await start();
      if (testInfo.tags.includes('@restart-web')) await startWeb();
      await use({
        url,
        databasePath: join(directory, 'account.sqlite3'),
        packageRegistryPath: env.CLOUDFORGE_PACKAGE_REGISTRY,
        issueBetaInvite: email => {
          const output = execFileSync(python, ['-m', 'cloudforge', 'issue-beta-invite'], {
            env, input: email + '\n', encoding: 'utf8',
          });
          const code = output.match(/Invitation code \(expires in 24 hours\): ([A-Za-z0-9_-]{43})/)?.[1];
          if (!code) throw new Error('The terminal did not issue a disposable invitation.');
          return code;
        },
        // Setup intentionally permits a single owner. Seed a second identity only
        // inside this test's temporary database to exercise signed-in isolation.
        seedSecondOwner: () => {
          const email = 'second-owner@cloudforge.test';
          const password = randomUUID();
          const setup = [
            'import os, sys, uuid',
            'from cloudforge.database import make_engine, write_session',
            'from cloudforge.main import HASHER',
            'from cloudforge.models import User',
            'with write_session(make_engine(os.environ["CLOUDFORGE_DATABASE_URL"])) as db:',
            '    db.add(User(id=str(uuid.uuid4()), owner_slot=2, email=sys.argv[1], display_name="Second owner", password_hash=HASHER.hash(sys.stdin.read())))',
          ].join('\n');
          execFileSync(python, ['-c', setup, email], { env, input: password });
          return { email, password };
        },
        restart: async (daysLater = offsetDays) => {
          offsetDays = daysLater;
          await stop(child);
          await start();
        },
        restartApp: async whileStopped => {
          if (build && !web) throw new Error('Mark full web restart tests with @restart-web.');
          await Promise.all([stop(child), stop(web)]);
          whileStopped?.();
          await Promise.all([start(), startWeb()]);
        },
      });
    } finally {
      await Promise.all([stop(child), stop(web)]);
      const closed = once(proxy, 'close');
      proxy.close();
      for (const socket of webSockets) socket.destroy();
      proxy.closeAllConnections();
      await closed;
      await rm(directory, { recursive: true, force: true });
    }
  },
});

export { expect };
