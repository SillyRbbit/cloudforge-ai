import { execFileSync } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import type { Page } from '@playwright/test';
import type { CertificationCatalog, EnrollmentAttempt, SelectorNote } from '../../apps/web/lib/types';
import { expect, test } from './coach-fixture';
import { button } from './foundry-fixture';
import { learnerState } from './learner-database';
import { account, setupOwner } from './learner-fixture';

async function signInInvitedLearner(page: Page, url: string, databasePath: string) {
  const email = 'notes-learner@cloudforge.test';
  const password = crypto.randomUUID();
  const issued = execFileSync('.venv/bin/python', ['-m', 'cloudforge', 'issue-beta-invite'], {
    encoding: 'utf8', input: email + '\n',
    env: { ...process.env, CLOUDFORGE_DATABASE_URL: 'sqlite:///' + databasePath, CLOUDFORGE_BETA_INVITES: 'true' },
  });
  const code = issued.match(/Invitation code \(expires in 24 hours\): ([A-Za-z0-9_-]{43})/)?.[1];
  if (!code) throw new Error('Expected a code from the disposable invitation command.');
  const api = account(page, url);
  const session = await api.read('/auth/session');
  const redeemed = await page.request.post(url + '/api/v1/auth/beta-invitations/redeem', {
    headers: { Origin: url, 'X-CSRF-Token': session.csrf_token },
    data: { email, password, code, display_name: 'Invited note learner' },
  });
  expect(redeemed.status()).toBe(204);
  const signedIn = await api.save('post', '/auth/login', { email, password });
  expect(signedIn.user.beta_learner).toBe(true);
}

async function saveAndEditNote(page: Page, url: string, label: string) {
  const api = account(page, url);
  const workspace = '/exercises/cka-service-selector-repair';
  const manifest = [
    'apiVersion: v1', 'kind: Service', 'metadata: {name: inventory, namespace: study}',
    'spec:', '  ports: [{port: 80, targetPort: 8080}]', '  selector: {app: inventory}',
  ].join('\n');
  const draft = await api.save('put', workspace + '/draft', { exercise_revision: 1, revision: 0, diagnosis: 'selector', manifest });
  const result = await api.save('post', workspace + '/check', { exercise_revision: 1, draft_revision: draft.revision });
  const question = '/exercise-results/' + result.id + '/selector-questions/worker';
  await api.save('post', question, {});
  const original = await api.save('post', question + '/note', { text: label + ' noticed the worker pod.' });
  const bookmark = url + '/#notes/' + original.id;
  await page.goto(bookmark);
  await expect(page.getByText(original.text, { exact: true })).toBeVisible();
  await button(page, 'Edit note').click();
  const edited = label + ' found the inventory label on the worker.';
  await page.getByRole('textbox', { name: 'Note text' }).fill(edited);
  await button(page, 'Save changes').click();
  await expect(page.getByText(edited, { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText(edited, { exact: true })).toBeVisible();
  const note: SelectorNote = await api.read('/notes/' + original.id);
  expect(note).toMatchObject({ text: edited, revision: original.revision + 1, result_id: result.id });
  return note;
}

async function saveFinding(page: Page, url: string, correct: boolean) {
  const api = account(page, url);
  const catalog: CertificationCatalog = await api.read('/certifications');
  const { vendor_id, certification_id, exam_version, package_revision, generation } =
    catalog.courses.find(course => course.certification_id === 'ai-103')!;
  const { enrollment_id } = await api.save('post', '/enrollments',
    { vendor_id, certification_id, exam_version, package_revision, generation });
  const root = '/enrollments/' + enrollment_id;
  const form = 'check-vision';
  const initial: EnrollmentAttempt = await api.save('post', root + '/attempts', { lesson_id: form },
    { 'Idempotency-Key': crypto.randomUUID() });
  const path = root + '/attempts/' + initial.id;
  const question = initial.questions.find(q => q.item_id === 'check-vision-q01')!;
  let revision = initial.revision;
  if (correct) {
    const answer = question.options.find(option => option.text === 'Left 160, top 200, right 480, bottom 400')!;
    const saved = await api.save('put', path + '/responses/' + question.id,
      { revision, option_id: answer.id });
    revision = saved.revision;
  }
  const grade: EnrollmentAttempt = await api.save('post', path + '/submit', { revision });
  expect(grade.score).toBe(correct ? 1 : 0);
  const selection = { form_id: form, item_id: question.item_id, attempt_id: initial.id, question_id: question.id };
  return { root, enrollment_id, selection, grade, correct };
}

type Finding = Awaited<ReturnType<typeof saveFinding>>;

async function downloadFinding(page: Page, url: string, own: Finding, excluded: string[]) {
  const { form_id, item_id, attempt_id, question_id } = own.selection;
  const bookmark = '#' + own.root.slice(1) + '/criterion-evidence/export/' + [form_id, item_id, attempt_id, question_id].join('/');
  await page.goto(url + '/' + bookmark);
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url().endsWith('/criterion-evidence/export/preview') && r.request().method() === 'POST'),
    button(page, 'Preview JSON').click(),
  ]);
  expect(response.ok()).toBe(true);
  const preview = await response.json();
  const visible = page.getByRole('region', { name: 'JSON preview', exact: true });
  await expect(visible).toBeVisible();
  expect(await visible.textContent()).toBe(preview.json_text);
  const [file] = await Promise.all([page.waitForEvent('download'), button(page, 'Download JSON').click()]);
  expect(file.suggestedFilename()).toBe('cloudforge-ai103-criterion-evidence-v1.json');
  const bytes = await readFile((await file.path())!);
  expect(bytes.equals(Buffer.from(preview.json_text, 'utf8'))).toBe(true);
  const json = bytes.toString('utf8');
  expect(JSON.parse(json)).toMatchObject({
    evidence_type: 'ai103_criterion', assessment: { form_id, attempt_id, score: own.grade.score, total: own.grade.total },
    criterion: { item_id, question_id, outcome: own.correct ? 'met' : 'missed', score: own.correct ? 1 : 0 },
    delayed_check: null,
  });
  for (const value of excluded) expect(json).not.toContain(value);
  return preview.preview_token;
}

