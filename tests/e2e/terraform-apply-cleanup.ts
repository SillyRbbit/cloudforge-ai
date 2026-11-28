import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';

const title = 'Which plan actually ran?';
const opener = (reader: Locator) => reader.getByRole('button', { name: title, exact: true });

export async function openFreshCleanup(reader: Locator) {
  const button = opener(reader);
  await expect(button).toHaveAttribute('aria-expanded', 'false');
  await button.focus();
  await button.press('Enter');
  const panel = reader.getByRole('region', { name: title });
  await expect(panel.getByRole('group')).toHaveCount(3);
  await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
  await expect(panel.getByRole('button', { name: 'Show evidence' })).toHaveAttribute('aria-expanded', 'false');
  await expect(panel.getByRole('region', { name: 'Captured run evidence' })).toBeHidden();
  return panel;
}

export async function exerciseCleanup(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshCleanup(reader);
  const blocks = panel.locator('figure, fieldset');
  const sequence = ['Update the label', 'Which label did', 'Review the replacement', 'Was the instance replaced',
    'Remove the managed instance', 'Which file was applied'];
  await expect(blocks).toHaveCount(sequence.length);
  let bottom = -Infinity;
  for (const [i, text] of sequence.entries()) {
    const block = blocks.nth(i);
    await expect(block).toContainText(text);
    if (mobile) {
      const box = await block.boundingBox();
      expect(box!.y).toBeGreaterThanOrEqual(bottom - 1);
      bottom = box!.y + box!.height;
    }
  }
  const evidence = panel.getByRole('region', { name: 'Captured run evidence' });
  for (const group of await panel.getByRole('group').all()) {
    await page.keyboard.press('Tab');
    await expect(group.getByRole('radio').first()).toBeFocused();
    await page.keyboard.press('ArrowDown');
    await expect(group.getByRole('radio').nth(1)).toBeChecked();
  }
  await expect(evidence).toBeHidden();
  await page.keyboard.press('Tab');
  await expect(panel.getByRole('button', { name: 'Show evidence' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(evidence).toBeVisible();
  await expect(evidence.locator('pre')).toHaveText([
    'terraform apply -no-color update.tfplan\nApply complete! Resources: 0 added, 1 changed, 0 destroyed.\nlabel = "green"',
    'terraform show -json replace.tfplan\n"actions": ["delete","create"]',
    'terraform apply -no-color cleanup.tfplan\nApply complete! Resources: 0 added, 0 changed, 1 destroyed.\nterraform state list',
  ]);
  await expect(evidence).toContainText('exited with code 0 and returned empty output');
  await expect(evidence).toContainText('Saved plans, backups and command logs can still exist');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await info.attach(phase + '-evidence', { body: await panel.screenshot(), contentType: 'image/png' });

  await page.keyboard.press('Tab');
  await expect(panel.getByRole('button', { name: 'Reset predictions' })).toBeFocused();
  await page.keyboard.press('Space');
  await expect(panel.getByRole('radio').first()).toBeFocused();
  await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
  await expect(evidence).toBeHidden();

  await panel.getByRole('radio').first().check();
  await panel.getByRole('button', { name: 'Show evidence' }).click();
  await opener(reader).press('Enter');
  await expect(opener(reader)).toBeFocused();
  await expect(panel).toBeHidden();
  await openFreshCleanup(reader);
  // Leave a choice and the evidence visible for the same-document navigation check.
  await panel.getByRole('radio').first().check();
  await panel.getByRole('button', { name: 'Show evidence' }).click();
}
