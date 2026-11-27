import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';

const title = 'Trace a Terraform module';

export async function openFreshTrace(guide: Locator) {
  const toggle = guide.getByRole('button', { name: title, exact: true });
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await toggle.click();
  const exercise = guide.getByRole('region', { name: title, exact: true });
  await expect(exercise.getByRole('textbox')).toHaveCount(4);
  for (const field of await exercise.getByRole('textbox').all()) await expect(field).toHaveValue('');
  await expect(exercise.getByRole('button', { name: 'Show module trace' })).toHaveAttribute('aria-expanded', 'false');
  await expect(exercise.getByRole('region', { name: 'Module trace', exact: true })).toBeHidden();
  return exercise;
}

export async function exerciseModuleTrace(page: Page, guide: Locator, mobile: boolean, testInfo: TestInfo, phase: string) {
  const exercise = await openFreshTrace(guide);
  const sources = exercise.getByRole('figure');
  await expect(sources.nth(0)).toContainText(/name\s*=\s*var\.release\.name/);
  await expect(sources.nth(1)).toContainText('upper(var.name)');
  const predictions = exercise.getByRole('group');
  await expect(predictions.nth(0)).toHaveAccessibleName('Predict with two replicas');
  await expect(predictions.nth(1)).toHaveAccessibleName('Predict with zero replicas');
  if (mobile) {
    const blocks = [sources.nth(0), sources.nth(1), predictions.nth(0), predictions.nth(1)];
    let bottom = 0;
    for (const block of blocks) {
      const bounds = await block.boundingBox();
      expect(bounds!.y).toBeGreaterThanOrEqual(bottom - 1);
      bottom = bounds!.y + bounds!.height;
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }

  const fields = exercise.getByRole('textbox');
  const trial = ['terraform_data.label', 'cedar', '2', 'during apply'];
  for (const [index, value] of trial.entries()) {
    await page.keyboard.press('Tab');
    await expect(fields.nth(index)).toBeFocused();
    await fields.nth(index).fill(value);
  }
  await page.keyboard.press('Tab');
  const reveal = exercise.getByRole('button', { name: 'Show module trace' });
  await expect(reveal).toBeFocused();
  await page.keyboard.press('Enter');
  const trace = exercise.getByRole('region', { name: 'Module trace', exact: true });
  await expect(trace).toContainText('module.label.terraform_data.label');
  await expect(trace).toContainText('one create');
  await expect(trace).toContainText('resource attributes id, output as unknown');
  await expect(trace).toContainText('root outputs display_name, replicas are also unknown');
  await expect(trace).toContainText('display_name = "CEDAR" and replicas = 2');
  await expect(trace).toContainText('floor(var.release.replicas) == var.release.replicas');
  await expect(trace).toContainText('Error: Invalid value for variable');
  await expect(trace).toContainText('Choose an integer replica count from one through three for this local exercise.');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const screenshot = testInfo.outputPath(phase + '-module-trace.png');
  await exercise.screenshot({ path: screenshot });
  await testInfo.attach(phase + '-module-trace', { path: screenshot, contentType: 'image/png' });
  for (const [index, value] of trial.entries()) await expect(fields.nth(index)).toHaveValue(value);
  await page.keyboard.press('Tab');
  await expect(exercise.getByRole('button', { name: 'Reset predictions' })).toBeFocused();
  await page.keyboard.press('Space');
  await expect(fields.first()).toBeFocused();
  await expect(trace).toBeHidden();
  for (const field of await fields.all()) await expect(field).toHaveValue('');

  await fields.first().fill('temporary prediction');
  await reveal.click();
  await guide.getByRole('button', { name: title, exact: true }).click();
  await expect(exercise).toBeHidden();
  await openFreshTrace(guide);
  await fields.first().fill('clear when leaving setup');
}
