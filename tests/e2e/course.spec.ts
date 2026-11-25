import { devices, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { test, expect } from './coach-fixture';

// The Playwright process reads the private answer bank solely to exercise a full pass.
// Learners receive shuffled choices and opaque IDs through the normal API.
type BankItem = { prompt: string; options: string[]; answer: number };
const finals: { forms: Record<string, BankItem[]> } = JSON.parse(
  readFileSync('services/api/cloudforge/course_finals/cka-final-v1.json', 'utf8'));
const lessonPack = () => JSON.parse(readFileSync('services/api/cloudforge/content_packs/cka-starter-v4.json', 'utf8'));

function policy(workload: string, role: string, port: number, broad = false) {
  return JSON.stringify({apiVersion: 'networking.k8s.io/v1', kind: 'NetworkPolicy',
    metadata: {name: 'ingress', namespace: 'study'},
    spec: {podSelector: {matchLabels: {app: workload}}, policyTypes: ['Ingress'], ingress: [
      {...(broad ? {} : {from: [{podSelector: {matchLabels: {role}}}]}), ports: [{protocol: 'TCP', port}]},
    ]}});
}
function manifests(form: string, broad: boolean) {
  const [work, secret, key, variable, role, port] = form === 'harbor'
    ? ['ledger', 'harbor-pass', 'ledger-token', 'LEDGER_TOKEN', 'auditor', 8443] as const
    : ['relay', 'transit-key', 'relay-token', 'RELAY_TOKEN', 'dispatcher', 9443] as const;
  const metadata = {name: work, namespace: 'study'};
  const labels = {app: work};
  const deployment = {apiVersion: 'apps/v1', kind: 'Deployment', metadata, spec: {selector: {matchLabels: labels},
    template: {metadata: {labels}, spec: {containers: [{name: work, image: 'registry.k8s.io/pause:3.10',
      env: [{name: variable, valueFrom: {secretKeyRef: {name: secret, key}}}]}]}}}};
  const config = {apiVersion: 'v1', kind: 'Secret', type: 'Opaque', metadata: {...metadata, name: secret},
    stringData: {[key]: 'cloudforge-demo-only'}};
  return {deployment: [deployment, config].map(doc => JSON.stringify(doc)).join('\n---\n'),
    policy: policy(work, role, port, broad)};
}

function checkedResponse(page: Page, suffix: string, method: string) {
  return page.waitForResponse(res => res.url().endsWith(suffix) && res.request().method() === method)
    .then(async res => { expect(res.ok(), await res.text()).toBe(true); return res.json(); });
}

for (const mobile of [false, true]) {
  test.describe(mobile ? 'mobile CKA course' : 'desktop CKA course', () => {
    test.use(mobile ? {isMobile:true, hasTouch:true, userAgent:devices['Pixel 7'].userAgent, viewport:{width:390,height:844}}
      : {viewport: {width: 1440, height: 900}});
    test('trains a private owner through lesson, repair, final retry and restart', {tag: '@restart-web'}, async ({page, coachApp}) => {
      test.setTimeout(120_000);
      const {url} = coachApp;
      const button = (name: string) => page.getByRole('button', {name, exact: true});
      const read = async (path: string) => {
        const res = await page.request.get(url + '/api/v1' + path);
        expect(res.ok(), path).toBe(true);
        return res.json();
      };
      const login = async () => {
        await page.getByLabel('Email', {exact: true}).fill('course@example.test');
        await page.getByLabel('Password', {exact: true}).fill('Private-course-fixture-only!');
        await button('Sign in').click();
        await expect(button('Open CKA course')).toBeEnabled();
      };
      const openCourse = async () => {
        await page.goto(url + '/#course');
        await expect(page.getByRole('heading', {name: 'Course syllabus'})).toBeVisible();
      };
      const finalPath = '/course/finals';
      await page.goto(url);
      await page.getByLabel('Display name', {exact: true}).fill('Course learner');
      await page.getByLabel('Email', {exact: true}).fill('course@example.test');
      await page.getByLabel('Password', {exact: true}).fill('Private-course-fixture-only!');
      await button('Create account').click();
      await button('Sign out').click();
      await login();
      await button('Open CKA course').click();
      const start = await read('/course');
      expect(start.domains).toHaveLength(5);
      expect(start.lessons).toHaveLength(24);
      await button('Start course').click();
      const firstId = start.resume.lesson_id;
      await expect(page).toHaveURL(new RegExp(firstId));
      const lessonUrl = page.url();
      await openCourse();
      await button('Resume course').click();
      await expect(page).toHaveURL(lessonUrl);
      await button('Mark lesson complete').click();
      await expect(button('Mark lesson incomplete')).toBeEnabled();
      await button('Open practice').click();
      const begin = checkedResponse(page, '/attempts', 'POST');
      await button('Start practice').click();
      const quiz = await begin;
      const items: BankItem[] = lessonPack().questions;
      for (const [idx, question] of quiz.questions.entries()) {
        const key = items.find(item => item.prompt === question.prompt)!;
        await button(`Go to question ${idx+1}, unanswered`).click();
        const stored = checkedResponse(page, '/responses/' + question.id, 'PUT');
        await page.getByRole('radio', {name: key.options[key.answer], exact: true}).check();
        await stored;
      }
      const submitted = checkedResponse(page, '/submit', 'POST');
      await button('Submit answers').click();
      expect((await submitted).score).toBe(5);
      await openCourse();
      await button('Restrict ingress to the API Pods').click();
      const editor = page.getByRole('textbox', {name: 'YAML manifest', exact: true});
      await editor.fill(policy('api','client',8080,true));
      const missResponse = checkedResponse(page, '/check', 'POST');
      await button('Check manifest').click();
      const miss = await missResponse;
      expect(miss.score).toBe(4);
      await button('Show me one connection my policy gets wrong').click();
      await button('Open current NetworkPolicy draft').click();
      await editor.fill(policy('api','client',8080));
      await button('Save draft').click();
      await button('Does my draft fix this connection?').click();
      await expect(page.getByTestId('preview-decision')).toHaveText('Deny');
      const repaired = checkedResponse(page, '/check', 'POST');
      await button('Check full manifest').click();
      expect((await repaired).score).toBe(5);
      await openCourse();
      await expect(page.getByText('Assisted repairs', {exact:true}).locator('..')).toContainText('1');
      const create = checkedResponse(page, finalPath, 'POST');
      await button('Start final assessment').click();
      let attempt = await create;
      const seenPrompts = attempt.questions.map((q: BankItem) => q.prompt);
      const resultIds: string[] = [];
      for (const passing of [false,true]) {
        expect(attempt.fresh).toBe(true);
        expect(attempt.review).toBeNull();
        for (const question of attempt.questions) {
          expect(Object.keys(question).sort()).toEqual(['id', 'objective_id', 'options', 'prompt', 'selected_option_id']);
          for (const option of question.options) expect(Object.keys(option).sort()).toEqual(['id', 'text']);
        }
        if (passing) expect(attempt.questions.some((q: BankItem) => seenPrompts.includes(q.prompt))).toBe(false);
        for (const q of finals.forms[attempt.form_id]) {
          const group = page.getByRole('group').filter({has: page.locator('legend', {hasText: q.prompt})});
          const saved = checkedResponse(page, finalPath+'/'+attempt.id+'/draft','PUT');
          await group.getByRole('radio',{name:q.options[q.answer],exact:true}).check();
          await saved;
        }
        const drafts = manifests(attempt.form_id, !passing);
        await page.locator('#final-task-deployment').fill(drafts.deployment);
        await page.locator('#final-task-policy').fill(drafts.policy);
        const stored = checkedResponse(page, finalPath+'/'+attempt.id+'/draft','PUT');
        await button('Save practical drafts').click();
        await stored;
        await openCourse();
        await button('Resume course').click();
        await expect(page.locator('#final-task-policy')).toHaveValue(drafts.policy);
        const grade = checkedResponse(page, finalPath+'/'+attempt.id+'/submit','POST');
        await button('Submit final assessment').click();
        const result = await grade;
        expect(result.score).toBe(10);
        expect(result.capstone_passed).toBe(passing);
        expect(result.passed).toBe(passing);
        await expect(page.getByRole('heading',{name:'Final assessment result'})).toBeVisible();
        expect(result.revisit_objective_ids).toEqual(passing ? [] : ['networking-02']);
        resultIds.push(result.id);
        if (!passing) {
          const retry=checkedResponse(page,finalPath,'POST');
          await button('Retry assessment').click();
          attempt=await retry;
        }
      }
      // The account can pass its final before studying the remaining lessons.
      expect((await read('/course')).completed).toBe(false);
      const session = await read('/auth/session');
      for (const lesson of start.lessons.filter((row: {id:string})=>row.id!==firstId)) {
        const complete = await page.request.put(url+'/api/v1/lessons/'+lesson.id+'/completion',{
          headers:{Origin:url,'X-CSRF-Token':session.csrf_token},data:{completed:true}});
        expect(complete.ok()).toBe(true);
      }
      const finalBefore = await read(finalPath+'/'+attempt.id);
      const courseBefore = await read('/course');
      expect(courseBefore.completed).toBe(true);
      await coachApp.restartApp();
      await openCourse();
      await expect(page.getByRole('heading',{name:'Course complete',exact:true})).toBeVisible();
      await page.getByTestId('course-result-'+attempt.id).click();
      await expect(page.getByRole('heading',{name:'Final assessment result'})).toBeVisible();
      expect(await read(finalPath+'/'+attempt.id)).toEqual(finalBefore);
      expect((await read(finalPath+'/'+resultIds[0])).passed).toBe(false);
      expect((await read('/exercise-results/'+miss.id)).score).toBe(4);
      expect(await read('/course')).toEqual(courseBefore);
      await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
      await page.screenshot({path:'work/course-verification/final-'+(mobile?'mobile':'desktop')+'.png'});
    });
  });
}
