import { execFileSync, spawnSync } from 'node:child_process';
import { dirname, resolve } from 'node:path';
import { expect } from '@playwright/test';

const python = resolve('.venv/bin/python');

function isolatedEnvironment(databasePath: string) {
  // The child gets neither the host's approval variables nor the owner's Kubernetes config.
  return {
    HOME: dirname(databasePath), PATH: '/usr/bin:/bin', KUBECONFIG: '/dev/null',
    PYTHONPATH: resolve('services/api'), CLOUDFORGE_DATABASE_URL: 'sqlite:///' + databasePath,
  };
}

export function preflightWithoutCluster(databasePath: string, runId: string) {
  const launch = spawnSync(python, ['scripts/cka-live-lab.py', runId, 'preflight'], {
    env: isolatedEnvironment(databasePath), encoding: 'utf8', timeout: 15_000,
  });
  expect(launch.error).toBeUndefined();
  expect(launch.signal).toBeNull();
  expect(launch.status, launch.stderr + launch.stdout).toBe(1);
}

// This test-only DB writer exercises historical presentation and diagnosis. It never invokes kubectl.
export function seedSyntheticObservations(databasePath: string, runId: string, stages: string[]) {
  const script = [
    'import os,sys',
    'from cloudforge.database import make_engine',
    'from test_live_lab import operator_success',
    'engine = make_engine(os.environ["CLOUDFORGE_DATABASE_URL"])',
    'for stage in sys.argv[2:]: operator_success(engine, sys.argv[1], stage)',
    'engine.dispose()',
  ].join('\n');
  const env = isolatedEnvironment(databasePath);
  execFileSync(python, ['-c', script, runId, ...stages], {
    env: { ...env, PYTHONPATH: env.PYTHONPATH + ':' + resolve('services/api/tests') },
    timeout: 15_000, stdio: 'pipe',
  });
}

// Test-only observations in the browser fixture’s temporary owner database.
export function seedStorageObservations(databasePath: string, runId: string, stages: string[]) {
  const script = [
    'import os,sys',
    'from cloudforge.database import make_engine',
    'from cloudforge.live_lab import operator_stage',
    'from test_live_storage import storage_success',
    'engine = make_engine(os.environ["CLOUDFORGE_DATABASE_URL"])',
    'for stage in sys.argv[2:]:',
    '    if stage == "missing_backing":',
    '        with operator_stage(engine,sys.argv[1],"replace") as op:',
    '            op.fail("observation", {"backing_present": False})',
    '    else: storage_success(engine,sys.argv[1],stage)',
    'engine.dispose()',
  ].join('\n');
  const env = isolatedEnvironment(databasePath);
  execFileSync(python, ['-c', script, runId, ...stages], {
    env: { ...env, PYTHONPATH: env.PYTHONPATH + ':' + resolve('services/api/tests') },
    timeout: 15_000, stdio: 'pipe',
  });
}

export type PracticalRequirement = 'service' | 'policy' | 'volume';

// Generate terminal records only inside the temporary account database.
export function seedPracticalObservations(databasePath: string, runId: string, stages: string[],
  miss?: PracticalRequirement | PracticalRequirement[]) {
  const env = isolatedEnvironment(databasePath);
  const script = [
    'import json,os,sys',
    'from cloudforge.database import make_engine',
    'from test_live_practical import practical_success',
    'engine = make_engine(os.environ["CLOUDFORGE_DATABASE_URL"])',
    'miss = json.loads(sys.argv[2])',
    'for stage in sys.argv[3:]:',
    '    practical_success(engine, sys.argv[1], stage, miss=miss if stage == "submit" else None)',
    'engine.dispose()',
  ].join('\n');
  execFileSync(python, ['-c', script, runId, JSON.stringify(miss ?? null), ...stages], {
    env: { ...env, PYTHONPATH: env.PYTHONPATH + ':' + resolve('services/api/tests') }, timeout: 15_000, stdio: 'pipe',
  });
}

// Simulate opening a future adapter revision on an older installation. This
// touches only the practical pin in coachApp's disposable browser database.
export function seedUnavailablePracticalAdapter(databasePath: string, runId: string) {
  const script = [
    'import sqlite3,sys',
    'with sqlite3.connect(sys.argv[1]) as db:',
    '    updated = db.execute("UPDATE live_practicals SET adapter_revision=999 WHERE run_id=? AND adapter_revision=1", (sys.argv[2],))',
    '    assert updated.rowcount == 1',
  ].join('\n');
  execFileSync(python, ['-c', script, databasePath, runId], { env: isolatedEnvironment(databasePath) });
}

// Rehearsal observations are generated inside the temporary browser database only.
export function rehearseRollout(databasePath: string, runId: string, stages: string[]) {
  const env = isolatedEnvironment(databasePath);
  const script = [
    'import os,sys',
    'from cloudforge.database import make_engine',
    'from cloudforge.live_lab import operator_stage',
    'from test_live_rollout import rollout_success',
    'engine=make_engine(os.environ["CLOUDFORGE_DATABASE_URL"])',
    'for stage in sys.argv[2:]:',
    '    if stage == "failed_recovery":',
    '        with operator_stage(engine,sys.argv[1],"recovery") as op:',
    '            op.fail("observation", {"ready_replicas":1,"client_response":"unreachable"})',
    '    else: rollout_success(engine,sys.argv[1],stage)',
    'engine.dispose()',
  ].join('\n');
  execFileSync(python, ['-c', script, runId, ...stages], {
    env: {...env, PYTHONPATH: env.PYTHONPATH + ':' + resolve('services/api/tests')}, timeout: 15000,
  });
}

// Exercise the terminal-side ledger in the browser fixture's disposable database.
export function rehearsePodIncidents(databasePath: string, runId: string, stages: string[]) {
  const env = isolatedEnvironment(databasePath);
  const script = [
    'import os,sys',
    'from cloudforge.database import make_engine',
    'from cloudforge.live_lab import operator_stage',
    'from test_live_pod_incidents import incident_success',
    'engine = make_engine(os.environ["CLOUDFORGE_DATABASE_URL"])',
    'for stage in sys.argv[2:]:',
    '    if stage == "blocked_restart":',
    '        with operator_stage(engine,sys.argv[1],"restart") as op:',
    '            op.fail("observation", {"client_response":"unreachable"})',
    '    else: incident_success(engine,sys.argv[1],stage)',
    'engine.dispose()',
  ].join('\n');
  execFileSync(python, ['-c', script, runId, ...stages], {
    env: {...env, PYTHONPATH: env.PYTHONPATH + ':' + resolve('services/api/tests')}, timeout: 15000,
  });
}