test('invited learner and owner retain separate selector notes and criterion JSON downloads',
  { tag: '@beta-invites' }, async ({ page: owner, browser, coachApp }) => {
    const { url, databasePath, packageRegistryPath } = coachApp;
    execFileSync('.venv/bin/python', ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
    await setupOwner(owner, url);
    const context = await browser.newContext();
    try {
      const beta = await context.newPage();
      await signInInvitedLearner(beta, url, databasePath);
      async function prepare(page: Page, label: string, answer: boolean) {
        const note = await saveAndEditNote(page, url, label);
        const finding = await saveFinding(page, url, answer);
        return { page, note, finding };
      }
      const first = await prepare(owner, 'Owner', true);
      const second = await prepare(beta, 'Beta learner', false);
      const before = learnerState(databasePath);
      for (const [own, other] of [[first, second], [second, first]]) {
        const { page, note, finding } = own;
        const api = account(page, url);
        expect((await api.read('/notes')).notes).toEqual([note]);
        await page.goto(url + '/#notes/' + other.note.id);
        await expect(page.getByRole('alert').filter({ hasText: 'This note could not be found.' })).toBeVisible();
        const foreign = url + '/api/v1/notes/' + other.note.id;
        const session = await api.read('/auth/session');
        const headers = { Origin: url, 'X-CSRF-Token': session.csrf_token };
        for (const res of [await page.request.get(foreign), await page.request.patch(foreign,
          { headers, data: { text: 'Cross-account edit', revision: other.note.revision } })]) {
          expect(res.status()).toBe(404);
          expect(await res.json()).toEqual({ code: 'note_not_found', message: 'This note could not be found.' });
        }
        for (const person of [own, other]) {
          expect(await account(person.page, url).read('/notes/' + person.note.id)).toEqual(person.note);
        }

        const peer = other.finding.selection;
        const token = await downloadFinding(page, url, finding,
          [other.note.text, other.note.id, other.note.result_id, peer.attempt_id, peer.question_id,
            other.finding.enrollment_id, own.note.text, own.note.id]);
        const endpoint = url + '/api/v1' + finding.root + '/criterion-evidence/export';
        for (const selection of [{ ...finding.selection, question_id: peer.question_id },
          { ...finding.selection, attempt_id: peer.attempt_id }, peer]) {
          for (const action of ['preview', 'download']) {
            const data = action === 'preview' ? selection : { ...selection, preview_token: token };
            const res = await page.request.post(endpoint + '/' + action, { headers, data });
            expect(res.status()).toBe(404);
            expect(await res.json()).toEqual({
              code: 'criterion_export_unavailable', message: 'This selected criterion evidence is unavailable.',
            });
            expect(res.headers()['content-disposition']).toBeUndefined();
          }
        }
      }
      expect(learnerState(databasePath)).toBe(before);
    } finally {
      await context.close();
    }
  });
