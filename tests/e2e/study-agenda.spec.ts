import { execFileSync } from 'node:child_process';
import { devices, type Page } from '@playwright/test';
import type { CertificationCard, CertificationCatalog, CriterionPracticeView, EnrollmentProgress, StudyPlan } from '../../apps/web/lib/types';
import { expect, test } from './coach-fixture';
import { learnerState } from './learner-database';
import { account, seedPolicyRepair, setupOwner } from './learner-fixture';

const agendaPath = '/#study-agenda';
const dayFrom = (date: string, offset: number) =>
  new Date(Date.parse(date + 'T12:00:00Z') + offset * 86_400_000).toISOString().slice(0, 10);

function courseLink(page: Page, group: string, title: string) {
  return page.getByRole('region', { name: group, exact: true })
    .getByRole('link', { name: title, exact: true });
}

async function enrollCourse(save: ReturnType<typeof account>['save'], card: CertificationCard) {
  const { vendor_id, certification_id, exam_version, package_revision, generation } = card;
  const { enrollment_id } = await save('post', '/enrollments',
    { vendor_id, certification_id, exam_version, package_revision, generation });
  return '/enrollments/' + enrollment_id;
}

for (const mobile of [false, true]) {
  test.describe(mobile ? 'emulated Pixel 7 study agenda' : 'desktop study agenda', () => {
    test.use({ timezoneId: 'America/Los_Angeles',
      ...(mobile ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: devices['Pixel 7'].userAgent }
        : { viewport: { width: 1440, height: 900 } }) });

    test('opens exact saved activities across three courses and preserves learner state', async ({ page, coachApp }) => {
      const { url, databasePath, packageRegistryPath } = coachApp;
      const { read, save } = account(page, url);
      const today = new Date().toISOString().slice(0, 10);
      const tomorrow = dayFrom(today, 1);
      const upcoming = dayFrom(today, 2);
      // UTC has advanced a day, while the learner's local calendar still says today.
      await page.clock.setFixedTime(new Date(tomorrow + 'T00:30:00Z'));
      execFileSync('.venv/bin/python', ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
      execFileSync('.venv/bin/python', ['scripts/install-terraform-course.py', '--registry', packageRegistryPath, '--activate']);
      await setupOwner(page, url);

      const { courses }: CertificationCatalog = await read('/certifications');
      const ai = await enrollCourse(save, courses.find(course => course.certification_id === 'ai-103')!);
      const terraform = await enrollCourse(save, courses.find(course => course.certification_id === 'terraform-associate')!);
      const aiProgress: EnrollmentProgress = await read(ai + '/progress');
      const terraformProgress: EnrollmentProgress = await read(terraform + '/progress');
      const aiLesson = aiProgress.lessons.find(lesson => lesson.id === 'group-02')!;
      const terraformLesson = terraformProgress.lessons.find(lesson => lesson.id === 'iac-foundations')!;
      const completedLesson = terraformProgress.lessons.find(lesson => lesson.id !== terraformLesson.id && !lesson.practice_only)!;
      await save('put', ai + '/study-plan', { lesson_id: aiLesson.id, scheduled_date: today, revision: 0 });
      const terraformPlan = await save('put', terraform + '/study-plan', {
        lesson_id: terraformLesson.id, scheduled_date: upcoming, revision: 0,
      });
      await save('put', terraform + '/study-plan', {
        lesson_id: completedLesson.id, scheduled_date: today, revision: terraformPlan.revision,
      });
      await save('put', terraform + '/lessons/' + completedLesson.id + '/completion', { completed: true });

      const { plan }: { plan: StudyPlan } = await save('put', '/study-plan', {
        start_date: today, weekly_minutes: 600, revision: null,
      });
      const [ckaLesson, skipped] = plan.entries;
      expect(ckaLesson.scheduled_date).toBe(today);
      const { plan: edited } = await save('patch', '/study-plan/entries/' + skipped.id, {
        revision: plan.revision, skipped: true,
      });
      const quiz = await save('post', '/attempts', { lesson_id: ckaLesson.lesson_id }, { 'Idempotency-Key': crypto.randomUUID() });
      const result = await save('post', '/attempts/' + quiz.id + '/submit', {});
      const { plan: withReview }: { plan: StudyPlan } = await save('post', '/study-plan/reviews', {
        revision: edited.revision, attempt_id: result.id, scheduled_date: today,
      });
      const review = withReview.entries.find(entry => entry.source_attempt_id === result.id)!;

      const { offer } = await seedPolicyRepair(page, url, false);
      const followup = await save('post', '/coach/followups/' + offer.id, {
        revision: offer.revision, scheduled_date: upcoming, command: 'accept',
      });
      const { session: ckaCoach } = await save('post', '/coach/start', { scope: 'dashboard' });
      const proposal = await read('/coach/blocks/proposal?session_id=' + ckaCoach.id);
      expect(proposal.suggested_date, proposal.date_reason).toBeTruthy();
      const plannedCka = await save('post', '/coach/blocks', {
        session_id: proposal.session_id, decision_key: proposal.decision_key, scheduled_date: proposal.suggested_date,
      });

      const coach = await read(ai + '/coach');
      const budget = await save('post', ai + '/coach', {
        decision_key: coach.decision_key, session_revision: coach.session_revision, command: 'budget', weekly_minutes: 120,
      });
      const bookingDate = Object.keys(budget.dates)[0];
      expect(bookingDate).toBeTruthy();
      const booked = await save('post', ai + '/coach', {
        decision_key: budget.decision_key, session_revision: budget.session_revision, command: 'plan', scheduled_date: bookingDate,
      });
      const plannedAi = booked.blocks[0];
      const vision = await save('post', ai + '/attempts', { lesson_id: 'check-vision' }, { 'Idempotency-Key': crypto.randomUUID() });
      const visionPath = ai + '/attempts/' + vision.id;
      const visionResult = await save('post', visionPath + '/submit', { revision: vision.revision });
      const visionQuestion = visionResult.questions.find((question: { item_id: string }) => question.item_id === 'check-vision-q01');
      const criterionPath = visionPath + '/findings/' + visionQuestion.id + '/criterion-practice';
      const immediate: CriterionPracticeView = await save('post', criterionPath, { command: 'start', revision: 0 });
      const option = immediate.item?.options.find(option => option.text === '(30, 40, 150, 160)');
      expect(option).toBeTruthy();
      const checked = await save('post', criterionPath, { command: 'check', answer: option!.id, revision: immediate.revision });
      await save('post', criterionPath, { command: 'accept', revision: checked.revision, scheduled_date: upcoming });
      const criterionHref = '/#' + criterionPath.slice(1) + '/delayed';

      const active = await save('post', ai + '/attempts', { lesson_id: 'check-plan' }, { 'Idempotency-Key': crypto.randomUUID() });
      const activePath = ai + '/attempts/' + active.id;
      const question = active.questions[0];
      const savedDraft = await save('put', activePath + '/responses/' + question.id, {
        option_id: question.options[0].id, revision: active.revision,
      });
      const aiCoach = await read(ai + '/coach');
      const activeCoach = await save('post', ai + '/coach', {
        decision_key: aiCoach.decision_key, session_revision: aiCoach.session_revision, command: 'start',
      });
      expect(activeCoach.active.href).toBe('#' + activePath.slice(1));

      const requests: string[] = [];
      page.on('request', req => {
        const path = new URL(req.url()).pathname;
        if (path.startsWith('/api/')) requests.push(req.method() + ' ' + path);
      });
      const before = learnerState(databasePath);
      await page.getByRole('link', { name: 'Study agenda', exact: true }).click();
      await expect(page).toHaveURL(url + agendaPath);
      await expect(page.getByRole('heading', { name: 'Study agenda', exact: true })).toBeFocused();
      const ckaHref = '/#lesson/' + ckaLesson.lesson_id;
      const reviewHref = '/#history/' + result.id + '/' + result.lesson_id;
      const aiHref = '/#' + ai.slice(1) + '/lessons/' + aiLesson.id;
      const terraformHref = '/#' + terraform.slice(1) + '/lessons/' + terraformLesson.id;
      await expect(courseLink(page, 'Due today', ckaLesson.title)).toHaveAttribute('href', ckaHref);
      await expect(courseLink(page, 'Due today', review.title)).toHaveAttribute('href', reviewHref);
      await expect(courseLink(page, 'Due today', aiLesson.title)).toHaveAttribute('href', aiHref);
      await expect(courseLink(page, 'Upcoming', terraformLesson.title)).toHaveAttribute('href', terraformHref);
      await expect(courseLink(page, 'Upcoming', 'Recheck the criterion I missed')).toHaveAttribute('href', criterionHref);
      await expect(courseLink(page, 'Upcoming', 'Delayed NetworkPolicy review')).toHaveAttribute('href', '/#coach-review/' + followup.id);
      await expect(page.locator('a[href="/#coach-block/' + plannedCka.id + '"]')).toBeVisible();
      await expect(page.locator('a[href="/' + plannedAi.activity.href + '"]')).toBeVisible();
      await expect(page.getByRole('link', { name: skipped.title, exact: true })).toHaveCount(0);
      await expect(page.getByRole('link', { name: completedLesson.title, exact: true })).toHaveCount(0);
      const futureDates = await page.getByRole('region', { name: 'Upcoming' }).locator('time')
        .evaluateAll(elements => elements.map(element => element.getAttribute('datetime')));
      expect(futureDates).toEqual([...futureDates].sort());
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      expect(requests).not.toContain('GET /api/v1/progress');
      expect(learnerState(databasePath)).toBe(before);

      await courseLink(page, 'Due today', review.title).click();
      await expect(page).toHaveURL(url + reviewHref);
      await expect(page.getByRole('heading', { name: 'Saved practice result' })).toBeVisible();
      await expect(page.getByTestId('archived-attempt-' + result.id)).toBeVisible();
      await page.goBack();
      await courseLink(page, 'Due today', aiLesson.title).click();
      await expect(page).toHaveURL(url + aiHref);
      await expect(page.getByRole('heading', { name: aiLesson.title, exact: true })).toBeVisible();
      await page.getByRole('link', { name: 'Study agenda', exact: true }).click();
      await courseLink(page, 'Upcoming', 'Recheck the criterion I missed').click();
      await expect(page).toHaveURL(url + criterionHref);
      await expect(page.getByRole('region', { name: 'Delayed criterion review', exact: true })).toBeVisible();
      expect((await read(criterionPath + '?phase=delayed')).item).toBeNull();
      await page.getByRole('link', { name: 'Study agenda', exact: true }).click();
      await courseLink(page, 'Upcoming', terraformLesson.title).click();
      await expect(page).toHaveURL(url + terraformHref);
      await expect(page.getByRole('heading', { name: terraformLesson.title, exact: true })).toBeVisible();

      await page.getByRole('link', { name: 'Study agenda', exact: true }).click();
      await expect(courseLink(page, 'Due today', aiLesson.title)).toBeVisible();
      await page.clock.setFixedTime(new Date(dayFrom(today, 2) + 'T00:30:00Z'));
      await page.evaluate(() => window.dispatchEvent(new Event('focus')));
      await expect(courseLink(page, 'Overdue', aiLesson.title)).toBeVisible();
      const draft = await read(activePath);
      expect(draft).toMatchObject({
        id: active.id, deadline_at: active.deadline_at, status: 'in_progress', revision: savedDraft.revision,
      });
      expect(draft.questions[0].selected_option_id).toBe(question.options[0].id);
      expect(requests.filter(request => !request.startsWith('GET '))).toEqual([]);
      expect(learnerState(databasePath)).toBe(before);
    });
  });
}

test('shows an empty agenda and can recover a failed course read', async ({ page, coachApp }) => {
  const { url, databasePath } = coachApp;
  await setupOwner(page, url);
  const before = learnerState(databasePath);
  await page.route('**/api/v1/coach/blocks', route => route.fulfill({ status: 503 }), { times: 1 });
  await page.goto(url + agendaPath);
  const alert = page.getByRole('main').getByRole('alert');
  await expect(alert).toHaveText('Could not load saved activities for CKA. Refresh the agenda to try again.');
  await page.getByRole('button', { name: 'Refresh agenda' }).click();
  await expect(alert).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Due today' })).toContainText('No saved activities due today.');
  await expect(page.getByRole('region', { name: 'Upcoming' })).toContainText('No upcoming saved activities.');
  expect(learnerState(databasePath)).toBe(before);
});
