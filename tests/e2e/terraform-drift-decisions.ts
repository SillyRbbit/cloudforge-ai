import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';

const title = 'What will the next plan propose?';
const opener = (reader: Locator) => reader.getByRole('button', { name: title, exact: true });
const outcomes = [
  { path: 'Review a normal plan immediately', colors: ['blue', 'blue', 'green'], proposal: 'Restore blue', reason: 'leaves the service green' },
  { path: 'Apply a refresh-only plan first', colors: ['blue', 'green', 'green'], proposal: 'Restore blue', reason: 'apply records green in state' },
  { path: 'Edit the configuration to green first', colors: ['green', 'blue', 'green'], proposal: 'Leave the label unchanged', reason: 'preserves the owner’s decision in configuration' },
];

export async function openFreshDrift(reader: Locator) {
  const toggle = opener(reader);
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await toggle.press('Enter');
  const panel = reader.getByRole('region', { name: title });
  await expect(panel.getByRole('radio')).toHaveCount(6);
  await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
  await expect(panel.locator('details[open]')).toHaveCount(0);
  return panel;
}

export async function exerciseDrift(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshDrift(reader);
  await expect(panel.getByRole('heading', { name: 'Fictional drift packet D1' })).toBeVisible();
  const packet = panel.locator('dl').first();
  await expect(packet.locator('dt')).toHaveText(['Configuration', 'Last saved state', 'Fresh service observation']);
  await expect(packet.locator('dd')).toHaveText(['blue', 'blue', 'green']);
  await expect(panel).toContainText('The incident owner authorized green and wants to keep it.');
  await expect(panel).toContainText('Each path starts from D1.');
  for (const [index, expected] of outcomes.entries()) {
    const path = panel.getByRole('article', { name: expected.path });
    const radios = path.getByRole('radio');
    await page.keyboard.press('Tab');
    await expect(radios.first()).toBeFocused();
    await page.keyboard.press('ArrowDown');
    await expect(radios.last()).toBeChecked();
    await page.keyboard.press('Tab');
    const summary = path.getByText('Show reasoning', { exact: true });
    await expect(summary).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(panel.locator('details[open]')).toHaveCount(index + 1);
    await expect(path.getByText('Fictional outcome · ' + expected.proposal, { exact: true })).toBeVisible();
    await expect(path.locator('dd')).toHaveText(expected.colors);
    await expect(path.locator('details')).toContainText(expected.reason);
  }
  if (mobile) {
    const order = [packet, ...await panel.locator('article fieldset, article details').all()];
    let bottom = -Infinity;
    for (const block of order) {
      const box = await block.boundingBox();
      expect(box!.y).toBeGreaterThanOrEqual(bottom - 1);
      bottom = box!.y + box!.height;
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  await info.attach(phase + '-comparison', { body: await panel.screenshot(), contentType: 'image/png' });
  await page.keyboard.press('Tab');
  await expect(panel.getByRole('button', { name: 'Reset predictions' })).toBeFocused();
  await page.keyboard.press('Space');
  await expect(panel.getByRole('radio').first()).toBeFocused();
  await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
  await expect(panel.locator('details[open]')).toHaveCount(0);

  await panel.getByRole('radio').first().check();
  await panel.locator('summary').first().click();
  await opener(reader).press('Enter');
  await expect(opener(reader)).toBeFocused();
  await expect(panel).toBeHidden();
  await openFreshDrift(reader);
  // Leave all three predictions and explanations visible for the history round trip.
  for (const path of await panel.getByRole('article').all()) {
    await path.getByRole('radio').first().check();
    await path.locator('summary').click();
  }
}
