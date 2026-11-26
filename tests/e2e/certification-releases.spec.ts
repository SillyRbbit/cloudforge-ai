import { devices, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { delimiter, resolve } from 'node:path';
import { test, expect } from './coach-fixture';
import { setupOwner } from './learner-fixture';

const catalog = (page: Page) => page.evaluate(async () => {
  const response = await fetch('/api/v1/certifications/releases');
  return { status: response.status, cache: response.headers.get('cache-control'), body: await response.json() };
});

function publishFixture(registryPath: string) {
  // Reuse the reviewed synthetic API fixture and real publication workflow in this test's private store.
  const seed = [
    'import json, sys',
    'from pathlib import Path',
    'from test_package_store import EDITION, POLICY, PackageStore, approve, write_bundle',
    'path = Path(sys.argv[1])',
    'registry = PackageStore(path, POLICY)',
    'published = approve(registry, registry.stage(write_bundle(path.parent / "bundle")))',
    'registry.activate(*EDITION, published["package_revision"], 0)',
    'print(json.dumps(published))',
  ].join('\n');
  return JSON.parse(execFileSync(resolve('.venv/bin/python'), ['-c', seed, registryPath], {
    encoding: 'utf8', env: { ...process.env, PYTHONPATH: ['services/api', 'services/api/tests'].map(p => resolve(p)).join(delimiter) },
  }));
}

for (const viewport of ['desktop', 'emulated Pixel 7'] as const) {
  test.describe(viewport + ' release catalog', () => {
    test.use(viewport === 'desktop' ? { viewport: { width: 1440, height: 900 } }
      : { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent });

    test('owner reads exact published release metadata after restarting both services',
      { tag: '@restart-web' }, async ({ page, coachApp }) => {
        await page.goto(coachApp.url);
        expect((await catalog(page)).status).toBe(401);
        await setupOwner(page, coachApp.url);
        const builtin = await catalog(page);
        expect(builtin.status).toBe(200);
        expect(builtin.cache).toContain('no-store');
        expect(builtin.body.releases.map((r: { package_revision: number }) => r.package_revision)).toEqual([1, 2, 3, 4]);
        expect(existsSync(coachApp.packageRegistryPath)).toBe(false);

        const release = publishFixture(coachApp.packageRegistryPath);
        const saved = await catalog(page);
        expect(saved.status).toBe(200);
        expect(saved.body.releases).toEqual([...builtin.body.releases, release]);
        expect(saved.body.active).toEqual([...builtin.body.active, { ...release, generation: 1 }]);
        for (const entry of saved.body.releases) {
          expect(Object.keys(entry).sort()).toEqual([
            'certification_id', 'curriculum_revision', 'digest', 'exam_version', 'package_revision', 'title', 'vendor_id',
          ]);
        }
        await coachApp.restartApp();
        await page.reload();
        await expect(page.getByTestId('dashboard-coach')).toBeEnabled();
        expect(await catalog(page)).toEqual(saved);
        await page.getByRole('button', { name: 'Sign out' }).click();
        await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
        expect((await catalog(page)).status).toBe(401);
      });
  });
}
