import { execFileSync } from 'node:child_process';
import type { Page } from '@playwright/test';
import type { CertificationCard } from '../../apps/web/lib/types';
import { expect } from './coach-fixture';
import { account } from './learner-fixture';

const email = 'beta-learner@cloudforge.test';
type Account = ReturnType<typeof account>;
export type Attempt = {
  id: string; revision: number; deadline_at: string; score: number | null; status: string; lesson_id: string;
  questions: { id: string; options: { id: string }[]; selected_option_id: string | null }[];
};

export function issueInvitation(databasePath: string) {
  const invitation = execFileSync('.venv/bin/python', ['-m', 'cloudforge', 'issue-beta-invite'], {
    encoding: 'utf8', input: email + '\n', env: {
      ...process.env, PYTHONPATH: 'services/api', CLOUDFORGE_BETA_INVITES: 'true',
      CLOUDFORGE_DATABASE_URL: 'sqlite:///' + databasePath,
    },
  });
  const token = invitation.match(/Invitation code \(expires in 24 hours\): ([A-Za-z0-9_-]{43})/)?.[1];
  if (!token) throw new Error('The terminal did not issue a disposable invitation.');
  return token;
}

export async function redeemAndSignIn(learner: Page, url: string, token: string) {
  await learner.goto(url);
  await learner.getByRole('button', { name: 'Use an invitation' }).click();
  await expect(learner.getByRole('heading', { name: 'Redeem your invitation' })).toBeVisible();
  expect(await learner.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(learner.url()).toBe(url + '/');
  await learner.getByLabel('Display name').fill('Beta Learner');
  await learner.getByLabel('Email').fill(email);
  await learner.getByLabel('Invitation code').fill(token);
  const password = crypto.randomUUID();
  await learner.getByLabel('Password', { exact: true }).fill(password);
  await learner.getByRole('button', { name: 'Redeem invitation', exact: true }).click();
  await expect(learner.getByText('Your learner account is ready.', { exact: false })).toBeVisible();
  const learnerAccount = account(learner, url);
  expect((await learnerAccount.read('/auth/session')).user).toBeNull();
  await learner.getByLabel('Email').fill(email);
  await learner.getByLabel('Password', { exact: true }).fill(password);
  await learner.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(learner.getByTestId('dashboard-coach')).toBeEnabled();
  return learnerAccount;
}

export async function enroll({ save }: Account, card: CertificationCard) {
  const { vendor_id, certification_id, exam_version, package_revision, generation } = card;
  const result = await save('post', '/enrollments', { vendor_id, certification_id, exam_version, package_revision, generation });
  return '/enrollments/' + result.enrollment_id;
}

export async function recordAttempt({ save }: Account, base: string, lesson_id: string, option: number, submit: boolean) {
  const attempts = base + '/attempts';
  const initial: Attempt = await save('post', attempts, { lesson_id }, { 'Idempotency-Key': crypto.randomUUID() });
  const path = attempts + '/' + initial.id;
  const first = initial.questions[0];
  const selected = first.options[option].id;
  const saved: Attempt = await save('put', path + '/responses/' + first.id, { option_id: selected, revision: initial.revision });
  expect(saved.questions[0].selected_option_id).toBe(selected);
  const attempt: Attempt = submit
    ? await save('post', path + '/submit', base ? { revision: saved.revision } : {})
    : saved;
  return { path, attempt, selected };
}
