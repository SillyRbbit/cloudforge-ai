import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';

// A genuine CLI invocation against copied declarations, read-only installed
// package metadata, disposable ports and absent disposable databases. No mocks.
export function genuineDoctorReport(): string {
  return execFileSync(resolve('.venv/bin/python'), ['-B', '-c', `
import json, os, pathlib, shutil, socket, subprocess, sys, tempfile
root = pathlib.Path.cwd()
with tempfile.TemporaryDirectory(prefix='cloudforge-doctor-viewer-') as directory:
    project = pathlib.Path(directory)
    for name in ('package.json', 'apps/web/package.json', 'services/api/pyproject.toml', 'scripts/dev.mjs'):
        destination = project / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, destination)
    (project / 'node_modules').symlink_to(root / 'node_modules', target_is_directory=True)
    sockets = [socket.socket(), socket.socket()]
    for probe in sockets:
        probe.bind(('127.0.0.1', 0))
    ports = [str(probe.getsockname()[1]) for probe in sockets]
    for probe in sockets:
        probe.close()
    environment = {'PATH': os.environ.get('PATH', ''), 'PYTHONDONTWRITEBYTECODE': '1',
        'CLOUDFORGE_API_PORT': ports[0], 'CLOUDFORGE_WEB_PORT': ports[1],
        'CLOUDFORGE_DATABASE_URL': 'sqlite:///' + str(project / 'absent.sqlite3'),
        'CLOUDFORGE_PACKAGE_REGISTRY': str(project / 'absent-registry.sqlite3')}
    before = sorted(str(p.relative_to(project)) for p in project.rglob('*'))
    result = subprocess.run([sys.executable, '-B', str(root / 'scripts/local_doctor.py'),
        '--project', str(project), '--python', sys.executable, '--json'],
        env=environment, capture_output=True, text=True, timeout=15)
    report = json.loads(result.stdout)
    assert result.returncode == report['exit_code']
    assert sorted(str(p.relative_to(project)) for p in project.rglob('*')) == before
    print(result.stdout, end='')
`], { encoding: 'utf8', timeout: 20_000, env: { PATH: process.env.PATH, PYTHONDONTWRITEBYTECODE: '1' } });
}

// Deliberately synthetic examples for parser and browser refusal cases.
export function syntheticDoctorReport() {
  return {
    format_version: 1, checked_at: '2026-01-15T12:30:45.123456+00:00', scope: 'local_observations_only', exit_code: 0,
    counts: { passed: 1, failed: 0, advisory: 0, not_checked: 1 },
    checks: [
      { id: 'runtime.python', category: 'local', required: true, status: 'passed', summary: 'Synthetic Python observation',
        guidance: 'Synthetic guidance only.', details: { installed_version: '3.12.4' }, documentation: ['docs/LOCAL_DOCTOR.md'] },
      { id: 'lab.environment', category: 'optional_lab', required: false, status: 'not_checked', summary: 'Synthetic lab observation remains unchecked',
        guidance: 'Use separately authorized preflight.', details: {}, documentation: ['docs/LAB_SETUP.md'] },
    ],
  };
}

export function learnerDigest(database: string) {
  return JSON.parse(execFileSync(resolve('.venv/bin/python'), ['-B', '-c', `
import hashlib, json, pathlib, sqlite3, sys
db = sqlite3.connect(pathlib.Path(sys.argv[1]).as_uri() + '?mode=ro', uri=True)
result = {}
for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
    if name in ('users', 'auth_sessions', 'login_limits'):
        continue
    rows = db.execute('SELECT * FROM "' + name.replace('"', '""') + '"').fetchall()
    result[name] = hashlib.sha256(repr(sorted(rows, key=repr)).encode()).hexdigest()
db.close()
print(json.dumps(result, sort_keys=True))
`, database], { encoding: 'utf8' }));
}
