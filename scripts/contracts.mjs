import { spawnSync } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const dir = resolve(root, 'packages/contracts');
mkdirSync(dir, { recursive: true });
const result = spawnSync(resolve(root, '.venv/bin/python'), ['-c', 'import json; from cloudforge.main import app; print(json.dumps(app.openapi(), indent=2, sort_keys=True))'], {
  cwd: root,
  env: { ...process.env, PYTHONPATH: resolve(root, 'services/api'), CLOUDFORGE_DATABASE_URL: 'sqlite:///:memory:' },
  encoding: 'utf8',
});
if (result.status !== 0) { console.error(result.stderr); process.exit(1); }
JSON.parse(result.stdout);
writeFileSync(resolve(dir, 'openapi.json'), result.stdout);
const types = spawnSync(process.execPath, [resolve(root, 'node_modules/openapi-typescript/bin/cli.js'), resolve(dir, 'openapi.json'), '-o', resolve(dir, 'schema.d.ts')], { cwd: root, stdio: 'inherit' });
process.exit(types.status || 0);
