import { execFileSync } from 'node:child_process';
import { basename, dirname, resolve } from 'node:path';
import { type Page } from '@playwright/test';
import { expect } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';

const python = resolve('.venv/bin/python');
const course = 'Microsoft AI-103 · Developing AI apps and agents on Azure';
export const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
export const link = (page: Page, name: string) => page.getByRole('link', { name, exact: true });
type Local = { url: string; databasePath: string; packageRegistryPath: string };

export function saveResponse(page: Page, path: string) {
  return page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1' + path && r.request().method() === 'POST')
    .then(async response => {
      expect(response.ok(), path + ' ' + await response.text()).toBe(true);
      return response.json();
    });
}

export async function enter(page: Page, local: Local) {
  expect(basename(dirname(local.packageRegistryPath))).toMatch(/^cloudforge-coach-e2e-/);
  execFileSync(python, [resolve('scripts/install-ai103-pilot.py'), '--registry', local.packageRegistryPath, '--revision', '3']);
  await setupOwner(page, local.url);
  const { read, save } = account(page, local.url);
  const cka = await save('post', '/attempts', { lesson_id: 'cka-contexts' }, { 'Idempotency-Key': crypto.randomUUID() });
  const ckaResult = await save('post', '/attempts/' + cka.id + '/submit', {});
  await link(page, 'Certification catalog').click();
  const card = page.getByRole('article', { name: course, exact: true });
  const enrolled = saveResponse(page, '/enrollments');
  await card.getByRole('button', { name: 'Enroll', exact: true }).click();
  const enrollment = '/enrollments/' + (await enrolled).enrollment_id;
  const form = await save('post', enrollment + '/attempts', { lesson_id: 'check-plan' }, { 'Idempotency-Key': crypto.randomUUID() });
  const formPath = enrollment + '/attempts/' + form.id;
  const prior = await save('post', formPath + '/submit', { revision: form.revision });
  const pagePath = local.url + '/#' + enrollment.slice(1) + '/foundry-lab';
  const api = enrollment + '/foundry-lab/attempts';
  await link(page, 'Open guided Foundry lab').click();
  await expect(page).toHaveURL(pagePath);
  async function originalGrades() {
    expect((await read(formPath)).review).toEqual(prior.review);
    expect((await read('/attempts/' + cka.id)).review).toEqual(ckaResult.review);
  }
  return { read, save, enrollment, api, pagePath, originalGrades };
}

export async function checkNoOverflow(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
}

export async function denyOtherCourses(page: Page, url: string, base: string, id: string) {
  const cka = (await account(page, url).read('/certifications')).courses.find((c: { certification_id: string }) => c.certification_id === 'cka');
  expect(cka.enrollment_id).toBeTruthy();
  const path = '/api/v1/enrollments/' + cka.enrollment_id + '/foundry-lab/attempts/' + id;
  const denied = await page.request.get(url + path);
  expect(denied.status()).toBe(404);
  expect(await denied.text()).not.toContain(id);
  expect(base).not.toContain(cka.enrollment_id);
}

type Stage = 'responses' | 'responses-unsupported' | 'cleanup-pending' | 'cleanup-failed' | 'cleanup-verified';
export function rehearse(local: Local, id: string, stage: Stage) {
  expect(basename(dirname(local.databasePath))).toMatch(/^cloudforge-coach-e2e-/);
  expect(basename(local.databasePath)).toBe('account.sqlite3');
  // Supply only this fixture's paths to the offline terminal workflow.
  execFileSync(python, [resolve('scripts/foundry-lab.py'), 'rehearse', id, '--database', local.databasePath, '--stage', stage], {
    env: { HOME: dirname(local.databasePath), PATH: '/usr/bin:/bin', PYTHONPATH: resolve('services/api'),
      AZURE_CONFIG_DIR: resolve(dirname(local.databasePath), 'offline-azure'), CLOUDFORGE_PACKAGE_REGISTRY: local.packageRegistryPath },
    encoding: 'utf8', timeout: 15_000,
  });
}

export async function otherOwner(page: Page, url: string, owner: { email: string; password: string }) {
  await page.goto(url);
  await page.getByLabel('Email', { exact: true }).fill(owner.email);
  await page.getByLabel('Password', { exact: true }).fill(owner.password);
  await button(page, 'Sign in').click();
  await expect(page.getByTestId('dashboard-coach')).toBeVisible();
}

export async function startRehearsal(page: Page, api: string, pagePath: string) {
  await page.getByRole('radio', { name: 'Offline rehearsal', exact: true }).check();
  await page.getByRole('checkbox', { name: 'I understand this rehearsal uses simulated resources and cleanup' }).check();
  const started = saveResponse(page, api);
  await button(page, 'Start rehearsal').click();
  const attempt = await started;
  await expect(page).toHaveURL(pagePath + '/' + attempt.id);
  return attempt;
}

export const room = 'The reading room opens at 10:00 on Saturdays.';
export const supported = [room, 'Visitors must ask at the desk before handling a map folder.',
  'A bicycle travels free when space is available.', 'Tickets can be bought at the pier kiosk.',
  'The last return time is printed on the ticket.'];
export const reminder = 'Delete the Azure resources you created for this lab to avoid ongoing charges.';
export const friday = 'The Alder depot will restock on Friday.';
