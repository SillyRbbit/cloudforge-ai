import { readFile } from 'node:fs/promises';
import { devices } from '@playwright/test';
import { expect, test } from './coach-fixture';
import { button, checkNoOverflow, enter, link, otherOwner } from './foundry-fixture';
import { learnerState } from './learner-database';
import { account } from './learner-fixture';

const entry = 'Export my AI-103 criterion evidence';
const filename = 'cloudforge-ai103-criterion-evidence-v1.json';

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' AI-103 criterion export', () => {
    test.use(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('downloads the chosen finding and numbered recheck across a newer score and two-service restart', {
      tag: '@restart-web',
    }, async ({ page, browser, coachApp }) => {
      test.setTimeout(100_000);
      const { url, databasePath } = coachApp;
      const { read, save, enrollment, originalGrades } = await enter(page, coachApp);
      const other = coachApp.seedSecondOwner();
      const quiz = (lesson_id: string) => save('post', enrollment + '/attempts', { lesson_id }, { 'Idempotency-Key': crypto.randomUUID() });
      const form = 'check-vision';
      const item = 'check-vision-q01';
      const original = await quiz(form);
      const path = enrollment + '/attempts/' + original.id;
      const grade = await save('post', path + '/submit', { revision: original.revision });
      const question = grade.questions.find((q: { item_id: string }) => q.item_id === item);
      expect(grade.score).toBe(0);
      const practice = path + '/findings/' + question.id + '/criterion-practice';
      const delayed = practice + '?phase=delayed';
      const command = (endpoint: string, revision: number, command: string, fields = {}) =>
        save('post', endpoint, { command, revision, ...fields });
      const started = await command(practice, 0, 'start');
      const correct = started.item.options.find((o: { text: string }) => o.text === '(30, 40, 150, 160)');
      const offered = await command(practice, started.revision, 'check', { answer: correct.id });
      const day = new Date(offered.review.suggested_date + 'T12:00:00Z');
      day.setUTCDate(day.getUTCDate() - 3);
      const scheduled = await command(practice, offered.revision, 'accept', { scheduled_date: day.toISOString().slice(0, 10) });
      const assigned = await command(delayed, scheduled.revision, 'start');
      const wrong = assigned.item.options.filter((o: { text: string }) => o.text !== '(100, 30, 250, 120)');
      const first = await command(delayed, assigned.revision, 'check', { answer: wrong[0].id });
      const hint = await command(delayed, first.revision, 'hint');
      const second = await command(delayed, hint.revision, 'check', { answer: wrong[1].id });
      expect(second.checks).toMatchObject([{ hint_used: false, outcome: 'incorrect' }, { hint_used: true, outcome: 'incorrect' }]);
      expect(second.review).toMatchObject({ scheduled_date: scheduled.review.scheduled_date, status: 'needs_repair' });
      const draft = await quiz('check-text');
      const draftPath = enrollment + '/attempts/' + draft.id;
      const savedDraft = await save('put', draftPath + '/responses/' + draft.questions[0].id, {
        revision: draft.revision, option_id: draft.questions[0].options[0].id,
      });
      const coach = await read(enrollment + '/coach');
      const pinned = await save('post', enrollment + '/coach', {
        command: 'switch', decision_key: coach.decision_key, session_revision: coach.session_revision,
      });
      expect(pinned.active).toBeTruthy();
      const evidence = '#' + enrollment.slice(1) + '/criterion-evidence';
      const selection = evidence + '/export/' + [form, item, original.id, question.id].join('/');
      const payload = { form_id: form, item_id: item, attempt_id: original.id, question_id: question.id };
      const endpoint = '/api/v1' + enrollment + '/criterion-evidence/export';
      const scoreSelect = page.getByRole('combobox', { name: 'Scored assessment finding', exact: true });
      const checkSelect = page.getByRole('combobox', { name: 'Delayed check (optional)', exact: true });

      async function preview(number: number | null) {
        const [response] = await Promise.all([
          page.waitForResponse(r => new URL(r.url()).pathname === endpoint + '/preview'),
          button(page, 'Preview JSON').click(),
        ]);
        expect(response.ok()).toBe(true);
        expect(response.request().postDataJSON()).toEqual({ ...payload, delayed_check_number: number });
        const data = await response.json() as { json_text: string; preview_token: string };
        const displayed = page.getByRole('region', { name: 'JSON preview', exact: true });
        await expect(displayed).toBeVisible();
        expect(await displayed.textContent()).toBe(data.json_text);
        return data;
      }
      async function download(text: string) {
        const [file] = await Promise.all([page.waitForEvent('download'), button(page, 'Download JSON').click()]);
        expect(await file.failure()).toBeNull();
        expect(file.suggestedFilename()).toBe(filename);
        expect(await readFile((await file.path())!)).toEqual(Buffer.from(text, 'utf8'));
      }

      const before = learnerState(databasePath);
      await page.goto(url + '/' + evidence);
      await link(page, entry).click();
      await expect(button(page, 'Download JSON')).toHaveCount(0);
      await scoreSelect.selectOption(selection);
      await expect(checkSelect).toHaveValue('');
      const alone = await preview(null);
      expect(JSON.parse(alone.json_text)).toMatchObject({
        schema_version: 1, evidence_type: 'ai103_criterion',
        course: { certification_id: 'ai-103', package_revision: 3 },
        assessment: { form_id: form, attempt_id: original.id, score: 0, total: 2 },
        criterion: { item_id: item, question_id: question.id, outcome: 'missed', score: 0, total: 1, hint_used: null, prior_exposure: null },
        delayed_check: null,
      });
      await download(alone.json_text);
      await checkSelect.selectOption('2');
      await expect(button(page, 'Download JSON')).toHaveCount(0);
      const selected = await preview(2);
      expect(JSON.parse(selected.json_text).delayed_check).toMatchObject({ number: 2, outcome: 'incorrect', hint_used: true, prior_exposure: false });
      for (const privateValue of [enrollment.split('/').pop()!, 'coach@cloudforge.test', url, question.prompt, assigned.item.scenario, wrong[1].text, hint.hint]) {
        expect(selected.json_text).not.toContain(privateValue);
      }
      await checkNoOverflow(page);
      expect(learnerState(databasePath)).toBe(before);

      const newer = await quiz(form);
      await save('post', enrollment + '/attempts/' + newer.id + '/submit', { revision: newer.revision });
      const after = learnerState(databasePath);
      await download(selected.json_text);
      expect(learnerState(databasePath)).toBe(after);
      await coachApp.restartApp();
      await page.reload();
      await expect(scoreSelect).toHaveValue(selection);
      await expect(checkSelect).toHaveValue('2');
      await expect(button(page, 'Download JSON')).toHaveCount(0);
      const session = await read('/auth/session');
      const stale = await page.request.post(url + endpoint + '/download', {
        headers: { Origin: url, 'X-CSRF-Token': session.csrf_token },
        data: { ...payload, delayed_check_number: 2, preview_token: selected.preview_token },
      });
      expect(stale.status()).toBe(409);
      expect(stale.headers()['content-disposition']).toBeUndefined();
      const restored = await preview(2);
      expect(restored.json_text).toBe(selected.json_text);
      await download(restored.json_text);
      await checkSelect.selectOption('1');
      expect(JSON.parse((await preview(1)).json_text).delayed_check).toMatchObject({ number: 1, outcome: 'incorrect', hint_used: false });
      expect((await read(path)).review).toEqual(grade.review);
      const reopened = await read(draftPath);
      expect(reopened.deadline_at).toBe(draft.deadline_at);
      expect(reopened.questions).toEqual(savedDraft.questions);
      expect((await read(delayed)).review).toEqual(second.review);
      expect((await read(enrollment + '/coach')).active).toEqual(pinned.active);
      await originalGrades();

      const context = await browser.newContext();
      try {
        const foreign = await context.newPage();
        await otherOwner(foreign, url, other);
        const session = await account(foreign, url).read('/auth/session');
        const pair = { ...payload, delayed_check_number: 2 };
        for (const [action, body] of [['preview', pair], ['download', { ...pair, preview_token: restored.preview_token }]] as const) {
          const response = await foreign.request.post(url + endpoint + '/' + action, {
            headers: { Origin: url, 'X-CSRF-Token': session.csrf_token }, data: body,
          });
          expect(response.status()).toBe(404);
          expect(response.headers()['content-disposition']).toBeUndefined();
          expect(await response.text()).not.toContain(original.id);
        }
        await foreign.goto(url + '/' + selection + '/delayed/2');
        await expect(foreign.getByRole('alert').first()).toBeVisible();
        await expect(foreign.getByRole('region', { name: 'JSON preview' })).toHaveCount(0);
      } finally { await context.close(); }
      expect(learnerState(databasePath)).toBe(after);
    });
  });
}
