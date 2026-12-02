import { showCourseMenu } from './course-menu';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { test, expect } from './coach-fixture';
import { setupOwner, account } from './learner-fixture';
import type { EnrollmentAttempt } from '../../apps/web/lib/types';

for (const width of [1440, 768, 390]) {
  test('resumes the same Terraform check from its lesson after signing back in at ' + width, async ({ page, coachApp }, info) => {
    const { url, packageRegistryPath } = coachApp;
    await page.setViewportSize({ width, height: 844 });
    execFileSync(resolve('.venv/bin/python'), ['scripts/install-terraform-course.py', '--registry', packageRegistryPath, '--activate']);
    await setupOwner(page, url);
    const link = (name: string) => page.getByRole('link', { name, exact: true });
    const button = (name: string) => page.getByRole('button', { name, exact: true });
    await link('Find a course').press('Enter');
    await page.getByRole('article', {name:/Terraform Associate/}).getByRole('button', {name:'Enroll',exact:true}).press('Enter');
    await button('Start course').press('Enter');
    await expect(button('Start practice')).toBeVisible();
    const lesson = page.url();
    const created = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith('/attempts'));
    await button('Start practice').press('Enter');
    const attempt: EnrollmentAttempt = await (await created).json();
    const radio = page.getByRole('radio').first();
    await radio.press('Space');
    await showCourseMenu(page);
    await link('History').press('Enter');
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByRole('button', {name:'Stay here'})).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(dialog).toHaveCount(0);
    await expect(radio).toBeChecked();
    await link('Switch course').press('Enter');
    await dialog.getByRole('button', {name:'Save and switch'}).press('Enter');
    await page.getByRole('article', {name:'Certified Kubernetes Administrator',exact:true}).getByRole('link', {name:'Course overview'}).press('Enter');
    await button('Sign out').press('Enter');
    await page.getByLabel('Email', {exact:true}).fill('coach@cloudforge.test');
    if (width === 1440) {
      // Reproduce a cookie rotation after the page received its sign-out CSRF token.
      expect(await account(page, url).save('post', '/auth/logout', {})).toMatchObject({ user: null });
    }
    await page.getByLabel('Password', {exact:true}).fill('Local-coach-fixture-only!');
    await button('Sign in').press('Enter');
    await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeVisible();
    await page.getByRole('region', {name:'Continue learning'}).getByRole('link', {name:'Resume practice'}).press('Enter');
    await expect(radio).toBeChecked();
    await expect(page.locator('main time').first()).toHaveAttribute('datetime', attempt.deadline_at);
    const bookmark = page.url();
    await page.goto(lesson);
    const resume = link('Resume practice');
    await expect(resume).toHaveAttribute('href', new URL(bookmark).hash);
    await expect(page.locator('main time')).toHaveAttribute('datetime', attempt.deadline_at);
    await resume.scrollIntoViewIfNeeded();
    await page.screenshot({path:info.outputPath('lesson-resume.png')});
    const writes: string[] = [];
    page.on('request', req => { if (req.method() === 'POST' && req.url().endsWith('/attempts')) writes.push(req.url()); });
    await resume.press('Enter');
    await expect(page).toHaveURL(bookmark);
    await expect(radio).toBeChecked();
    await expect(page.locator('main time').first()).toHaveAttribute('datetime', attempt.deadline_at);
    await expect(page.getByRole('heading', { name: 'Knowledge practice', exact: true })).toBeFocused();
    await showCourseMenu(page);
    await expect(link('Practice')).toHaveAttribute('aria-current', 'location');
    expect(writes).toEqual([]);
    const endpoint = new URL(bookmark).hash.slice(1);
    const saved = await account(page,url).read('/'+endpoint);
    expect(saved.questions[0].selected_option_id).toBe(attempt.questions[0].options[0].id);
    expect(saved.deadline_at).toBe(attempt.deadline_at);
  });
}

test('sign-out returns to sign-in while a course navigation is loading', async ({ page, coachApp }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await setupOwner(page, coachApp.url);
  const signOut = page.getByRole('button', { name: 'Sign out', exact: true });
  const catalog = page.getByRole('link', { name: 'Certification catalog', exact: true });
  let releaseLogout!: () => void;
  const holdLogout = new Promise<void>(resolve => { releaseLogout = resolve; });
  let releaseSession!: () => void;
  const holdSession = new Promise<void>(resolve => { releaseSession = resolve; });
  await page.route('**/auth/logout', async route => {
    const response = await route.fetch();
    await holdLogout;
    await route.fulfill({ response });
  });
  await page.route('**/auth/session', async route => {
    await holdSession;
    await route.continue();
  });
  try {
    const pendingLogout = page.waitForRequest('**/auth/logout');
    await signOut.click();
    await pendingLogout;
    const pendingSession = page.waitForRequest('**/auth/session');
    await catalog.click();
    await pendingSession;
    await expect(page.getByRole('heading', { name: 'Opening your workspace' })).toBeVisible();
    releaseLogout();
    await expect(page.getByLabel('Email', { exact: true })).toBeVisible();
  } finally {
    releaseLogout();
    releaseSession();
  }
});
