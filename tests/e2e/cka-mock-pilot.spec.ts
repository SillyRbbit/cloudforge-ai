import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { expect, test } from './coach-fixture';

for (const example of [
  { form: 'A', first: 'Bring the mixing desk online', last: 'Recover the level meter', passed: 'Mount the take archive', missed: 'Route cue requests' },
  { form: 'B', first: 'Plan a seamless changeover', last: 'Recover the dispatch worker', passed: 'Share a scratch handoff', missed: 'Register the talkback port' },
]) {
  test(`local CKA Form ${example.form} preserves skipped tickets, the deadline and the exact saved result`, async ({ page, coachApp }) => {
    await page.goto(coachApp.url);
    await page.getByLabel('Display name', { exact: true }).fill('Synthetic mock learner');
    await page.getByLabel('Email', { exact: true }).fill('pilot@example.test');
    await page.getByLabel('Password', { exact: true }).fill('disposable-pilot-password');
    await page.getByRole('button', { name: 'Create account' }).click();
    await expect(page.getByTestId('dashboard-coach')).toBeVisible();
    await page.goto(coachApp.url + '/#course');
    await page.getByRole('link', { name: 'CloudForge CKA mock pilot' }).click();
    await page.getByLabel('Mock form').selectOption(example.form);
    await page.getByRole('button', { name: 'Prepare a mock attempt' }).click();
    await expect(page.getByRole('heading', { name: 'Prepare the environment' })).toBeVisible();
    const bookmark = page.url();
    const id = new URL(bookmark).hash.split('/')[1];
    function synthetic(stage: string) {
      execFileSync(resolve('.venv/bin/python'), ['-c', [
        'import sys, time',
        'from cloudforge.database import make_engine, write_session',
        'from cloudforge.models import MockExam',
        'from cloudforge.mock_exam import finish, RUBRICS',
        'with write_session(make_engine("sqlite:///" + sys.argv[1])) as db:',
        '    row = db.get(MockExam, sys.argv[2])',
        '    if sys.argv[3] == "prepare": row.prepared_at = time.time()',
        '    else: finish(row, {t.id: (i % 2 == 0, "Synthetic terminal receipt.") for i,t in enumerate(RUBRICS[row.fixture_revision][0])}, time.time())',
      ].join('\n'), coachApp.databasePath, id, stage], { env: { ...process.env, PYTHONPATH: resolve('services/api') } });
    }
    synthetic('prepare');
    await page.getByRole('button', { name: 'Refresh attempt' }).click();
    await page.getByRole('button', { name: 'Start 30-minute mock' }).click();
    await expect(page.getByRole('timer')).toBeVisible();
    const deadline = await page.locator('time').getAttribute('datetime');
    await page.getByRole('link', { name: new RegExp(example.last) }).click();
    await expect(page.getByRole('heading', { name: example.last })).toBeVisible();
    await coachApp.restart();
    await page.reload();
    await expect(page.getByRole('heading', { name: example.last })).toBeVisible();
    await expect(page.locator('time')).toHaveAttribute('datetime', deadline!);
    await page.getByRole('link', { name: new RegExp(example.first) }).click();
    await expect(page.getByRole('heading', { name: example.first })).toBeVisible();
    await page.getByText('Submit for grading', { exact: true }).click();
    await expect(page.getByText('scripts/cka_mock_terminal.py submit', { exact: false })).toBeVisible();
    synthetic('submit');
    await page.getByRole('button', { name: 'Refresh attempt' }).click();
    await expect(page.getByRole('heading', { name: 'Saved result · 50/100' })).toBeVisible();
    await page.getByRole('button', { name: 'Sign out' }).click();
    await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
    await page.goto(bookmark);
    await page.getByLabel('Email', { exact: true }).fill('pilot@example.test');
    await page.getByLabel('Password', { exact: true }).fill('disposable-pilot-password');
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page.getByRole('heading', { name: example.passed + ' · 25 points' })).toBeVisible();
    await expect(page.getByRole('heading', { name: example.missed + ' · 0 points' })).toBeVisible();
  });
}

test('the CKA pilot shows the SQLite requirement before reservation', async ({ page, coachApp }) => {
  let reservations = 0;
  page.on('request', request => {
    if (new URL(request.url()).pathname === '/api/v1/cka/mock-exams' && request.method() === 'POST') reservations++;
  });
  await page.route('**/api/v1/cka/mock-exams/availability', route =>
    route.fulfill({ json: { terminal_available: false, fixture_revision: 2, forms: [] } }));
  await page.goto(coachApp.url);
  await page.getByLabel('Display name', { exact: true }).fill('Synthetic mock learner');
  await page.getByLabel('Email', { exact: true }).fill('pilot-unavailable@example.test');
  await page.getByLabel('Password', { exact: true }).fill('disposable-pilot-password');
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByTestId('dashboard-coach')).toBeVisible();
  await page.goto(coachApp.url + '/#cka-mock');
  await expect(page.getByText('The local mock requires a file-backed SQLite learner database.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Prepare a mock attempt' })).toHaveCount(0);
  expect(reservations).toBe(0);
});
