import { devices, type Page } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { expect, test } from './coach-fixture';

const exerciseId = 'cka-service-selector-repair';
const objective = 'troubleshooting-05';
const lesson = 'cka-service-selectors';
const exercisePath = '/api/v1/exercises/' + exerciseId;

async function createAccount(page: Page, url: string) {
  await page.goto(url);
  await page.getByLabel('Display name', { exact: true }).fill('Service learner');
  await page.getByLabel('Email', { exact: true }).fill('service-case@cloudforge.test');
  await page.getByLabel('Password', { exact: true }).fill('Disposable-service-case!');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await expect(page.getByTestId('dashboard-coach')).toBeEnabled();
}

async function openCase(page: Page, fromLesson: boolean) {
  await page.getByRole('button', { name: 'Objective map', exact: true }).click();
  const row = page.getByTestId('objective-' + objective);
  await expect(row.getByTestId('objective-exercise-' + objective + '-' + exerciseId)).toBeVisible();
  if (fromLesson) {
    await row.getByTestId('objective-lesson-' + objective + '-' + lesson).click();
    await page.getByTestId('lesson-exercise-' + exerciseId).click();
  } else {
    await row.getByTestId('objective-exercise-' + objective + '-' + exerciseId).click();
  }
  await expect(page.getByRole('textbox', { name: 'YAML manifest' })).toBeVisible();
}

async function read(page: Page, url: string) {
  const response = await page.request.get(url);
  expect(response.ok(), url).toBe(true);
  return response.json();
}

function service(selector: Record<string, string>) {
  return [
    'apiVersion: v1', 'kind: Service', 'metadata: {name: inventory, namespace: study}',
    'spec:', '  ports: [{port: 80, targetPort: 8080, protocol: TCP}]',
    '  selector: ' + JSON.stringify(selector), '',
  ].join('\n');
}

async function check(page: Page, yaml: string, outcome: string, expectedScore = outcome === 'miss' ? 3 : 4) {
  await page.getByRole('textbox', { name: 'YAML manifest' }).fill(yaml);
  const checked = page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith(exercisePath + '/check'));
  await page.getByRole('button', { name: 'Check manifest', exact: true }).click();
  const response = await checked;
  expect(response.ok()).toBe(true);
  const result = await response.json();
  expect(result).toMatchObject({
    exercise_id: exerciseId, exercise_revision: 1, grader_revision: 1, manifest: yaml,
    label: 'manifest checked', total: 4, score: expectedScore,
    case: { fixture_revision: 1, outcome, diagnosis: 'selector' },
  });
  await expect(page.getByTestId('exercise-result').getByText('manifest checked', { exact: true })).toBeVisible();
  await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', outcome);
  return result;
}

async function inspect(page: Page, id: string) {
  await page.getByTestId('case-inspect-' + id).click();
  await expect(page.getByTestId('case-snapshot-' + id)).toBeVisible();
}

async function capture(page: Page, name: string) {
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await mkdir('work', { recursive: true });
  await page.screenshot({ path: 'work/service-case-' + name + '.png', animations: 'disabled' });
}

