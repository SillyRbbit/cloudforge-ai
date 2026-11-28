import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';

const toggle = (reader: Locator, title: string) => reader.getByRole('button', { name: title, exact: true });

export async function openFreshDecision(reader: Locator, title: string, sequential = false) {
  await expect(toggle(reader, title)).toHaveAttribute('aria-expanded', 'false');
  await toggle(reader, title).press('Enter');
  const panel = reader.getByRole('region', { name: title, exact: true });
  await expect(panel.getByRole('radio')).toHaveCount(sequential ? 3 : 9);
  await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
  await expect(panel.locator('details[open]')).toHaveCount(0);
  return panel;
}

export async function checkDecisionControls(page: Page, reader: Locator, title: string, panel: Locator,
  decisions: { choice: string; reason: RegExp }[], mobile: boolean, info: TestInfo, phase: string, sequential = false) {
  for (const [index, decision] of decisions.entries()) {
    if (sequential) await expect(panel.getByRole('article')).toHaveCount(index + 1);
    const card = panel.getByRole('article').nth(index);
    const choice = card.getByRole('radio', { name: decision.choice });
    await page.keyboard.press('Tab');
    await expect(card.getByRole('radio').first()).toBeFocused();
    await page.keyboard.press('Space');
    for (let step = 0; step < index; step++) await page.keyboard.press('ArrowDown');
    await expect(choice).toBeChecked();
    await page.keyboard.press('Tab');
    await expect(card.locator('summary')).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(card.locator('details p')).toBeVisible();
    await expect(card.locator('details p')).toHaveText(decision.reason);
  }
  if (mobile) {
    let bottom = -Infinity;
    for (const block of await panel.locator('figure, fieldset, details').all()) {
      const box = await block.boundingBox();
      expect(box!.y).toBeGreaterThanOrEqual(bottom - 1);
      bottom = box!.y + box!.height;
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  await info.attach(phase + '-reasoning', { body: await panel.screenshot(), contentType: 'image/png' });
  await page.keyboard.press('Tab');
  await expect(panel.getByRole('button', { name: 'Reset predictions' })).toBeFocused();
  await page.keyboard.press('Space');
  await expect(panel.getByRole('radio').first()).toBeFocused();
  await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
  await expect(panel.locator('details[open]')).toHaveCount(0);

  if (sequential) await expect(panel.getByRole('article')).toHaveCount(1);
  await panel.getByRole('radio').last().check();
  await panel.locator('summary').last().click();
  await toggle(reader, title).press('Enter');
  await expect(toggle(reader, title)).toBeFocused();
  await expect(panel).toBeHidden();
  await openFreshDecision(reader, title, sequential);
  // The syllabus journey navigates away with these choices and explanations visible.
  for (const index of decisions.keys()) {
    const card = panel.getByRole('article').nth(index);
    await card.getByRole('radio').last().check();
    await card.locator('summary').click();
  }
}
