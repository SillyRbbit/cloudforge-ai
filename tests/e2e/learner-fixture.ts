import { type Page } from '@playwright/test';
import { expect } from './coach-fixture';
import { seedPracticalObservations, type PracticalRequirement } from './live-lab-operator';

export const validPolicy = `apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: api-ingress, namespace: study}
spec:
  podSelector: {matchLabels: {app: api}}
  policyTypes: [Ingress]
  ingress:
    - from: [{podSelector: {matchLabels: {role: client}}}]
      ports: [{protocol: TCP, port: 8080}]
`;

export async function setupOwner(page: Page, url: string) {
  await page.goto(url);
  await page.getByLabel('Display name', { exact: true }).fill('Coach learner');
  await page.getByLabel('Email', { exact: true }).fill('coach@cloudforge.test');
  await page.getByLabel('Password', { exact: true }).fill('Local-coach-fixture-only!');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await expect(page.getByTestId('dashboard-coach')).toBeEnabled();
}

export function account(page: Page, url: string) {
  async function read(path: string) {
    const response = await page.request.get(url + '/api/v1' + path);
    expect(response.ok(), path).toBe(true);
    return response.json();
  }
  async function save(method: 'post' | 'put' | 'patch', path: string, data: object, extra: Record<string, string> = {}) {
    const session = await read('/auth/session');
    const response = await page.request[method](url + '/api/v1' + path, {
      headers: { Origin: url, 'X-CSRF-Token': session.csrf_token, ...extra }, data,
    });
    expect(response.ok(), path + ' ' + await response.text()).toBe(true);
    return response.json();
  }
  return { read, save };
}

// The terminal observation writer is restricted to this test's disposable database.
export async function gradedPractical(page: Page, app: {url: string; databasePath: string},
  misses: PracticalRequirement[], previous?: string, assisted = false) {
  const { read, save } = account(page, app.url);
  const runs = '/live-lab/runs';
  const attempt = await save('post', runs, { lab_type: 'practical', previous_run_id: previous });
  seedPracticalObservations(app.databasePath, attempt.id, ['preflight', 'setup']);
  if (assisted) await save('post', runs + '/' + attempt.id + '/hint', {});
  seedPracticalObservations(app.databasePath, attempt.id, ['submit', 'cleanup'], misses);
  const saved = await read(runs + '/' + attempt.id);
  const result = saved.practical.result;
  expect(result.score).toBe(3 - misses.length);
  const hash = '#live-practical/' + attempt.id + '/' + result.event_id;
  return { id: attempt.id, result, hash, url: app.url + '/' + hash };
}
