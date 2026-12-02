import { showCourseMenu } from './course-menu';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { expect, test } from './coach-fixture';
import { account, setupOwner } from './learner-fixture';
import { learnerDigest } from './doctor-report-fixture';
import type { CertificationCard, EnrollmentProgress } from '../../apps/web/lib/types';

for (const mobile of [false, true]) {
  test.describe(mobile ? 'mobile dashboard' : 'desktop dashboard', () => {
    test.use({ viewport: mobile ? {width: 390, height: 844} : {width: 1440, height: 900}, hasTouch: mobile, isMobile: mobile });
    test('returns to exact course work, preserves a timed draft and keeps separate results', async ({page, coachApp}) => {
      const { url, packageRegistryPath, databasePath } = coachApp;
      const python = resolve('.venv/bin/python');
      execFileSync(python, ['scripts/install-terraform-course.py', '--registry', packageRegistryPath, '--activate']);
      execFileSync(python, ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
      await setupOwner(page, url);
      const {read, save} = account(page, url);
      const home = page.getByRole('link', {name: 'CloudForge dashboard', exact: true});
      const courses = page.getByRole('region', {name: 'My courses'});
      const ongoing = page.getByRole('region', {name: 'Continue learning'});
      const topics = page.getByRole('region', {name: 'Topics to revisit'});
      const sidebarTitle = page.locator('.sidebar .course-nav-name');
      const shortcuts = page.getByRole('navigation', {name: 'Course shortcuts'});
      await expect(ongoing.getByRole('link', {name: 'Find a course'})).toBeVisible();
      await expect(topics).toHaveCount(0);
      const catalog: CertificationCard[] = (await read('/certifications')).courses;
      const tf = catalog.find(c => c.certification_id === 'terraform-associate')!;
      const ai = catalog.find(c => c.certification_id === 'ai-103')!;
      const cka = catalog.find(c => c.is_cka)!;
      await ongoing.getByRole('link').press('Enter');
      for (const course of [tf, ai]) {
        const card = page.getByRole('article', {name: course.title, exact: true});
        await card.getByRole('button', {name: 'Enroll', exact: true}).press('Enter');
        await expect(page.getByRole('heading', {name: course.title, level: 1})).toBeVisible();
        await expect(sidebarTitle).toHaveText(course.title);
        await showCourseMenu(page);
        const overview = await shortcuts.getByRole('link', {name: 'Overview', exact: true}).getAttribute('href');
        await page.getByRole('navigation', {name: 'Main navigation'}).getByRole('link').press('Enter');
        await expect(page.getByRole('heading', {name: 'CloudForge Certification Library'})).toBeVisible();
        await expect(sidebarTitle).toHaveText(course.title);
        await showCourseMenu(page);
        await expect(shortcuts.getByRole('link', {name: 'Overview', exact: true})).toHaveAttribute('href', overview!);
      }
      await home.press('Enter');
      await expect(courses.getByRole('article')).toHaveCount(3);
      await expect(sidebarTitle).toHaveText(ai.title);
      await page.reload();
      await expect(sidebarTitle).toHaveText(ai.title);
      await showCourseMenu(page);
      await expect(shortcuts.getByRole('link', {name: 'Criterion evidence'})).toBeVisible();
      if (!mobile) {
        for (const width of [1024, 768]) {
          await page.setViewportSize({ width, height: 540 });
          const sidebar = page.locator('.sidebar');
          await sidebar.hover();
          await page.mouse.wheel(0, 900);
          const evidence = shortcuts.getByRole('link', {name: 'Criterion evidence'});
          await expect(evidence).toBeInViewport({ratio: 1});
          await evidence.click();
          await expect(page.getByRole('heading', {name:'My AI-103 evidence by criterion'})).toBeVisible();
          await home.press('Enter');
          await expect(courses).toBeVisible();
        }
        await page.setViewportSize({width: 1440, height: 900});
      }
      const enrolled: CertificationCard[] = (await read('/certifications')).courses;
      const base = (cert: CertificationCard) => '/enrollments/' + enrolled.find(c => c.certification_id === cert.certification_id)!.enrollment_id;
      const tfBase = base(tf);
      const aiBase = base(ai);
      const tfCourse: EnrollmentProgress = await read(tfBase + '/progress');
      const lesson = tfCourse.lessons[0];
      const start = (path: string, id: string, key: string) => save('post', path + '/attempts', {lesson_id: id}, {'Idempotency-Key': key});
      const draft = await start(tfBase, lesson.id, 'tf-draft');
      const q = draft.questions[0];
      await save('put', tfBase + '/attempts/' + draft.id + '/responses/' + q.id, {revision: draft.revision, option_id: q.options[0].id});
      const aiLesson = (await read(aiBase + '/progress')).lessons[0];
      const original = await start(aiBase, aiLesson.id, 'ai-original');
      await save('post', aiBase + '/attempts/' + original.id + '/submit', {revision: 0});
      await page.reload();
      const aiResume = ongoing.getByRole('article', {name: ai.title});
      const tfResume = ongoing.getByRole('article', {name: tf.title});
      const before = learnerDigest(databasePath);
      await expect(tfResume.locator('time')).toHaveAttribute('datetime', draft.deadline_at);
      await tfResume.getByRole('link', {name: 'Resume practice'}).press('Enter');
      await expect(page).toHaveURL(url + '/#' + tfBase.slice(1) + '/attempts/' + draft.id);
      await expect(page.getByRole('radio', {name: q.options[0].text, exact: true})).toBeChecked();
      await home.press('Enter');
      await expect(sidebarTitle).toHaveText(tf.title);
      await showCourseMenu(page);
      await expect(shortcuts.getByRole('link', {name: 'Study record'})).toHaveAttribute('href', '#' + tfBase.slice(1) + '/completion');
      await expect(shortcuts.getByRole('link', {name: 'Criterion evidence'})).toHaveCount(0);
      for (const section of ['Lessons', 'Practice', 'History', 'Study plan']) {
        await showCourseMenu(page);
        await shortcuts.getByRole('link', {name: section, exact: true}).press('Enter');
        await expect(page.getByRole('heading', {name: section, level: 1, exact: true})).toBeVisible();
        await expect(sidebarTitle).toHaveText(tf.title);
        if (section === 'History') await expect(page.getByRole('link', {name: 'Resume practice', exact: true})).toHaveAttribute('href', '#' + tfBase.slice(1) + '/attempts/' + draft.id);
      }
      await home.press('Enter');
      await aiResume.getByRole('link', {name: 'Review result'}).press('Enter');
      const originalUrl = page.url();
      await expect(page.getByRole('heading', {name: '0 / ' + original.total, exact: true})).toBeVisible();
      await home.press('Enter');
      expect(learnerDigest(databasePath)).toEqual(before);
      const review = topics.locator(':scope > ul > li').filter({hasText: ai.title});
      await expect(review).toContainText(aiLesson.title);
      await review.getByRole('button').first().press('Enter');
      await expect(page.locator('main h1')).toHaveText(aiLesson.title);
      // The separate retry explicitly starts on the original activity.
      await showCourseMenu(page);
      await page.getByRole('navigation', {name: 'Course shortcuts'}).getByRole('link', {name: 'Overview', exact: true}).press('Enter');
      await page.getByRole('article', {name: aiLesson.title, exact: true}).getByRole('button', {name: 'Open lesson'}).press('Enter');
      await page.getByRole('button', {name: 'Start practice', exact: true}).press('Enter');
      await page.getByRole('button', {name: 'Submit practice', exact: true}).press('Enter');
      await expect(page.getByRole('heading', {name: 'Practice result'})).toBeVisible();
      const retryUrl = page.url();
      expect(retryUrl).not.toBe(originalUrl);
      await home.press('Enter');
      await expect(aiResume).toContainText('Attempt 2');
      let releaseResult!: () => void;
      const holdResult = new Promise<void>(resolve => { releaseResult = resolve; });
      await page.route(url + '/api/v1/' + new URL(retryUrl).hash.slice(1), async route => {
        await holdResult;
        await route.continue();
      }, { times: 1 });
      const studyRecord = shortcuts.getByRole('link', {name: 'Study record', exact: true});
      try {
        await aiResume.getByRole('link', {name: 'Review result'}).press('Enter');
        await expect(page).toHaveURL(retryUrl);
        await expect(page.getByText('Opening saved practice…')).toBeVisible();
        await showCourseMenu(page);
        await studyRecord.focus();
        releaseResult();
        await expect(page.getByRole('navigation', {name: 'Recommended next activity'}).getByRole('link')).toBeVisible();
        await expect(studyRecord).toBeFocused();
        await page.keyboard.press('Enter');
      } finally {
        releaseResult();
      }
      await expect(page).toHaveURL(url + '/#' + aiBase.slice(1) + '/completion');
      await page.locator('main a').filter({hasText: 'Submitted'}).and(page.locator('[href="' + new URL(originalUrl).hash + '"]')).press('Enter');
      await expect(page).toHaveURL(originalUrl);
      await expect(page.getByRole('heading', {name: '0 / ' + original.total, exact: true})).toBeVisible();
      await home.press('Enter');
      await courses.getByRole('article').filter({hasText: cka.title}).getByRole('link', {name: 'Open course'}).press('Enter');
      const ckaMenu = page.getByRole('navigation', {name:'CKA navigation'});
      const labels = ['CKA course', 'Lessons', 'Practice', 'History', 'Objective map', 'Study plan', 'My notes'];
      await showCourseMenu(page);
      await expect(ckaMenu.getByRole('link')).toHaveText(labels);
      await expect(ckaMenu.getByRole('link', {name:'CKA course', exact:true})).toHaveAttribute('aria-current', 'location');
      await ckaMenu.getByRole('link', {name:'Objective map'}).press('Enter');
      await expect(page.getByRole('heading', {name: 'CKA objective coverage', exact: true})).toBeVisible();
      await showCourseMenu(page);
      await expect(ckaMenu.getByRole('button')).toHaveText(labels);
      await page.getByRole('button', {name: 'Objective map', exact: true}).press('Enter');
      const exactCkaUrl = page.url();
      const title = await page.getByRole('heading', {level: 1}).innerText();
      await home.press('Enter');
      await expect(ongoing.getByRole('link', {name: 'Return to ' + title, exact: true})).toBeVisible();
      await expect(sidebarTitle).toHaveText(cka.title);
      await showCourseMenu(page);
      await expect(page.getByRole('navigation', {name: 'CKA navigation'})).toBeVisible();
      await page.reload();
      await ongoing.getByRole('link', {name: 'Return to ' + title, exact: true}).press('Enter');
      await expect(page).toHaveURL(exactCkaUrl);
      await expect(page.getByRole('heading', { name: title, level: 1, exact: true })).toBeVisible();
      await home.press('Enter');
      await tfResume.getByRole('link', {name: 'Resume practice'}).press('Enter');
      await expect(page.locator('time')).toHaveAttribute('datetime', draft.deadline_at);
      await expect(page.getByRole('radio', {name: q.options[0].text, exact: true})).toBeChecked();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    });
  });
}
