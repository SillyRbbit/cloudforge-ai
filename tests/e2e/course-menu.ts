import { expect, type Page } from '@playwright/test';

export async function showCourseMenu(page: Page) {
  if (!await page.evaluate(() => matchMedia('(max-width: 650px)').matches)) return;
  const toggle = page.getByRole('button', { name: /Course menu$/ });
  await expect(toggle).toBeVisible();
  if (await toggle.getAttribute('aria-expanded') === 'false') await toggle.click();
}

export async function openCkaSection(page: Page, name: string) {
  await showCourseMenu(page);
  await page.getByRole('navigation', { name: 'CKA navigation' }).getByRole('button', { name, exact: true }).click();
}
