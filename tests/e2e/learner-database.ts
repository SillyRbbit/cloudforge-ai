import { execFileSync } from 'node:child_process';
import { basename, dirname, resolve } from 'node:path';
import { expect } from '@playwright/test';

// All fixture edits are limited to the private account.sqlite3 created by coach-fixture.
export function fixtureSql(database: string, script: string, ...args: string[]) {
  expect(basename(dirname(database))).toMatch(/^cloudforge-coach-e2e-/);
  expect(basename(database)).toBe('account.sqlite3');
  return execFileSync(resolve('.venv/bin/python'), ['-c', [
    'import hashlib,json,sqlite3,sys', 'db=sqlite3.connect(sys.argv[1])', script,
  ].join('\n'), database, ...args], { encoding: 'utf8' }).trim();
}

export function learnerState(database: string) {
  return fixtureSql(database, [
    'db.execute("PRAGMA query_only=ON")',
    'digest=hashlib.sha256()',
    'for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type=\'table\' ORDER BY name"):',
    '    if name in ("auth_sessions","login_limits"): continue',
    '    rows=db.execute(\'SELECT * FROM "\'+name+\'" ORDER BY rowid\').fetchall()',
    '    digest.update(json.dumps([name,rows],default=str).encode())',
    'print(digest.hexdigest())',
  ].join('\n'));
}
