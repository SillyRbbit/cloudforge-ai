import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { expect, test } from './coach-fixture';

for (const example of [
  { form: 'A', first: 'Bring the mixing desk online', last: 'Recover the level meter', passed: 'Mount the take archive', missed: 'Route cue requests' },
  { form: 'B', first: 'Plan a seamless changeover', last: 'Recover the dispatch worker', passed: 'Share a scratch handoff', missed: 'Register the talkback port' },
]) {
  test(`local CKA Form ${example.form} preserves skipped tickets, the deadline and the exact saved result`, async ({ page, coachApp }, testInfo) => {
    const layout = example.form === 'B' ? 'mobile' : 'desktop';
    if (layout === 'mobile') await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(coachApp.url);
    await page.getByLabel('Display name', { exact: true }).fill('Synthetic mock learner');
    await page.getByLabel('Email', { exact: true }).fill('pilot@example.test');
    await page.getByLabel('Password', { exact: true }).fill('disposable-pilot-password');
    await page.getByRole('button', { name: 'Create account' }).click();
    await expect(page.getByTestId('dashboard-coach')).toBeVisible();
    await page.goto(coachApp.url + '/#course');
    const practical = page.getByRole('region', { name: 'Optional timed live practical' });
    await practical.getByRole('button', { name: 'Open timed live practical' }).click();
    await expect(page).toHaveURL(/#live-practical/);
    await page.goto(coachApp.url + '/#course');
    const card = page.getByRole('region', { name: '30-minute CKA mock' });
    await card.scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath(layout + '-course.png') });
    await card.getByRole('link', { name: 'Open CKA mock' }).click();
    const choices = page.getByRole('group', { name: 'Choose a mock form' });
    const formA = choices.getByRole('radio', { name: 'Form A' });
    const formB = choices.getByRole('radio', { name: 'Form B' });
    for (const radio of [formA, formB]) {
      await expect(radio).toBeVisible();
      await expect(radio).not.toBeChecked();
    }
    await expect(page.getByRole('button', { name: 'Reserve a form' })).toBeDisabled();
    await formA.focus();
    await page.keyboard.press(example.form === 'A' ? 'Space' : 'ArrowRight');
    await expect(example.form === 'A' ? formA : formB).toBeChecked();
    await page.screenshot({ path: testInfo.outputPath(layout + '-forms.png') });
    await page.getByRole('button', { name: 'Reserve Form ' + example.form }).click();
    await expect(page.getByRole('heading', { name: 'Prepare the environment' })).toBeVisible();
    const bookmark = page.url();
    const id = new URL(bookmark).hash.split('/')[1];
    await page.getByRole('link', { name: 'All mock attempts' }).click();
    await expect(page.getByRole('radio')).toHaveCount(0);
    await page.getByRole('link', { name: 'Open current attempt' }).click();
    await expect(page).toHaveURL(bookmark);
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
    const lastLink = page.getByRole('link', { name: new RegExp(example.last) });
    const firstLink = page.getByRole('link', { name: new RegExp(example.first) });
    const instructions = page.getByRole('region', { name: example.last });
    await expect(instructions).toBeInViewport({ ratio: 0.95 });
    await expect(lastLink).toHaveAttribute('aria-current', 'step');
    await expect(lastLink.getByText('Current ticket')).toBeVisible();
    const lastBookmark = page.url();
    await page.screenshot({ path: testInfo.outputPath(layout + '-ticket.png') });
    await firstLink.focus();
    await firstLink.press('Enter');
    const firstHeading = page.getByRole('heading', { name: example.first });
    await expect(firstHeading).toBeFocused();
    await expect(firstHeading).toBeInViewport();
    await expect(firstLink).toHaveAttribute('aria-current', 'step');
    await expect(page.locator('time')).toHaveAttribute('datetime', deadline!);
    const timer = page.getByRole('timer');
    await expect(timer).toContainText('Time remaining');
    const beforeTick = await timer.innerText();
    await firstLink.focus();
    const beforeScroll = await page.evaluate(() => window.scrollY);
    await expect(timer).not.toHaveText(beforeTick);
    await expect(firstLink).toBeFocused();
    expect(await page.evaluate(() => window.scrollY)).toBe(beforeScroll);
    const firstBookmark = page.url();
    expect(firstBookmark).toContain(bookmark + '/');
    await page.goBack();
    await expect(page).toHaveURL(lastBookmark);
    await expect(instructions).toBeVisible();
    await page.goForward();
    await expect(page).toHaveURL(firstBookmark);
    await expect(firstHeading).toBeInViewport();
    await page.goto(lastBookmark);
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
  await expect(page.getByRole('button', { name: /Reserve/ })).toHaveCount(0);
  expect(reservations).toBe(0);
});
