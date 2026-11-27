import {devices, type Page} from '@playwright/test';
import {expect, test} from './coach-fixture';
import {account, seedPolicyRepair, setupOwner} from './learner-fixture';
import {fixtureSql, learnerState} from './learner-database';
import {rehearseRollout} from './live-lab-operator';

const collection = '/live-lab/runs';
const button = (page: Page, name: string) => page.getByRole('button', {name, exact:true});
const savedRecord = (page: Page) => page.getByRole('article', {name:'Saved lab record'});

function existingWork(database: string) {
  return fixtureSql(database, [
    'db.execute("PRAGMA query_only=ON")',
    'tables=["coach_sessions","followup_reviews","exercise_results","exercise_drafts"]',
    'print(json.dumps([db.execute("SELECT * FROM "+table+" ORDER BY rowid").fetchall() for table in tables]))',
  ].join('\n'));
}

for (const mobile of [false, true]) {
  test.describe((mobile ? 'emulated Pixel 7' : 'desktop') + ' guided Deployment rollout', () => {
    test.use(mobile
      ? {viewport:{width:390,height:844},isMobile:true,hasTouch:true,userAgent:devices['Pixel 7'].userAgent}
      : {viewport:{width:1440,height:900}});
    test('inspects the stall, retries a failed recovery, and reopens the exact records after restart',
      {tag:'@restart-web'}, async ({page,browser,coachApp},testInfo) => {
        test.setTimeout(120000);
        const {url,databasePath} = coachApp;
        const {read,save} = account(page,url);
        await setupOwner(page,url);
        const other = coachApp.seedSecondOwner();
        const {offer} = await seedPolicyRepair(page,url,true);
        await save('post','/coach/followups/'+offer.id,
          {command:'accept',scheduled_date:offer.suggested_date,revision:offer.revision});
        await save('post','/coach/start',{scope:'networking-02'});
        const before = existingWork(databasePath);

        await page.goto(url+'/#lesson/cka-deployments');
        await button(page,'Open Deployment rollout lab').click();
        await expect(page.getByRole('heading',{name:'Roll out and roll back a Deployment'})).toBeVisible();
        expect((await read(collection+'?lab_type=workloads-01')).runs).toEqual([]);
        await page.goto(url+'/#objectives');
        await button(page,'Open Deployment rollout lab').click();
        await button(page,'Start live lab').click();
        await expect(page).toHaveURL(/#rollout-lab\/[a-f0-9-]{36}$/);
        const bookmark = page.url();
        const id = bookmark.split('/').at(-1)!;
        const path = collection+'/'+id;
        expect(await read(path)).toMatchObject({next_stage:'preflight',events:[],fixture_revision:1});

        rehearseRollout(databasePath,id,['preflight','deploy','baseline','fault']);
        await button(page,'Refresh observations').click();
        await expect(page.getByRole('radio',{name:'Roll back to the previous revision'})).toBeVisible();
        const stalled = await read(path);
        const {fields} = stalled.events.find((event:{stage:string}) => event.stage==='fault');
        expect(fields).toMatchObject({available_condition:'True',progressing_condition:'False',available_old_replicas:2,new_ready_replicas:0,progressing_reason:'ProgressDeadlineExceeded'});
        const inspection = page.getByRole('region',{name:'Stalled revision evidence'});
        for (const [title,value] of [['Deployment conditions',fields.progressing_reason],['ReplicaSets',fields.original_replicaset_uid],
          ['Pod readiness',fields.new_unready_pods[0]],['Rollout history',String(fields.revision)]]) {
          const section = inspection.locator('details').filter({has:page.locator('summary',{hasText:title})});
          await section.locator('summary').click();
          await expect(section).toContainText(value);
        }
        await expect(page.getByRole('region',{name:'Required rollout observations'})).toContainText('Synthetic test evidence');
        await button(page,'Show one hint').click();
        await expect(page.getByText(/Hint used ·/)).toBeVisible();
        await page.getByRole('radio',{name:'Roll back to the previous revision'}).check();
        await button(page,'Save recovery action').click();
        await expect.poll(async () => (await read(path)).next_stage).toBe('repair');

        rehearseRollout(databasePath,id,['repair','failed_recovery']);
        await button(page,'Refresh observations').click();
        const interrupted = await read(path);
        const failed = interrupted.events.at(-1);
        expect(failed).toMatchObject({stage:'recovery',status:'blocked'});
        await button(page,'Open observation '+interrupted.events.length).click();
        await expect(page).toHaveURL(bookmark+'/'+failed.id);
        await coachApp.restartApp();
        await page.reload();
        await expect(savedRecord(page)).toContainText('Blocked check');
        expect(await read(path)).toEqual(interrupted);
        await page.goto(bookmark);
        await expect(button(page,'Refresh observations')).toBeVisible();
        rehearseRollout(databasePath,id,['recovery','cleanup']);
        await button(page,'Refresh observations').click();
        const finished = await read(path);
        expect(finished).toMatchObject({status:'rehearsed',evidence_origin:'synthetic'});
        expect(finished.events.filter((event:{stage:string})=>event.stage==='hint')).toHaveLength(1);
        const clean = finished.events.at(-1);
        expect(clean).toMatchObject({stage:'cleanup',fields:{owned_objects_remaining:0,namespace_retained:true}});
        expect(existingWork(databasePath)).toEqual(before);
        const frozen = learnerState(databasePath);
        await button(page,'Open observation '+finished.events.length).click();
        await expect(page).toHaveURL(bookmark+'/'+clean.id);
        await coachApp.restartApp();
        await page.reload();
        await expect(savedRecord(page)).toBeVisible();
        expect(await read(path)).toEqual(finished);
        await page.goto(bookmark+'/'+failed.id);
        await expect(savedRecord(page)).toContainText('Blocked check');
        expect(learnerState(databasePath)).toBe(frozen);
        await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
        await page.screenshot({path:testInfo.outputPath('rollout-recovery-record.png')});

        const foreignContext = await browser.newContext();
        try {
          const foreign = await foreignContext.newPage();
          await foreign.goto(url);
          await foreign.getByLabel('Email',{exact:true}).fill(other.email);
          await foreign.getByLabel('Password',{exact:true}).fill(other.password);
          await button(foreign,'Sign in').click();
          await expect(foreign.getByTestId('dashboard-coach')).toBeVisible();
          expect((await foreign.request.get(url+'/api/v1'+path)).status()).toBe(404);
          expect((await account(foreign,url).read(collection+'?lab_type=workloads-01')).runs).toEqual([]);
        } finally {await foreignContext.close();}
      });
  });
}
