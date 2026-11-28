import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';

const title = 'What did the import change?';
const toggle = (reader: Locator) => reader.getByRole('button', { name: title, exact: true });

export async function openFreshImport(reader: Locator) {
  await expect(toggle(reader)).toHaveAttribute('aria-expanded', 'false');
  await toggle(reader).press('Enter');
  const panel = reader.getByRole('region', { name: title, exact: true });
  await expect(panel.getByRole('radio')).toHaveCount(9);
  await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
  await expect(panel.locator('details[open]')).toHaveCount(0);
  return panel;
}

export async function exerciseImport(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshImport(reader);
  await expect(panel).toContainText('Fictional packet I1. The owner wants to keep the existing depot');
  await expect(panel).toContainText('The plan summaries and outcomes are fictional');
  await expect(panel.locator('article h3')).toHaveText(['Identify the depot', 'Review the import', 'Respond to the next plan']);
  await expect(panel.locator('figure code')).toHaveText([
    'import {\n  to = example_depot.main\n  id = "depot-47"\n}',
    /Import depot-47 at example_depot.main\s+1 to import, 0 to add, 0 to change, 0 to destroy/,
    /replacement proposed\s+Configured location differs/,
  ]);
  const decisions = [
    { choice: 'The object ID is depot-47.', reason: /id to find depot-47.*to expression names its destination address, example_depot.main.*owns the depot.*binding at another address or in another state/ },
    { choice: 'Review proposes the binding.', reason: /Review shows a proposed binding.*saves the binding in the selected state.*keeps its identity, depot-47.*terraform state list confirms the address is tracked there.*cannot establish that every configuration argument matches/ },
    { choice: 'Pause, reconcile the configured location', reason: /could destroy the depot.*Leave the replacement unapplied.*reconcile the configuration.*Review a fresh normal plan before any apply.*fresh plan’s result is unknown/ },
  ];
  for (const [index, decision] of decisions.entries()) {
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

  await panel.getByRole('radio').last().check();
  await panel.locator('summary').last().click();
  await toggle(reader).press('Enter');
  await expect(toggle(reader)).toBeFocused();
  await expect(panel).toBeHidden();
  await openFreshImport(reader);
  // The syllabus journey navigates away with these choices and explanations visible.
  for (const card of await panel.getByRole('article').all()) {
    await card.getByRole('radio').last().check();
    await card.locator('summary').click();
  }
}
