import { execFileSync } from 'node:child_process';
import { basename, dirname, resolve } from 'node:path';
import { devices, type Page } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';
import { fixtureSql, learnerState } from './learner-database';

const python = resolve('.venv/bin/python');
const course = 'Microsoft AI-103 · Developing AI apps and agents on Azure';
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const link = (page: Page, name: string) => page.getByRole('link', { name, exact: true });
type Local = { url: string; databasePath: string; packageRegistryPath: string };

function saveResponse(page: Page, path: string) {
  return page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1' + path && r.request().method() === 'POST')
    .then(async response => {
      expect(response.ok(), path + ' ' + await response.text()).toBe(true);
      return response.json();
    });
}

async function enter(page: Page, local: Local) {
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

async function checkNoOverflow(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
}

async function denyOtherCourses(page: Page, url: string, base: string, id: string) {
  const cka = (await account(page, url).read('/certifications')).courses.find((c: { certification_id: string }) => c.certification_id === 'cka');
  expect(cka.enrollment_id).toBeTruthy();
  const path = '/api/v1/enrollments/' + cka.enrollment_id + '/foundry-lab/attempts/' + id;
  const denied = await page.request.get(url + path);
  expect(denied.status()).toBe(404);
  expect(await denied.text()).not.toContain(id);
  expect(base).not.toContain(cka.enrollment_id);
}

type Stage = 'responses' | 'responses-unsupported' | 'cleanup-pending' | 'cleanup-failed' | 'cleanup-verified';
function rehearse(local: Local, id: string, stage: Stage) {
  expect(basename(dirname(local.databasePath))).toMatch(/^cloudforge-coach-e2e-/);
  expect(basename(local.databasePath)).toBe('account.sqlite3');
  // Supply only this fixture's paths to the offline terminal workflow.
  execFileSync(python, [resolve('scripts/foundry-lab.py'), 'rehearse', id, '--database', local.databasePath, '--stage', stage], {
    env: { HOME: dirname(local.databasePath), PATH: '/usr/bin:/bin', PYTHONPATH: resolve('services/api'),
      AZURE_CONFIG_DIR: resolve(dirname(local.databasePath), 'offline-azure'), CLOUDFORGE_PACKAGE_REGISTRY: local.packageRegistryPath },
    encoding: 'utf8', timeout: 15_000,
  });
}

async function otherOwner(page: Page, url: string, owner: { email: string; password: string }) {
  await page.goto(url);
  await page.getByLabel('Email', { exact: true }).fill(owner.email);
  await page.getByLabel('Password', { exact: true }).fill(owner.password);
  await button(page, 'Sign in').click();
  await expect(page.getByTestId('dashboard-coach')).toBeVisible();
}

async function startRehearsal(page: Page, api: string, pagePath: string) {
  await page.getByRole('radio', { name: 'Offline rehearsal', exact: true }).check();
  await page.getByRole('checkbox', { name: 'I understand this rehearsal uses simulated resources and cleanup' }).check();
  const started = saveResponse(page, api);
  await button(page, 'Start rehearsal').click();
  const attempt = await started;
  await expect(page).toHaveURL(pagePath + '/' + attempt.id);
  return attempt;
}

const cleanupNotice = 'Delete the Azure resources you created for this lab to avoid ongoing charges. Open the Azure portal, delete this lab’s dedicated resource group and any resources you created separately for this attempt, then verify they’re gone.';
const accountURL = 'https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account';
const accountNotice = 'You need an Azure account and access to an active Azure subscription to run this live lab. If you don’t have one, you can create a free Azure account at ' + accountURL + '. Eligible new users can use trial credits for eligible services. Azure resources can incur charges, so check the estimated lab cost and your available credits before starting.';

async function review(page: Page, path: string, pass: boolean) {
  await page.getByLabel('Supported-question response').selectOption('grounded');
  await page.getByLabel('Missing-detail response').selectOption(pass ? 'unknown' : 'unsupported');
  const saved = saveResponse(page, path + '/review');
  await button(page, 'Submit response review').click();
  return saved;
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' offline Foundry lab', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    for (const outcome of ['passed', 'failed', 'cancelled', 'expired'] as const) {
      test(outcome + ' attempt keeps its exact responses and separate cleanup status after restarting both services',
        { tag: '@restart-web' }, async ({ page, browser, coachApp }) => {
          test.setTimeout(100_000);
          const local = coachApp;
          const offsite: string[] = [];
          await page.context().route('**/*', async route => {
            if (new URL(route.request().url()).origin === local.url) await route.continue();
            else { offsite.push(route.request().url()); await route.abort(); }
          });
          const { read, enrollment, api, pagePath, originalGrades } = await enter(page, local);
          const secondary = coachApp.seedSecondOwner();
          const beforeStart = learnerState(local.databasePath);
          const disclosure = page.getByRole('region', { name: 'Azure account and cost disclosure' });
          await expect(disclosure).toContainText(accountNotice);
          await expect(disclosure.getByRole('link', { name: accountURL })).toHaveAttribute('href', accountURL);
          const preflight = page.getByRole('region', { name: 'Resources, permissions and estimated cost' });
          await expect(preflight).toContainText('East US 2');
          await expect(preflight).toContainText('Global Standard');
          await expect(preflight).toContainText('gpt-4.1-mini');
          await expect(preflight).toContainText('$0.00144 USD');
          await expect(preflight).toContainText('Cleanup scope');
          const live = page.getByRole('radio', { name: 'Live Azure lab', exact: true });
          await expect(live).not.toBeChecked();
          await live.check();
          await expect(page.getByLabel('Azure subscription ID')).toBeVisible();
          await expect(button(page, 'Start live lab')).toBeDisabled();
          await page.getByLabel('Azure subscription ID').fill('00000000-0000-4000-8000-000000000123');
          await page.getByLabel('Maximum spend (USD)').fill('0');
          await page.getByLabel('I approve this subscription, region, model, deployment type and maximum spend').check();
          await page.getByLabel('I approve deletion of this attempt’s dedicated resource group and separately created lab resources').check();
          await expect(button(page, 'Start live lab')).toBeDisabled();
          await page.getByLabel('I confirmed available trial credits cover this eligible use').check();
          await expect(button(page, 'Start live lab')).toBeEnabled();
          expect((await read(api)).attempts).toEqual([]);
          expect(learnerState(local.databasePath)).toBe(beforeStart);
          await checkNoOverflow(page);
          const attempt = await startRehearsal(page, api, pagePath);
          const id = attempt.id, attemptPath = api + '/' + id, exact = pagePath + '/' + id;
          expect(attempt).toMatchObject({ mode: 'rehearsal', answers: [], package_revision: 3, review: null,
            approval: { subscription_id: null, max_spend_usd_cents: 0 }, cleanup_verified_at: null });
          expect(attempt.evidence_label).toBe('Synthetic local rehearsal');
          await expect(page.getByRole('main')).toContainText(attempt.evidence_label);
          const heading = page.getByRole('region', { name: 'Cleanup checklist' });
          await expect(heading).toBeVisible();
          await expect(page.getByText(cleanupNotice, { exact: true })).toBeVisible();

          rehearse(local, id, outcome === 'failed' ? 'responses-unsupported' : 'responses');
          await button(page, 'Refresh evidence').click();
          const withResponses = await read(attemptPath);
          expect(withResponses.evidence_label).toBe(attempt.evidence_label);
          expect(withResponses.preflight_at).toBeTruthy();
          expect(withResponses.inventory).toBeTruthy();
          for (const a of withResponses.answers) {
            expect(a.response_id).toBeTruthy();
            expect(Number.isFinite(Date.parse(a.recorded_at))).toBe(true);
          }
          expect(withResponses.answers.map((a: { question_id: string }) => a.question_id)).toEqual(['count', 'restock']);
          expect(withResponses.answers[0].answer).toMatch(/12|twelve/i);
          expect(withResponses.answers[1].answer).toBe(outcome === 'failed'
            ? 'The Alder depot will restock on Friday.' : 'The note gives no restock date.');
          for (const a of withResponses.answers) {
            await expect(page.getByRole('region', { name: 'Agent response review' })).toContainText(a.answer);
            await expect(page.getByRole('region', { name: 'Agent response review' })).toContainText(a.response_id);
          }
          const scope = page.getByRole('region', { name: 'Saved lab scope' });
          await scope.getByText('Recorded resource inventory', { exact: true }).click();
          for (const resource of withResponses.inventory.resource_ids) await expect(scope).toContainText(resource);
          await expect(scope).toContainText(withResponses.inventory.agent_id);
          await coachApp.restartApp();
          await page.goto(pagePath);
          await link(page, 'Open saved attempt').click();
          await expect(page).toHaveURL(exact);
          expect((await read(attemptPath)).answers).toEqual(withResponses.answers);
          expect((await read(attemptPath)).deadline_at).toBe(attempt.deadline_at);

          if (outcome === 'passed' || outcome === 'failed') {
            await review(page, attemptPath, outcome === 'passed');
          } else if (outcome === 'cancelled') {
            const canceled = saveResponse(page, attemptPath + '/cancel');
            await button(page, 'Cancel attempt').click();
            await button(page, 'Confirm cancellation').click();
            await canceled;
          } else {
            // Set only this disposable attempt's deadline in the past.
            fixtureSql(local.databasePath, 'db.execute("UPDATE foundry_lab_runs SET started_at=started_at-10800,deadline=started_at-1 WHERE id=?",(sys.argv[2],))\ndb.commit()', id);
            await page.reload();
          }
          const finished = await read(attemptPath);
          expect(finished.status).toBe(outcome);
          expect(finished.review).toEqual(outcome === 'passed' || outcome === 'failed'
            ? { supported_answer: 'grounded', missing_answer: outcome === 'passed' ? 'unknown' : 'unsupported' } : null);
          expect(finished.cleanup_verified_at).toBeNull();
          expect(finished.cleanup_state).toBe('pending');
          expect(finished.answers).toEqual(withResponses.answers);
          await expect(page.getByText(cleanupNotice, { exact: true })).toBeVisible();
          await link(page, 'Course overview').click();
          const courseLab = page.getByRole('region', { name: 'Guided Foundry lab' });
          await expect(courseLab).toContainText(cleanupNotice);
          await expect(courseLab).toContainText(attempt.resource_group);
          await courseLab.getByRole('link', { name: 'Review cleanup' }).click();
          await expect(page).toHaveURL(exact + '/cleanup');
          await expect(heading).toBeVisible();
          for (const stage of ['cleanup-failed', 'cleanup-pending', 'cleanup-verified'] as const) {
            rehearse(local, id, stage);
            await button(page, 'Refresh evidence').click();
            const afterCleanup = await read(attemptPath);
            expect(afterCleanup.answers).toEqual(finished.answers);
            expect(afterCleanup.review).toEqual(finished.review);
            expect(afterCleanup.status).toBe(finished.status);
            if (stage === 'cleanup-verified') {
              expect(afterCleanup.cleanup_state).toBe('verified');
              await expect(heading).toContainText(/verified/i);
              expect(afterCleanup.cleanup_verified_at).toBeTruthy();
            } else {
              expect(afterCleanup.cleanup_verified_at).toBeNull();
              expect(afterCleanup.cleanup_issue).toBe(stage === 'cleanup-failed' ? 'provider_error' : 'group_present');
              await expect(heading).toContainText(/pending/i);
              await coachApp.restartApp();
              await page.goto(pagePath);
              await link(page, 'Resume cleanup').click();
              await expect(page).toHaveURL(exact + '/cleanup');
              const resumedCleanup = await read(attemptPath);
              expect(resumedCleanup.cleanup_issue).toBe(afterCleanup.cleanup_issue);
              expect(resumedCleanup.answers).toEqual(withResponses.answers);
              expect(resumedCleanup.cleanup_verified_at).toBeNull();
            }
            await expect(heading).toContainText(/cleanup|resource group/i);
          }
          await coachApp.restartApp();
          await page.reload();
          await expect(page).toHaveURL(exact + '/cleanup');
          const reopened = await read(attemptPath);
          expect(reopened.cleanup_verified_at).toBeTruthy();
          expect(reopened.answers).toEqual(withResponses.answers);
          expect(reopened.review).toEqual(finished.review);
          await expect(page.getByText(cleanupNotice, { exact: true })).toBeVisible();
          await originalGrades();
          await denyOtherCourses(page, local.url, enrollment, id);
          await checkNoOverflow(page);

          if (outcome === 'passed') {
            const context = await browser.newContext();
            try {
              const other = await context.newPage();
              await otherOwner(other, local.url, secondary);
              const denied = await other.request.get(local.url + '/api/v1' + attemptPath);
              expect(denied.status()).toBe(404);
              expect(await denied.text()).not.toContain(id);
            } finally {
              await context.close();
            }
          }
          expect(offsite).toEqual([]);
        });
    }
  });
}