for (const device of ['desktop', 'mobile'] as const) {
  test.describe(device + ' Service troubleshooting', () => {
    test.use(device === 'mobile'
      ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
      : { viewport: { width: 1440, height: 900 } });

    test('independent snapshot inspection and first repair reopen after restart', async ({ page, coachApp }) => {
      await createAccount(page, coachApp.url);
      await openCase(page, true);
      const workspaceUrl = coachApp.url + exercisePath;
      const initial = await read(page, workspaceUrl);
      const editor = page.getByRole('textbox', { name: 'YAML manifest' });
      expect(initial.case).toMatchObject({ fixture_revision: 1, inspected: [], hints: [] });
      await expect(editor).toHaveValue(initial.case.starter_manifest);
      await expect(page.getByText(/snapshot/i).first()).toBeVisible();
      await inspect(page, 'endpointslice');
      await expect(page.getByTestId('case-snapshot-endpointslice')).toContainText(/endpoints:\s*\[\]/);
      await inspect(page, 'pods');
      const pods = page.getByTestId('case-snapshot-pods');
      await expect(pods).toContainText('api-blue');
      await expect(pods).toContainText('api-green');
      await expect(pods).toContainText('worker-blue');
      await capture(page, 'snapshot-' + device);
      await page.getByTestId('case-diagnosis').selectOption('selector');
      const repair = device === 'desktop' ? service({ tier: 'api' }) : service({ app: 'inventory', tier: 'api' });
      await editor.fill(repair);
      await page.getByRole('button', { name: 'Save draft', exact: true }).click();
      await expect(page.locator('#draft-status')).toHaveText('Draft saved to your account.');
      const beforeCheck = await read(page, workspaceUrl);
      expect(beforeCheck.draft).toMatchObject({ manifest: repair, diagnosis: 'selector' });
      expect(beforeCheck.case.inspected.slice().sort()).toEqual(['endpointslice', 'pods']);
      expect(beforeCheck.case.hints).toEqual([]);
      const caseUrl = page.url();
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(caseUrl);
      await expect(editor).toHaveValue(repair);
      await expect(page.getByTestId('case-diagnosis')).toHaveValue('selector');
      expect(await read(page, workspaceUrl)).toEqual(beforeCheck);
      const pass = await check(page, repair, 'first_unassisted');
      expect(pass.case.inspected.slice().sort()).toEqual(['endpointslice', 'pods']);
      expect(pass.case.hints).toEqual([]);
      await expect(page.getByTestId('case-result-inspected')).toContainText(/EndpointSlice/);
      await expect(page.getByTestId('case-result-inspected')).toContainText(/Pods/);
      await expect(page.getByTestId('case-result-hints')).toHaveText('None');
      await capture(page, 'independent-' + device);
      const resultUrl = page.url();
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(resultUrl);
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'first_unassisted');
      expect(await read(page, coachApp.url + '/api/v1/exercise-results/' + pass.id)).toEqual(pass);
      await page.getByRole('button', { name: /Back to exercise/ }).click();
      await expect(editor).toHaveValue(repair);
      await expect(page.getByTestId('exercise-result-' + pass.id)).toBeVisible();

      // An independent case pass favors an objective with less independent work.
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      await expect(page.getByTestId('coach-objective')).toHaveAttribute('data-objective', 'workloads-02');
      const decision = (await read(page, coachApp.url + '/api/v1/coach?scope=dashboard')).session;
      expect(decision.evidence).toContainEqual(expect.objectContaining({
        kind: 'manifest', objective_id: objective, exercise_id: exerciseId, result_id: pass.id, outcome: 'first_unassisted',
      }));
      await expect(page.getByTestId('coach-evidence-result-' + pass.id)).toBeVisible();
    });

    test('explain a saved result and edit its submitted draft after restart', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      await createAccount(page, coachApp.url);
      await openCase(page, false);
      const workspaceUrl = coachApp.url + exercisePath;
      const editor = page.getByRole('textbox', { name: 'YAML manifest' });
      const diagnosis = page.getByTestId('case-diagnosis');
      await diagnosis.selectOption('selector');
      const submission = service({ app: 'inventory' }).replace('targetPort: 8080', 'targetPort: 9090');
      const original = await check(page, submission, 'miss', 2);
      const submittedDraft = (await read(page, workspaceUrl)).draft;
      const resultUrl = page.url();
      const resultApiUrl = coachApp.url + '/api/v1/exercise-results/' + original.id;

      // The account has since saved a different selector and diagnosis without submitting them.
      await page.getByRole('button', { name: /Back to exercise/ }).click();
      const newer = service({ track: 'green' });
      await editor.fill(newer);
      await diagnosis.selectOption('readiness');
      await page.getByRole('button', { name: 'Save draft', exact: true }).click();
      await expect(page.locator('#draft-status')).toHaveText('Draft saved to your account.');
      const newerDraft = (await read(page, workspaceUrl)).draft;
      expect(newerDraft).toMatchObject({ manifest: newer, diagnosis: 'readiness' });
      await page.getByTestId('exercise-result-' + original.id).click();
      await expect(page).toHaveURL(resultUrl);

      const choice = page.getByLabel('Requirement to explain');
      await expect(choice.locator('option[value="port"]')).toHaveCount(1);
      await expect(choice.locator('option[value="diagnosis"]')).toHaveCount(0);
      await choice.selectOption('selector');
      expect((await read(page, workspaceUrl)).case.hints).toEqual([]);
      const response = page.waitForResponse(r => r.url() === resultApiUrl + '/explanation/selector' && r.request().method() === 'POST');
      await page.getByRole('button', { name: 'Explain this result', exact: true }).click();
      const explained = await response;
      expect(explained.ok()).toBe(true);
      const answer = await explained.json();
      expect(answer).toMatchObject({
        status: 'explained', result_id: original.id, exercise_id: exerciseId,
        draft_revision: submittedDraft.revision, requirement_id: 'selector',
        citation: {
          revision: 1, passage: expect.any(String),
          url: expect.stringMatching(/^https:\/\/github\.com\/kubernetes\/website\/blob\/[0-9a-f]{40}\/.*labels\.md#L\d+-L\d+$/),
        },
      });
      await expect(page.getByTestId('explanation-text')).toContainText(/worker/i);
      const citation = page.getByTestId('explanation-citation');
      await expect(citation).toContainText(answer.citation.title);
      await expect(citation).toContainText('Passage revision 1');
      await expect(citation).toContainText(answer.citation.passage);
      await expect(citation.getByRole('link')).toHaveAttribute('href', answer.citation.url);
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

      const reopen = page.getByTestId('reopen-submitted-draft');
      await reopen.click();
      const draftUrl = page.url();
      await expect(editor).toHaveValue(submission);
      await expect(diagnosis).toHaveValue('selector');
      await expect(page.getByRole('button', { name: 'Check manifest', exact: true })).toBeDisabled();
      expect((await read(page, workspaceUrl)).draft).toEqual(newerDraft);
      await coachApp.restartApp();
      await page.reload();
      await expect(page).toHaveURL(draftUrl);
      await expect(editor).toHaveValue(submission);
      await expect(diagnosis).toHaveValue('selector');
      expect((await read(page, workspaceUrl)).draft).toEqual(newerDraft);
      expect(await read(page, resultApiUrl)).toEqual(original);

      const repair = service({ tier: 'api' });
      await editor.fill(repair);
      await page.getByRole('button', { name: 'Replace saved draft', exact: true }).click();
      await expect(page.getByRole('button', { name: 'Check manifest', exact: true })).toBeEnabled();
      const saved = (await read(page, workspaceUrl)).draft;
      expect(saved).toMatchObject({ manifest: repair, diagnosis: 'selector' });
      expect(saved.revision).toBeGreaterThan(newerDraft.revision);
      const repaired = await check(page, repair, 'hinted_repair');
      expect(repaired.id).not.toBe(original.id);
      expect(await read(page, resultApiUrl)).toEqual(original);
      await page.goto(resultUrl);
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'miss');
      await expect(page.getByTestId('feedback-selector')).toContainText('worker-blue');

      await page.getByRole('button', { name: /Back to exercise/ }).click();
      const malformed = 'apiVersion: v1\nkind: Service\nspec: [\n';
      const invalid = await check(page, malformed, 'miss', 1);
      await choice.selectOption('selector');
      await page.getByRole('button', { name: 'Explain this result', exact: true }).click();
      await expect(page.getByRole('heading', { name: 'Insufficient evidence' })).toBeVisible();
      await expect(citation).toHaveCount(0);
      expect((await read(page, workspaceUrl)).case.hints).toEqual(invalid.case.hints);
      await reopen.click();
      await expect(page).toHaveURL(coachApp.url + '/#exercise/' + exerciseId + '/' + invalid.id + '/draft');
      await expect(editor).toHaveValue(malformed);
      await expect(diagnosis).toHaveValue('selector');
    });

    test('ask about my selector using an older saved check after restart', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      await createAccount(page, coachApp.url);
      await openCase(page, false);
      const workspaceUrl = coachApp.url + exercisePath;
      const resultApi = coachApp.url + '/api/v1/exercise-results/';
      const editor = page.getByRole('textbox', { name: 'YAML manifest' });
      const diagnosis = page.getByTestId('case-diagnosis');
      const back = page.getByRole('button', { name: /Back to exercise/ });
      const panel = page.getByRole('region', { name: 'Ask about my selector' });
      const answer = page.getByTestId('selector-answer');
      const citation = answer.getByTestId('selector-citation');
      const podRow = (name: string) => answer.getByTestId('selector-pod-' + name);
      const prompts = {
        matched: 'Which Pods matched?',
        missed: 'Why was an intended API Pod missed?',
        worker: 'Why was the worker included?',
      };

      async function expectLabel(name: string, key: string, expected: string, actual: string, matches: boolean) {
        const row = podRow(name).getByRole('row').filter({ has: page.getByRole('rowheader', { name: key, exact: true }) });
        await expect(row.getByRole('cell').nth(0)).toHaveText(expected);
        await expect(row.getByRole('cell').nth(1)).toContainText(actual);
        await expect(row.getByRole('cell').nth(1)).toContainText(matches ? 'Matches' : 'Mismatch');
      }

      async function ask(id: string, question: keyof typeof prompts) {
        const response = page.waitForResponse(r => r.request().method() === 'POST'
          && r.url() === resultApi + id + '/selector-questions/' + question);
        await panel.getByRole('button', { name: prompts[question], exact: true }).click();
        const reply = await response;
        expect(reply.ok()).toBe(true);
        const body = await reply.json();
        expect(body).toMatchObject({ result_id: id, question });
        await expect(answer).toContainText(body.explanation);
        return body;
      }

      await diagnosis.selectOption('selector');
      const zero = await check(page, service({ tier: 'backend', zone: 'west' }), 'miss');
      expect((await read(page, workspaceUrl)).case.hints).toEqual([]);
      const noMatches = await ask(zero.id, 'matched');
      expect(noMatches).toMatchObject({ status: 'explained', service_namespace: 'study' });
      expect(noMatches.pods).toHaveLength(3);
      for (const [name, tier] of [['api-blue', 'api'], ['api-green', 'api'], ['worker-blue', 'worker']]) {
        expect(noMatches.pods).toContainEqual(expect.objectContaining({
          name, namespace: 'study', namespace_matches: true, matched: false,
          labels: expect.arrayContaining([
            { key: 'tier', expected: 'backend', actual: tier, matches: false },
            { key: 'zone', expected: 'west', actual: null, matches: false },
          ]),
        }));
        await expect(podRow(name)).toContainText('study');
        await expect(podRow(name)).toContainText('Did not match');
        await expectLabel(name, 'tier', 'backend', tier, false);
        await expectLabel(name, 'zone', 'west', 'Key absent', false);
      }
      await expect(citation).toContainText(noMatches.citation.passage);
      expect(noMatches.citation.url).toMatch(/^https:\/\/github\.com\/kubernetes\/website\/blob\/[0-9a-f]{40}\/.*labels\.md#L\d+-L\d+$/);
      await expect(citation.getByRole('link').first()).toHaveAttribute('href', noMatches.citation.url);

      await back.click();
      const partialManifest = service({ tier: 'api', track: 'blue' });
      const partial = await check(page, partialManifest, 'miss');
      const partialUrl = page.url();
      const missedApi = await ask(partial.id, 'missed');
      expect(missedApi.pods).toContainEqual(expect.objectContaining({
        name: 'api-green', namespace: 'study', role: 'intended', matched: false,
        labels: expect.arrayContaining([
          { key: 'tier', expected: 'api', actual: 'api', matches: true },
          { key: 'track', expected: 'blue', actual: 'green', matches: false },
        ]),
      }));
      await expect(podRow('api-green')).toContainText('study');
      await expectLabel('api-green', 'tier', 'api', 'api', true);
      await expectLabel('api-green', 'track', 'blue', 'green', false);
      await ask(partial.id, 'matched');
      await expect(podRow('api-blue')).toBeVisible();

      await back.click();
      const broad = await check(page, service({ app: 'inventory' }), 'miss');
      const worker = await ask(broad.id, 'worker');
      expect(worker.pods).toContainEqual(expect.objectContaining({
        name: 'worker-blue', namespace: 'study', role: 'worker', matched: true,
        labels: [{ key: 'app', expected: 'inventory', actual: 'inventory', matches: true }],
      }));
      await expect(podRow('worker-blue')).toContainText('study');
      await expect(podRow('worker-blue').getByText('Matched', { exact: true })).toBeVisible();
      await expectLabel('worker-blue', 'app', 'inventory', 'inventory', true);
      await answer.scrollIntoViewIfNeeded();
      await capture(page, 'selector-worker-' + device);

      await back.click();
      const currentManifest = service({ tier: 'worker' });
      await editor.fill(currentManifest);
      await diagnosis.selectOption('readiness');
      await page.getByRole('button', { name: 'Save draft', exact: true }).click();
      await expect(page.locator('#draft-status')).toHaveText('Draft saved to your account.');
      const currentDraft = (await read(page, workspaceUrl)).draft;
      await page.getByTestId('exercise-result-' + partial.id).click();
      await expect(page).toHaveURL(partialUrl);
      await coachApp.restartApp();
      await page.reload();
      await expect(page).toHaveURL(partialUrl);
      expect(await ask(partial.id, 'missed')).toEqual(missedApi);
      await answer.getByRole('button', { name: 'Reopen submitted draft' }).click();
      await expect(page).toHaveURL(partialUrl + '/draft');
      await expect(editor).toHaveValue(partialManifest);
      await expect(diagnosis).toHaveValue('selector');
      await expect(page.getByRole('button', { name: 'Check manifest', exact: true })).toBeDisabled();
      const workspace = await read(page, workspaceUrl);
      expect(workspace.draft).toEqual(currentDraft);
      expect(workspace.case.hints.map((h: { result_id: string }) => h.result_id).sort())
        .toEqual([zero.id, partial.id, broad.id].sort());
      for (const submission of [zero, partial, broad]) {
        expect(await read(page, resultApi + submission.id)).toEqual(submission);
      }

      await editor.fill(service({ tier: 'api' }));
      await page.getByRole('button', { name: 'Replace saved draft', exact: true }).click();
      await expect(page.getByRole('button', { name: 'Check manifest', exact: true })).toBeEnabled();
      await check(page, service({ tier: 'api' }), 'hinted_repair');
      await expect(panel).toHaveCount(0);
      await back.click();
      const malformed = await check(page, 'spec: [', 'miss', 1);
      const insufficient = await ask(malformed.id, 'matched');
      expect(insufficient).toMatchObject({ status: 'insufficient_evidence', pods: [], citation: null });
      await expect(answer.getByRole('button', { name: 'Save to my notes' })).toHaveCount(0);
      await expect(answer).toContainText(/YAML/i);
      await expect(citation).toHaveCount(0);
      expect((await read(page, workspaceUrl)).case.hints).toEqual(malformed.case.hints);
    });

    const predictions: {
      finding: string; selector: Record<string, string>; fixture: string; matches: string[]; wrong: string[];
    }[] = [
      { finding: 'none', selector: { tier: 'backend' }, fixture: 'ledger-routing', matches: [], wrong: [] },
      { finding: 'subset', selector: { tier: 'api', track: 'blue' }, fixture: 'charts-routing', matches: ['charts-east'], wrong: ['charts-west', 'charts-sandbox'] },
      { finding: 'unintended', selector: { app: 'inventory' }, fixture: 'weather-routing', matches: ['forecast-v1', 'index-builder', 'forecast-v2'], wrong: [] },
    ];

    for (const scenario of predictions) {
      test('practice this note reopens ' + scenario.finding + ' predictions and results', { tag: '@restart-web' }, async ({ page, browser, coachApp }) => {
        await createAccount(page, coachApp.url);
        await openCase(page, false);
        await page.getByTestId('case-diagnosis').selectOption('selector');
        const original = await check(page, service(scenario.selector), 'miss');
        const originalUrl = page.url();
        const api = coachApp.url + '/api/v1';
        const noteRequest = api + '/exercise-results/' + original.id + '/selector-questions/matched/note';
        await page.getByRole('button', { name: 'Which Pods matched?', exact: true }).click();
        const savingNote = page.waitForResponse(r => r.url() === noteRequest && r.request().method() === 'POST');
        await page.getByRole('button', { name: 'Save to my notes', exact: true }).click();
        const note = await (await savingNote).json();
        expect(note.failure_type).toBe(scenario.finding);

        // Keep an unfinished dashboard repair while practicing from a different view.
        await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
        await page.getByTestId('dashboard-coach').click();
        await expect(page.getByTestId('coach-action')).toHaveAttribute('data-action', 'repair');
        const coachUrl = api + '/coach?scope=dashboard';
        const coachBefore = await read(page, coachUrl);
        const originalHistory = await read(page, coachApp.url + exercisePath);
        await page.getByRole('button', { name: 'My notes', exact: true }).click();
        const row = page.getByTestId('note-' + note.id);
        const edited = 'This is my own wording about routing.';
        if (scenario.finding === 'subset') {
          await row.getByRole('button', { name: 'Open note', exact: true }).click();
          await page.getByRole('button', { name: 'Edit note', exact: true }).click();
          await page.getByRole('textbox', { name: 'Note text', exact: true }).fill(edited);
          await page.getByRole('button', { name: 'Save changes', exact: true }).click();
          await expect(page.getByText(edited, { exact: true })).toBeVisible();
        }
        const assigning = page.waitForResponse(r => r.url() === api + '/notes/' + note.id + '/practice' && r.request().method() === 'POST');
        await page.getByRole('button', { name: 'Practice this note', exact: true }).click();
        const assignment = await (await assigning).json();
        expect(assignment).toMatchObject({
          note_id: note.id, source_result_id: original.id, fixture: { id: scenario.fixture, revision: 1 }, results: [],
        });
        const workspaceUrl = coachApp.url + '/#note-practice/' + assignment.id;
        const savedUrl = api + '/note-practices/' + assignment.id;
        await expect(page).toHaveURL(workspaceUrl);
        const choose = (name: string) => page.getByRole('checkbox', { name, exact: true });
        const submit = page.getByRole('button', { name: 'Check prediction', exact: true });
        await expect(submit).toBeDisabled();
        for (const pod of assignment.fixture.pods) await expect(choose(pod.name)).toBeVisible();
        await expect(choose('No Pods match')).toBeVisible();

        async function selectChoice(name: string, checked: boolean) {
          const choice = choose(name);
          if (await choice.isChecked() === checked) return;
          const saving = page.waitForResponse(r => r.url() === savedUrl + '/draft' && r.request().method() === 'PUT');
          await choice.setChecked(checked);
          expect((await saving).ok()).toBe(true);
        }
        async function submitPrediction(outcome: string, label: string) {
          const checking = page.waitForResponse(r => r.url() === savedUrl + '/checks' && r.request().method() === 'POST');
          await submit.click();
          const response = await checking;
          expect(response.ok()).toBe(true);
          const { results: [result] } = await response.json();
          expect(result.outcome).toBe(outcome);
          await expect(page).toHaveURL(workspaceUrl + '/result/' + result.id);
          await expect(page.getByText(label, { exact: true }).first()).toBeVisible();
          return result;
        }
        const prediction = scenario.wrong.length ? scenario.wrong : scenario.matches;
        for (const name of prediction.length ? prediction : ['No Pods match']) await selectChoice(name, true);
        const unfinished = await read(page, savedUrl);
        expect(unfinished.selected_pod_ids.slice().sort()).toEqual(prediction.slice().sort());
        expect(unfinished.no_pods_match).toBe(!prediction.length);
        await coachApp.restartApp();
        await page.reload();
        await expect(page).toHaveURL(workspaceUrl);
        for (const name of prediction.length ? prediction : ['No Pods match']) await expect(choose(name)).toBeChecked();
        expect(await read(page, savedUrl)).toEqual(unfinished);
        const earlierTab = scenario.wrong.length ? await page.context().newPage() : null;
        if (earlierTab) {
          await earlierTab.goto(workspaceUrl);
          await expect(earlierTab.getByRole('checkbox', { name: 'charts-west', exact: true })).toBeChecked();
          await capture(page, 'practice-prediction-' + device);
        }

        const first = scenario.wrong.length
          ? await submitPrediction('incorrect', 'Incorrect prediction')
          : await submitPrediction('fresh_first', 'Correct first prediction');
        const firstUrl = page.url();
        if (scenario.wrong.length) {
          // This misses the selected API and adds both a wrong-label and a wrong-namespace Pod.
          for (const [name, namespace, evidence] of [
            ['charts-east', 'analytics', ['interface', 'query', 'region', 'east']],
            ['charts-west', 'analytics', ['region', 'east', 'west']],
            ['charts-sandbox', 'sandbox', ['interface', 'query', 'region', 'east', 'analytics']],
          ] as const) {
            const feedback = page.getByTestId('note-practice-feedback-' + name);
            for (const detail of [name, namespace, ...evidence]) await expect(feedback).toContainText(detail);
          }
          await capture(page, 'practice-feedback-' + device);
          await page.getByRole('button', { name: 'Try again', exact: true }).click();
          for (const name of scenario.wrong) await selectChoice(name, false);
          for (const name of scenario.matches) await selectChoice(name, true);
          await submitPrediction('retry', 'Correct on retry');
        } else if (scenario.finding === 'unintended') {
          await page.getByRole('button', { name: 'Practice again', exact: true }).click();
          for (const name of scenario.matches) await selectChoice(name, true);
          await submitPrediction('repeat', 'Correct on repeat practice');
        }
        const finalUrl = page.url();
        if (earlierTab) {
          // Replaying the first check after the retry must open that tab's older result.
          await earlierTab.getByRole('button', { name: 'Check prediction', exact: true }).click();
          await expect(earlierTab).toHaveURL(firstUrl);
          await expect(earlierTab.getByRole('heading', { name: 'Incorrect prediction' })).toBeVisible();
          await earlierTab.close();
        }
        const submitted = await read(page, savedUrl);
        expect(submitted.results).toHaveLength(finalUrl === firstUrl ? 1 : 2);
        expect(submitted.results.find((result: { id: string }) => result.id === first.id)).toEqual(first);
        await coachApp.restartApp();
        await page.reload();
        await expect(page).toHaveURL(finalUrl);
        await expect(page.getByRole('heading', { name: 'Prediction result', exact: true })).toBeVisible();
        expect(await read(page, savedUrl)).toEqual(submitted);
        await page.goto(workspaceUrl);
        await page.getByTestId('note-practice-result-' + first.id).click();
        await expect(page).toHaveURL(firstUrl);
        await expect(page.getByText(scenario.wrong.length ? 'Incorrect prediction' : 'Correct first prediction', { exact: true }).first()).toBeVisible();
        await page.getByRole('button', { name: /Open source note$/ }).click();
        await expect(page).toHaveURL(coachApp.url + '/#notes/' + note.id);
        await expect(page.getByText(scenario.finding === 'subset' ? edited : note.text, { exact: true })).toBeVisible();
        await page.getByRole('button', { name: 'Practice this note', exact: true }).click();
        await expect(page).toHaveURL(workspaceUrl);
        await page.getByTestId('note-practice-result-' + first.id).click();
        await page.getByRole('button', { name: 'Open original result', exact: true }).click();
        await expect(page).toHaveURL(originalUrl);
        expect(await read(page, api + '/exercise-results/' + original.id)).toEqual(original);
        expect(await read(page, coachApp.url + exercisePath)).toEqual(originalHistory);
        expect(await read(page, coachUrl)).toEqual(coachBefore);

        if (scenario.finding === 'subset') {
          const second = coachApp.seedSecondOwner();
          const other = await browser.newPage();
          try {
            await other.goto(coachApp.url);
            await other.getByLabel('Email', { exact: true }).fill(second.email);
            await other.getByLabel('Password', { exact: true }).fill(second.password);
            await other.getByRole('button', { name: 'Sign in', exact: true }).click();
            await expect(other.getByTestId('dashboard-coach')).toBeEnabled();
            await other.goto(finalUrl);
            await expect(other.getByRole('alert')).toBeVisible();
            await expect(other.getByText('Correct on retry', { exact: true })).toHaveCount(0);
            expect((await other.request.get(savedUrl)).status()).toBe(404);
          } finally {
            await other.close();
          }
        }
      });
    }

    test('applies a checked prediction to its Service repair and reopens the resolving check', { tag: '@restart-web' }, async ({ page, coachApp }) => {
      const { url } = coachApp;
      await createAccount(page, url);
      await openCase(page, false);
      await page.getByTestId('case-diagnosis').selectOption('selector');
      const original = await check(page, service({ tier: 'api', track: 'blue' }), 'miss');
      const originalUrl = page.url();
      const serviceUrl = url + exercisePath;
      const api = url + '/api/v1';
      const session = await read(page, api + '/auth/session');
      const headers = { Origin: url, 'X-CSRF-Token': session.csrf_token };
      async function seed(path: string, data: object) {
        const response = await page.request.post(api + path, { headers, data });
        expect(response.ok(), path).toBe(true);
        return response.json();
      }
      const question = '/exercise-results/' + original.id + '/selector-questions/missed';
      const answer = await seed(question, {});
      const note = await seed(question + '/note', { text: answer.suggested_takeaway });
      const practice = await seed('/notes/' + note.id + '/practice', {});
      const practicePath = '/note-practices/' + practice.id;
      // More than one discrepancy tests which Pod the optional action actually chooses.
      const wrong = await seed(practicePath + '/checks', {
        revision: practice.revision, selected_pod_ids: ['charts-west', 'charts-sandbox'], no_pods_match: false,
      });
      const wrongUrl = url + '/#note-practice/' + practice.id + '/result/' + wrong.results[0].id;
      const nextAction = page.getByTestId('prediction-next-action');
      const editor = page.getByRole('textbox', { name: 'YAML manifest' });

      // This unsubmitted YAML fixes the selector. It must still open as a draft.
      const newer = service({ tier: 'api' }) + '# My saved edit after the source check.\n';
      await page.getByRole('button', { name: /Back to exercise/ }).click();
      await editor.fill(newer);
      await page.getByRole('button', { name: 'Save draft', exact: true }).click();
      await expect(page.locator('#draft-status')).toHaveText('Draft saved to your account.');
      const before = await read(page, serviceUrl);
      expect(before.results).toHaveLength(1);
      await page.goto(wrongUrl);
      await expect(page.getByRole('heading', { name: 'Incorrect prediction' })).toBeVisible();
      const handoff = page.getByRole('region', { name: 'Apply this prediction to my repair' });
      await expect(handoff).toContainText('charts-sandbox');
      await expect(handoff).toContainText('analytics');
      await expect(handoff.getByRole('button')).toHaveCount(1);
      await nextAction.click();
      const focusedUrl = wrongUrl + '/pod/charts-sandbox';
      const pod = page.getByTestId('note-practice-feedback-charts-sandbox');
      await expect(page).toHaveURL(focusedUrl);
      await expect(pod).toBeFocused();
      await coachApp.restartApp();
      await page.reload();
      await expect(page).toHaveURL(focusedUrl);
      await expect(pod).toBeFocused();
      await expect(pod).toContainText('sandbox');
      await expect(pod).toContainText('analytics');
      await capture(page, 'handoff-comparison-' + device);
      await page.getByRole('button', { name: 'Retry prediction', exact: true }).click();
      const checkbox = (name: string) => page.getByRole('checkbox', { name, exact: true });
      for (const name of ['charts-west', 'charts-sandbox', 'charts-east']) {
        const saved = page.waitForResponse(r => r.url() === api + practicePath + '/draft' && r.request().method() === 'PUT');
        await checkbox(name).setChecked(name === 'charts-east');
        expect((await saved).ok()).toBe(true);
      }
      await page.getByRole('button', { name: 'Check prediction', exact: true }).click();
      await expect(page.getByRole('heading', { name: 'Correct on retry' })).toBeVisible();
      const retryUrl = page.url();
      const checked = await read(page, api + practicePath);
      expect(checked.results.map((item: { outcome: string }) => item.outcome)).toEqual(['retry', 'incorrect']);
      await nextAction.click();
      const repairUrl = retryUrl + '/repair';
      await expect(page).toHaveURL(repairUrl);
      await expect(editor).toHaveValue(newer);
      const miss = page.getByRole('region', { name: 'Original selector miss' });
      const finding = original.feedback.find((item: { id: string }) => item.id === 'selector');
      await expect(miss).toContainText(finding.message);
      await miss.getByRole('button', { name: 'Open original result', exact: true }).click();
      await expect(page).toHaveURL(originalUrl);
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'miss');
      await page.goto(repairUrl);
      await expect(miss).toContainText(finding.message);
      await expect(editor).toHaveValue(newer);
      await coachApp.restartApp();
      await page.reload();
      await expect(page).toHaveURL(repairUrl);
      await expect(editor).toHaveValue(newer);
      await expect(miss).toContainText(finding.message);
      expect(await read(page, serviceUrl)).toEqual(before);
      await capture(page, 'handoff-draft-' + device);

      // Hold a second tab's click-time read while the first tab submits the repair.
      // The delayed request still receives a real response from the local API.
      const earlierTab = await page.context().newPage();
      await earlierTab.goto(retryUrl);
      const earlierAction = earlierTab.getByTestId('prediction-next-action');
      await expect(earlierAction).toHaveText('Open current Service draft');
      const decisionUrl = api + practicePath + '/results/' + checked.results[0].id + '/handoff';
      let releaseRead!: () => void;
      const afterRepair = new Promise<void>(resolve => { releaseRead = resolve; });
      await earlierTab.route(decisionUrl, async route => {
        await afterRepair;
        await route.continue();
      }, { times: 1 });
      await Promise.all([earlierTab.waitForRequest(decisionUrl), earlierAction.click()]);
      const repaired = await check(page, newer, 'hinted_repair').finally(releaseRead);
      const resolvedUrl = page.url();
      expect(resolvedUrl).toBe(url + '/#exercise/' + exerciseId + '/' + repaired.id);
      await expect(earlierTab.getByText('Your saved Service evidence changed.', { exact: true })).toBeVisible();
      await expect(earlierTab).toHaveURL(retryUrl);
      await expect(earlierAction).toHaveText('Open resolving result');
      await earlierAction.click();
      await expect(earlierTab).toHaveURL(resolvedUrl);
      await earlierTab.close();
      // A later confirming pass cannot replace the exact check that first repaired the selector.
      await page.getByRole('button', { name: /Back to exercise/ }).click();
      const confirmation = await check(page, newer + '# Confirmed the selector.\n', 'practice_pass');
      expect(confirmation.id).not.toBe(repaired.id);
      await page.goto(retryUrl);
      await expect(nextAction).toHaveText('Open resolving result');
      await coachApp.restartApp();
      await page.reload();
      await expect(page.getByRole('heading', { name: 'Correct on retry' })).toBeVisible();
      await expect(handoff.getByRole('button')).toHaveCount(1);
      await nextAction.click();
      await expect(page).toHaveURL(resolvedUrl);
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'hinted_repair');
      expect(await read(page, api + '/exercise-results/' + repaired.id)).toEqual(repaired);
      expect(await read(page, api + '/exercise-results/' + original.id)).toEqual(original);
      expect(await read(page, api + practicePath)).toEqual(checked);
    });

    test('save to my notes reopens private evidence and recalls a matching miss', { tag: '@restart-web' }, async ({ page, browser, coachApp }) => {
      await createAccount(page, coachApp.url);
      await openCase(page, false);
      await page.getByTestId('case-diagnosis').selectOption('selector');
      const notesUrl = coachApp.url + '/api/v1/notes';
      const workspaceUrl = coachApp.url + exercisePath;
      const resultApi = coachApp.url + '/api/v1/exercise-results/';
      const myNotes = page.getByRole('button', { name: 'My notes', exact: true });
      const back = page.getByRole('button', { name: /Back to exercise/ });
      const suggestion = page.getByRole('complementary', { name: 'From your notes' });
      const original = await check(page, service({ app: 'inventory' }), 'miss');
      const originalUrl = page.url();
      const privateText = 'The inventory label also selected our worker. I should compare its labels with the API Pods.';
      const editedText = 'Before changing an inventory selector, compare the worker with both intended API Pods.';

      // Count assisted requests separately from the read-only calls made while reviewing a note.
      const assistedQuestions: string[] = [];
      page.on('request', request => {
        if (request.method() === 'POST' && /\/selector-questions\/(matched|missed|worker)$/.test(request.url())) {
          assistedQuestions.push(request.url());
        }
      });
      async function saveWorkerNote(resultId: string, text: string, expectedCount: number) {
        const questionUrl = resultApi + resultId + '/selector-questions/worker';
        const answering = page.waitForResponse(r => r.url() === questionUrl && r.request().method() === 'POST');
        await page.getByRole('button', { name: 'Why was the worker included?', exact: true }).click();
        const answer = await (await answering).json();
        expect(answer.suggested_takeaway).toContain('worker-blue');
        const takeaway = page.getByRole('textbox', { name: 'Takeaway', exact: true });
        await expect(takeaway).toHaveValue(answer.suggested_takeaway);
        await takeaway.fill(text);
        expect((await read(page, notesUrl)).notes).toHaveLength(expectedCount);
        const before = await read(page, workspaceUrl);
        const saving = page.waitForResponse(r => r.url() === questionUrl + '/note' && r.request().method() === 'POST');
        await page.getByRole('button', { name: 'Save to my notes', exact: true }).click();
        const saved = await saving;
        expect(saved.ok()).toBe(true);
        const note = await saved.json();
        expect(note).toMatchObject({ text, result_id: resultId, question: 'worker', citation: answer.citation, evidence: answer });
        await expect(page.getByText('Saved to My notes.', { exact: true })).toBeVisible();

        // Replay the exact accepted request as a network retry. It must return the same note.
        const headers = await saved.request().allHeaders();
        const retry = await page.request.post(saved.url(), {
          headers: { Origin: coachApp.url, 'X-CSRF-Token': headers['x-csrf-token'] }, data: { text },
        });
        expect(retry.ok()).toBe(true);
        expect(await retry.json()).toEqual(note);
        expect((await read(page, notesUrl)).notes).toHaveLength(expectedCount + 1);
        expect(await read(page, workspaceUrl)).toEqual(before);
        return note;
      }
      const first = await saveWorkerNote(original.id, privateText, 0);
      const assistedHistory = await read(page, workspaceUrl);
      await myNotes.click();
      await page.getByTestId('note-' + first.id).getByRole('button', { name: 'Open note' }).click();
      await expect(page.getByText(privateText, { exact: true })).toBeVisible();
      await page.getByRole('button', { name: 'Edit note', exact: true }).click();
      await page.getByRole('textbox', { name: 'Note text', exact: true }).fill(editedText);
      await page.getByRole('button', { name: 'Save changes', exact: true }).click();
      await expect(page.getByText(editedText, { exact: true })).toBeVisible();
      const noteUrl = page.url();
      expect(noteUrl).toBe(coachApp.url + '/#notes/' + first.id);
      await coachApp.restartApp();
      await page.reload();
      await expect(page).toHaveURL(noteUrl);
      await expect(page.getByRole('heading', { name: 'Saved note', exact: true })).toBeVisible();
      await expect(page.getByText(editedText, { exact: true })).toBeVisible();
      await expect(page.getByText(first.evidence.explanation, { exact: true })).toBeVisible();
      const worker = page.getByTestId('selector-pod-worker-blue');
      await expect(worker).toContainText('study');
      const appLabel = worker.getByRole('row').filter({ has: page.getByRole('rowheader', { name: 'app', exact: true }) });
      await expect(appLabel.getByRole('cell').first()).toHaveText('inventory');
      await expect(appLabel.getByRole('cell').last()).toContainText('inventory');
      const citation = page.getByTestId('note-citation');
      await expect(citation).toContainText(first.citation.passage);
      await expect(citation.getByRole('link').first()).toHaveAttribute('href', first.citation.url);
      await capture(page, 'private-note-' + device);
      await page.getByRole('button', { name: 'Open original result', exact: true }).click();
      await expect(page).toHaveURL(originalUrl);
      await expect(page.getByTestId('feedback-selector')).toContainText('worker-blue');
      expect(await read(page, resultApi + original.id)).toEqual(original);
      expect(await read(page, workspaceUrl)).toEqual(assistedHistory);
      expect(assistedQuestions).toHaveLength(1);

      const credentials = coachApp.seedSecondOwner();
      const other = await browser.newPage();
      try {
        await other.goto(coachApp.url);
        await other.getByLabel('Email', { exact: true }).fill(credentials.email);
        await other.getByLabel('Password', { exact: true }).fill(credentials.password);
        await other.getByRole('button', { name: 'Sign in', exact: true }).click();
        await other.getByRole('button', { name: 'My notes', exact: true }).click();
        await expect(other.getByText('No saved notes yet.', { exact: true })).toBeVisible();
        expect((await read(other, notesUrl)).notes).toEqual([]);
        await other.goto(noteUrl);
        await expect(other.getByRole('alert').filter({ hasText: 'This note could not be found.' })).toBeVisible();
        expect((await other.request.get(notesUrl + '/' + first.id)).status()).toBe(404);
        await expect(other.getByText(editedText, { exact: true })).toHaveCount(0);
      } finally {
        await other.close();
      }

      await back.click();
      const second = await check(page, service({ tier: 'worker' }), 'miss');
      await expect(suggestion).toContainText(editedText);
      await suggestion.getByRole('button', { name: 'Open suggested note' }).click();
      await expect(page).toHaveURL(noteUrl);
      await page.getByRole('button', { name: 'Open original result', exact: true }).click();
      await expect(page).toHaveURL(originalUrl);
      await back.click();
      await page.getByTestId('exercise-result-' + second.id).click();
      await expect(page).toHaveURL(coachApp.url + '/#exercise/' + exerciseId + '/' + second.id);
      const recentText = 'A worker-only selector can match a real Pod and still send traffic to the wrong workload.';
      const recent = await saveWorkerNote(second.id, recentText, 1);
      await back.click();
      const third = await check(page, service({ track: 'blue' }), 'miss');
      const thirdUrl = page.url();
      const match = (await read(page, resultApi + third.id + '/note-suggestion')).suggestion;
      expect(match.note.id).toBe(recent.id);
      await expect(suggestion).toContainText(match.reason);
      await expect(suggestion).toContainText(recentText);
      await suggestion.scrollIntoViewIfNeeded();
      await capture(page, 'matching-note-' + device);
      const beforeDismiss = await read(page, workspaceUrl);
      await suggestion.getByRole('button', { name: 'Dismiss suggestion' }).click();
      await expect(suggestion).toHaveCount(0);
      await expect(page).toHaveURL(thirdUrl);
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'miss');
      expect((await read(page, resultApi + third.id + '/note-suggestion')).suggestion).toBeNull();
      expect(await read(page, workspaceUrl)).toEqual(beforeDismiss);

      await myNotes.click();
      await page.getByTestId('note-' + recent.id).getByRole('button', { name: 'Open note' }).click();
      await page.getByRole('button', { name: 'Delete note', exact: true }).click();
      await page.getByRole('button', { name: 'Confirm deletion', exact: true }).click();
      await expect(page).toHaveURL(coachApp.url + '/#notes');
      await expect(page.getByTestId('note-' + recent.id)).toHaveCount(0);
      expect((await page.request.get(notesUrl + '/' + recent.id)).status()).toBe(404);
      await openCase(page, false);
      const later = await check(page, service({ app: 'inventory', tier: 'worker' }), 'miss');
      const fallback = (await read(page, resultApi + later.id + '/note-suggestion')).suggestion;
      expect(fallback.note.id).toBe(first.id);
      await expect(suggestion).toContainText(editedText);
      await expect(suggestion).not.toContainText(recentText);
      expect(await read(page, resultApi + original.id)).toEqual(original);
      await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
      await page.getByTestId('dashboard-coach').click();
      await expect(page.getByTestId('coach-action')).toHaveAttribute('data-action', 'repair');
      await expect(suggestion).toContainText(editedText);
      const activeSession = await read(page, coachApp.url + '/api/v1/coach?scope=dashboard');
      await page.getByTestId('coach-action').click();
      const working = page.getByRole('textbox', { name: 'YAML manifest' });
      await expect(working).toHaveValue(later.manifest);
      const unsaved = later.manifest + '# Work in progress.\n';
      await working.fill(unsaved);
      const activeUrl = page.url();
      await suggestion.getByRole('button', { name: 'Dismiss suggestion' }).click();
      await expect(suggestion).toHaveCount(0);
      await expect(working).toHaveValue(unsaved);
      await expect(page).toHaveURL(activeUrl);
      expect(await read(page, coachApp.url + '/api/v1/coach?scope=dashboard')).toEqual(activeSession);
      expect(assistedQuestions).toHaveLength(2);
    });

    test('distinct selector misses, one requested hint and the repaired check keep their own history', async ({ page, coachApp }) => {
      await createAccount(page, coachApp.url);
      await openCase(page, false);
      const workspaceUrl = coachApp.url + exercisePath;
      await inspect(page, 'service');
      await page.getByTestId('case-diagnosis').selectOption('selector');
      const feedback = page.getByTestId('feedback-selector');
      const none = await check(page, service({ tier: 'backend' }), 'miss');
      await expect(feedback).toContainText(/no (?:ready )?Pods|zero|0 of|selects none/i);
      await page.getByRole('button', { name: /Back to exercise/ }).click();
      const some = await check(page, service({ tier: 'api', track: 'blue' }), 'miss');
      await expect(feedback).toContainText(/only|some|subset|1 of|missing/i);
      await page.getByRole('button', { name: /Back to exercise/ }).click();
      const broad = await check(page, service({ app: 'inventory' }), 'miss');
      await expect(feedback).toContainText(/worker|unintended/i);
      expect(broad.case.hints).toEqual([]);
      await page.getByTestId('case-hint').click();
      const hint = page.getByTestId('case-shown-hint');
      await expect(hint).toContainText(/worker|unintended/i);
      const state = (await read(page, workspaceUrl)).case;
      expect(state.hints).toHaveLength(1);
      expect(state.hints[0]).toMatchObject({ result_id: broad.id });
      await capture(page, 'targeted-hint-' + device);
      // Requesting help later must leave the earlier check's frozen evidence intact.
      expect(await read(page, coachApp.url + '/api/v1/exercise-results/' + broad.id)).toEqual(broad);
      await page.getByRole('button', { name: /Back to exercise/ }).click();
      await inspect(page, 'pods');
      const repair = service({ tier: 'api', app: 'inventory' });
      await page.getByRole('textbox', { name: 'YAML manifest' }).fill(repair);
      await page.getByRole('button', { name: 'Save draft', exact: true }).click();
      await expect(page.locator('#draft-status')).toHaveText('Draft saved to your account.');
      const beforeCheck = await read(page, workspaceUrl);
      await coachApp.restart();
      await page.reload();
      expect(await read(page, workspaceUrl)).toEqual(beforeCheck);
      await expect(page.getByRole('textbox', { name: 'YAML manifest' })).toHaveValue(repair);
      await expect(page.getByTestId('case-diagnosis')).toHaveValue('selector');
      const repaired = await check(page, repair, 'hinted_repair');
      expect(repaired.case.hints).toEqual(state.hints);
      await expect(page.getByTestId('case-result-hints')).toHaveText(state.hints[0].text);
      expect(repaired.case.inspected.slice().sort()).toEqual(['pods', 'service']);
      await capture(page, 'hinted-repair-' + device);
      const finalUrl = page.url();
      await coachApp.restart();
      await page.reload();
      await expect(page).toHaveURL(finalUrl);
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'hinted_repair');
      for (const result of [none, some, broad, repaired]) {
        expect(await read(page, coachApp.url + '/api/v1/exercise-results/' + result.id)).toEqual(result);
      }
      await page.getByRole('button', { name: /Back to exercise/ }).click();
      await page.getByTestId('exercise-result-' + broad.id).click();
      await expect(page.getByTestId('case-outcome')).toHaveAttribute('data-outcome', 'miss');
      await expect(feedback).toContainText(/worker|unintended/i);
    });
  });
}
