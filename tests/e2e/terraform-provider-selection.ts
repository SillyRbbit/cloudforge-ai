import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';

const title = 'Which provider will Terraform use?';
const opener = (reader: Locator) => reader.getByRole('button', { name: title, exact: true });

export async function openFreshProviderSelection(reader: Locator) {
  const toggle = opener(reader);
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await toggle.press('Enter');
  const panel = reader.getByRole('region', { name: title, exact: true });
  await expect(panel.getByRole('radio')).toHaveCount(9);
  await expect(panel.getByRole('radio', { checked: true })).toHaveCount(0);
  await expect(panel.locator('details[open]')).toHaveCount(0);
  return panel;
}

export async function exerciseProviderSelection(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshProviderSelection(reader);
  await expect(panel).toContainText('Unexecuted teaching scenario. Both initialization cases start independently');
  await expect(panel).toContainText('Hypothetical available versions: 5.20.2, 5.20.3, and 5.21.0. Assume no other constraints.');
  await expect(panel.locator('figcaption')).toHaveText([
    'Supplied lock entry · .terraform.lock.hcl', 'Provider requirement · required_providers',
    'Default AWS configuration', 'Aliased AWS configuration', 'Resource selection',
  ]);
  await expect(panel.locator('figure code')).toHaveText([
    /provider "registry\.terraform\.io\/hashicorp\/aws"\s*\{\s*version = "5\.20\.2"/,
    /source\s*= "hashicorp\/aws"\s+version = "~> 5\.20\.0"/,
    /provider "aws"\s*\{\s*region = "us-east-1"/,
    /alias\s*= "secondary"\s+region = "us-west-2"/,
    /resource "aws_s3_bucket" "archive"\s*\{\s*provider = aws\.secondary/,
  ]);

  const cases = [
    { name: 'Ordinary initialization', explanation: /5\.20\.2\. The supplied lock entry selects this version.*satisfies the requirement/ },
    { name: 'Initialization with an upgrade', explanation: /5\.20\.3\. The provider requirement allows versions from 5\.20\.0 up to, but excluding, 5\.21\.0/ },
    { name: 'Provider for the archive bucket', explanation: /hashicorp\/aws in us-west-2.*provider = aws\.secondary.*alias = "secondary".*Both AWS blocks use the same selected hashicorp\/aws version/ },
  ];
  for (const [i, item] of cases.entries()) {
    const card = panel.getByRole('article', { name: item.name });
    const radios = card.getByRole('radio');
    await page.keyboard.press('Tab');
    await expect(radios.first()).toBeFocused();
    await page.keyboard.press('ArrowDown');
    await expect(radios.nth(1)).toBeChecked();
    await page.keyboard.press('Tab');
    await expect(card.locator('summary')).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(card.locator('details p')).toBeVisible();
    await expect(card.locator('details p')).toHaveText(item.explanation);
    await expect(panel.locator('details[open]')).toHaveCount(i + 1);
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
  await opener(reader).press('Enter');
  await expect(opener(reader)).toBeFocused();
  await expect(panel).toBeHidden();
  await openFreshProviderSelection(reader);
  // The syllabus helper leaves this lesson and reopens it through browser history.
  for (const card of await panel.getByRole('article').all()) {
    await card.getByRole('radio').last().check();
    await card.locator('summary').click();
  }
}
