import { defineConfig, devices } from '@playwright/test';

const diagnostics = process.env.CLOUDFORGE_E2E_RUN_DIR && process.env.CLOUDFORGE_E2E_RUN_DIR + '/diagnostics';
// Listing selectors needs no services. Executing tests requires the workspace
// and loopback URL established by the launcher.
if ((!diagnostics || !process.env.TEST_BASE_URL) && !process.argv.includes('--list')) {
  throw new Error('Start browser tests with npm run test:e2e so they use disposable services and output.');
}
const productionRun = Boolean(process.env.CLOUDFORGE_TEST_BUILT_WEB_DIR);

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: productionRun,
  workers: productionRun ? 2 : 1,
  retries: 0,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: diagnostics ? [['list'], ['html', { open: 'never', outputFolder: diagnostics + '/playwright-report' }]] : 'list',
  outputDir: diagnostics ? diagnostics + '/test-results' : 'test-results',
  use: {
    baseURL: process.env.TEST_BASE_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    ...devices['Desktop Chrome'],
    viewport: { width: 1440, height: 1000 },
  },
});
