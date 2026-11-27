import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';

const comparison = (panel: Locator) => panel.getByRole('region', { name: 'Compare Terraform plans', exact: true });
const compareButton = (panel: Locator) => panel.getByRole('button', { name: 'Compare Terraform plans', exact: true });
const firstRadio = (panel: Locator) => panel.getByRole('article', { name: 'Plan A', exact: true })
  .getByRole('radio', { name: 'Keep the existing instance', exact: true });

async function assertFresh(panel: Locator) {
  await expect(panel.getByRole('radio')).toHaveCount(4);
  await expect(panel.locator('input:checked')).toHaveCount(0);
  for (const article of await panel.getByRole('article').all()) {
    await expect(article.getByText('Ordered actions', { exact: true })).toBeHidden();
  }
  await expect(panel.getByRole('button', { name: 'Show plan details', exact: true })).toBeVisible();
}

async function assertLayout(page: Page, panel: Locator, mobile: boolean) {
  const articles = panel.getByRole('article');
  await expect(articles).toHaveCount(2);
  // DOM order remains A then B regardless of the responsive visual arrangement.
  await expect(articles.nth(0)).toHaveAccessibleName('Plan A');
  await expect(articles.nth(1)).toHaveAccessibleName('Plan B');
  for (const article of await articles.all()) {
    await expect(article.getByRole('radio')).toHaveCount(2);
    await expect(article.locator('dl').first()).toBeVisible();
    await expect(article.locator('dl').first()).toContainText('input');
    await expect(article.locator('dl').first()).toContainText('triggers_replace');
    await expect(article.locator('dl').first()).toContainText('→');
    expect(await article.evaluate(element => {
      const excerpt = element.querySelector('dl');
      const radio = element.querySelector('input[type="radio"]');
      return !!excerpt && !!radio && !!(excerpt.compareDocumentPosition(radio) & Node.DOCUMENT_POSITION_FOLLOWING);
    }), 'The plan excerpt precedes its prediction in reading order').toBe(true);
  }
  const [a, b] = await Promise.all([articles.nth(0).boundingBox(), articles.nth(1).boundingBox()]);
  expect(a).not.toBeNull();
  expect(b).not.toBeNull();
  if (mobile) {
    expect(b!.y).toBeGreaterThanOrEqual(a!.y + a!.height - 1);
    expect(Math.abs(a!.x - b!.x)).toBeLessThan(2);
    expect(Math.abs(a!.width - b!.width)).toBeLessThan(2);
  } else {
    expect(b!.x).toBeGreaterThanOrEqual(a!.x + a!.width - 1);
    expect(Math.abs(a!.y - b!.y)).toBeLessThan(2);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
}

async function capture(panel: Locator, testInfo: TestInfo, name: string) {
  const path = testInfo.outputPath(name + '.png');
  await panel.screenshot({ path });
  await testInfo.attach(name, { path, contentType: 'image/png' });
}

export async function exercisePlanComparison(page: Page, setup: Locator, mobile: boolean, testInfo: TestInfo, phase: string) {
  const notes = setup.getByRole('group', { name: 'My preparation notes', exact: true });
  const notesBefore = await notes.getByRole('status').innerText();
  const trigger = compareButton(setup);
  await expect(trigger).toHaveAttribute('aria-expanded', 'false');
  await trigger.focus();
  await page.keyboard.press('Enter');
  await expect(trigger).toHaveAttribute('aria-expanded', 'true');
  const panel = comparison(setup);
  await assertFresh(panel);
  await assertLayout(page, panel, mobile);
  const initialText = await panel.innerText();
  const originalURL = page.url();
  await capture(panel, testInfo, phase + '-predictions');

  // Use native radio keyboard behavior. Deliberately predict replacement for A
  // and retention for B: prediction alone must not add a verdict or a score.
  await page.keyboard.press('Tab');
  await expect(firstRadio(panel)).toBeFocused();
  await page.keyboard.press('Space');
  await page.keyboard.press('ArrowDown');
  const aReplace = panel.getByRole('article', { name: 'Plan A', exact: true })
    .getByRole('radio', { name: 'Replace the existing instance', exact: true });
  await expect(aReplace).toBeChecked();
  await page.keyboard.press('Tab');
  const bKeep = panel.getByRole('article', { name: 'Plan B', exact: true })
    .getByRole('radio', { name: 'Keep the existing instance', exact: true });
  await expect(bKeep).toBeFocused();
  await page.keyboard.press('Space');
  await expect(bKeep).toBeChecked();
  await expect(aReplace).toBeChecked();
  expect(await panel.innerText()).toBe(initialText);
  for (const article of await panel.getByRole('article').all()) {
    await expect(article.getByText('Ordered actions', { exact: true })).toBeHidden();
  }

  await page.keyboard.press('Tab');
  const reveal = panel.getByRole('button', { name: 'Show plan details', exact: true });
  await expect(reveal).toBeFocused();
  await page.keyboard.press('Space');
  for (const [name, action, input] of [['Plan A', 'update', 'var.label'], ['Plan B', 'delete → create', 'var.generation']]) {
    const article = panel.getByRole('article', { name, exact: true });
    await expect(article.getByText('Ordered actions', { exact: true })).toBeVisible();
    const details = await article.evaluate(element => Object.fromEntries(Array.from(element.querySelectorAll('dt')).map(term =>
      [term.textContent?.trim(), term.nextElementSibling?.textContent?.trim()])));
    expect(details).toMatchObject({ 'Resource address': 'terraform_data.release', 'Ordered actions': action, 'Changed input': input });
  }
  await assertLayout(page, panel, mobile);
  await capture(panel, testInfo, phase + '-revealed');
  await page.keyboard.press('Tab');
  await expect(panel.getByRole('button', { name: 'Reset comparison', exact: true })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(firstRadio(panel)).toBeFocused();
  await assertFresh(panel);
  expect(await panel.innerText()).toBe(initialText);
  await expect(notes.getByRole('status')).toHaveText(notesBefore);
  expect(page.url()).toBe(originalURL);

  // Collapsing the comparator clears its predictions and revealed details.
  await firstRadio(panel).check();
  await reveal.click();
  await trigger.click();
  await expect(panel).toBeHidden();
  await trigger.click();
  await assertFresh(panel);
  // Leave local state populated: the existing guide-close journey must clear it.
  await firstRadio(panel).check();
  await reveal.click();
}

export async function openFreshComparison(setup: Locator) {
  await expect(compareButton(setup)).toHaveAttribute('aria-expanded', 'false');
  await compareButton(setup).click();
  const panel = comparison(setup);
  await assertFresh(panel);
  return panel;
}
