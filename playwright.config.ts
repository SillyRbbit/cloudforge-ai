import { defineConfig, devices } from '@playwright/test';

const productionRun = Boolean(process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR);

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: productionRun,
  workers: productionRun ? 2 : 1,
  retries: 0,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: [['list'], ['html', { open: 'never' }]],
  outputDir: 'test-results',
  use: {
    baseURL: process.env.TEST_BASE_URL ?? 'http://127.0.0.1:3001',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    ...devices['Desktop Chrome'],
    viewport: { width: 1440, height: 1000 },
  },
});
