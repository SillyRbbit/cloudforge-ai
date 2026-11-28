import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';
import { readFileSync } from 'node:fs';

const title = 'Where does the sensitive value go?';
const source = readFileSync('labs/terraform-local/sensitive-display/main.tf', 'utf8');
const groups = [
  'What will terraform output -no-color print for demo_token?',
  'What will terraform output -json include for demo_token?',
  'Will local state contain the fictional value after apply?',
];

export async function openFreshDisplay(guide: Locator) {
  const toggle = guide.getByRole('button', { name: title, exact: true });
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await toggle.click();
  const panel = guide.getByRole('region', { name: title, exact: true });
  await expect(panel.getByRole('group')).toHaveCount(3);
  await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
  await expect(panel.getByRole('button', { name: 'Show observations' })).toHaveAttribute('aria-expanded', 'false');
  await expect(panel.getByRole('region', { name: 'Supplied CLI observations' })).toBeHidden();
  return panel;
}

export async function exerciseSensitiveDisplay(page: Page, guide: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshDisplay(guide);
  const hcl = panel.getByRole('figure');
  expect(await hcl.locator('code').innerText()).toBe(source.slice(source.indexOf('variable "demo_token"')).trim());
  const questions = panel.getByRole('group');
  for (const [i, name] of groups.entries()) await expect(questions.nth(i)).toHaveAccessibleName(name);
  if (mobile) {
    let bottom = 0;
    for (const block of [hcl, ...await questions.all()]) {
      const box = await block.boundingBox();
      expect(box!.y).toBeGreaterThanOrEqual(bottom - 1);
      bottom = box!.y + box!.height;
    }
  }

  const observations = panel.getByRole('region', { name: 'Supplied CLI observations' });
  for (const group of await questions.all()) {
    await page.keyboard.press('Tab');
    await expect(group.getByRole('radio').first()).toBeFocused();
    await page.keyboard.press('ArrowDown');
    await expect(group.getByRole('radio').nth(1)).toBeChecked();
  }
  await expect(observations).toBeHidden();
  await page.keyboard.press('Tab');
  await expect(panel.getByRole('button', { name: 'Show observations' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(observations).toBeVisible();
  await expect(observations.locator('pre').first()).toHaveText('demo_token = <sensitive>');
  expect(JSON.parse(await observations.locator('pre').nth(1).innerText()))
    .toEqual({ demo_token: { sensitive: true, value: 'demo-only-cedar' } });
  await expect(observations).toContainText('found demo-only-cedar in terraform.tfstate before destroy');
  await expect(observations).toContainText('terraform state list returned no resource addresses');
  await expect(observations).toContainText('Saved plans, backups and command logs can still retain the value.');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const path = info.outputPath(phase + '-sensitive-display.png');
  await observations.scrollIntoViewIfNeeded();
  await page.screenshot({ path });
  await info.attach(phase + '-sensitive-display', { path, contentType: 'image/png' });

  await page.keyboard.press('Tab');
  await expect(panel.getByRole('button', { name: 'Reset predictions' })).toBeFocused();
  await page.keyboard.press('Space');
  await expect(panel.getByRole('radio').first()).toBeFocused();
  await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
  await expect(observations).toBeHidden();

  for (const group of await questions.all()) await group.getByRole('radio').last().check();
  await panel.getByRole('button', { name: 'Show observations' }).click();
  await guide.getByRole('button', { name: title, exact: true }).click();
  await expect(panel).toBeHidden();
  await openFreshDisplay(guide);
  await panel.getByRole('radio').first().check();
  await panel.getByRole('button', { name: 'Show observations' }).click();
}
