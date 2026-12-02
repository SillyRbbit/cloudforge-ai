import { holdAnimationFrames } from './animation-frame';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { expect, test } from './coach-fixture';
import { setupOwner, account } from './learner-fixture';
import { learnerDigest } from './doctor-report-fixture';
import type { EnrollmentAttempt, EnrollmentProgress, CertificationCard } from '../../apps/web/lib/types';

// Select fixture answers outside the browser. The running API scores each submitted form.
function fixtureSelections(databasePath: string, attemptId: string): Record<string, string> {
  const script = `
import json, sqlite3, sys
from pathlib import Path
with sqlite3.connect(Path(sys.argv[1]).as_uri() + "?mode=ro", uri=True) as db:
    snapshot, = db.execute("select snapshot from attempts where id = ?", (sys.argv[2],)).fetchone()
answers = {}
for index, question in enumerate(json.loads(snapshot)):
    options = [option["id"] for option in question["options"]]
    answers[question["id"]] = next(option for option in options if (option == question["correct_option_id"]) == (index == 0))
print(json.dumps(answers))
`;
  return JSON.parse(execFileSync(resolve('.venv/bin/python'), ['-c', script, databasePath, attemptId], { encoding: 'utf8' }));
}

for (const width of [1440, 320, 390]) {
  test.describe('missed-question review at ' + width, () => {
    test.use({ viewport: { width, height: width === 320 ? 568 : 844 }, isMobile: width < 400, hasTouch: width < 400 });
    test('returns to the exact saved question and starts a separate check in each course', async ({ page, coachApp }, info) => {
      const { url, packageRegistryPath, databasePath } = coachApp;
      const python = resolve('.venv/bin/python');
      execFileSync(python, ['scripts/install-terraform-course.py', '--registry', packageRegistryPath, '--activate']);
      execFileSync(python, ['scripts/install-ai103-pilot.py', '--registry', packageRegistryPath, '--revision', '3']);
      await setupOwner(page, url);
      const { read, save } = account(page, url);
      const cards: CertificationCard[] = (await read('/certifications')).courses;
      for (const [courseId, lesson] of [
        ['terraform-associate', 'values-references'], ['terraform-associate', 'check-iac'],
        ['cka', 'cka-service-selectors'], ['ai-103', 'check-plan'],
      ]) {
        const card = cards.find(c => c.certification_id === courseId)!;
        const id = card.enrollment_id ?? (await save('post', '/enrollments', {
          vendor_id: card.vendor_id, certification_id: courseId,
          exam_version: card.exam_version, package_revision: card.package_revision, generation: card.generation
        })).enrollment_id;
        card.enrollment_id = id;
        const base = '/enrollments/' + id;
        const progress: EnrollmentProgress = await read(base + '/progress');
        const start = (key: string, lessonId: string) => save('post', base + '/attempts', { lesson_id: lessonId }, { 'Idempotency-Key': key });
        const attempt: EnrollmentAttempt = await start('review-source-' + lesson, lesson);
        const choices = fixtureSelections(databasePath, attempt.id);
        let revision = attempt.revision;
        for (const question of attempt.questions) {
          const stored = await save('put', base + '/attempts/' + attempt.id + '/responses/' + question.id,
            { revision, option_id: choices[question.id] });
          revision = stored.revision;
        }
        const closed: EnrollmentAttempt = await save('post', base + '/attempts/' + attempt.id + '/submit', { revision });
        const missed = closed.questions.filter(q => closed.review!.some(r => r.item_id === q.id && !r.correct)).at(-1)!;
        expect(missed).toBeTruthy();
        if (lesson === 'values-references') expect([closed.score, closed.total]).toEqual([1, 6]);
        const other = progress.lessons.find(l => l.question_count && l.id !== lesson && l.id !== 'check-iac')!;
        const draft: EnrollmentAttempt = await start('review-draft-' + other.id, other.id);
        const draftItem = draft.questions[0];
        const draftPath = base + '/attempts/' + draft.id;
        const savedDraft = await save('put', draftPath + '/responses/' + draftItem.id, { revision: draft.revision, option_id: draftItem.options[0].id });
        await page.goto(url + '/#dashboard');
        await page.reload();
        const topics = page.getByRole('region', { name: 'Topics to revisit' });
        await topics.locator('a').and(page.locator('[href*="' + attempt.id + '"]')).press('Enter');
        const question = card.is_cka ? page.getByTestId('saved-question-' + missed.id) : page.getByRole('group', { name: missed.prompt, exact: true });
        await expect(question).toBeVisible();
        const original = page.url();
        const before = learnerDigest(databasePath);
        if (width < 400) {
          const toggle = page.getByRole('button', { name: /Course menu$/ });
          const shortcuts = page.getByRole('navigation', { name: card.is_cka ? 'CKA navigation' : 'Course shortcuts' });
          await expect(toggle).toHaveAttribute('aria-expanded', 'false');
          await expect(shortcuts).toBeHidden();
          await page.evaluate(() => window.scrollTo(0, 0));
          await expect(page.getByRole('heading', { level: 1 })).toBeInViewport();
          await page.screenshot({ path: info.outputPath(lesson + '-compact.png') });
          await toggle.tap();
          await expect(shortcuts.locator('button, a')).toHaveCount(courseId === 'terraform-associate' ? 6 : 7);
          await expect(shortcuts.locator('[aria-current]')).toHaveCount(1);
          await page.keyboard.press('Tab');
          await expect(shortcuts.locator('button, a').first()).toBeFocused();
          await page.keyboard.press('Escape');
          await expect(toggle).toBeFocused();
          await expect(shortcuts).toBeHidden();
          await expect(page).toHaveURL(original);
        }
        if (card.is_cka) await page.getByRole('button', { name: 'Missed answers', exact: true }).press('Enter');
        const reviewLink = question.getByRole('link', { name: /^Review / }).first();
        const ordinal = closed.questions.indexOf(missed) + 1;
        const returnLink = page.getByRole('link', { name: 'Return to question ' + ordinal + ' in saved result', exact: true });
        await reviewLink.press('Enter');
        await expect(returnLink).toBeVisible();
        await page.reload();
        await expect(returnLink).toBeVisible();
        await page.screenshot({ path: info.outputPath(lesson + '-lesson.png') });
        await page.getByRole('link', {name: 'Finish review and return to question ' + ordinal, exact: true}).press('Enter');
        await expect(page).toHaveURL(original);
        await expect(question).toBeFocused();
        await expect(question).toBeInViewport();
        if (card.is_cka) await expect(page.getByRole('button', { name: 'Missed answers', exact: true })).toHaveAttribute('aria-pressed', 'true');
        await reviewLink.press('Enter');
        await expect(returnLink).toBeVisible();
        await page.goBack();
        await expect(page).toHaveURL(original);
        await expect(question).toBeFocused();
        await page.screenshot({ path: info.outputPath(lesson + '-returned.png') });
        expect(learnerDigest(databasePath)).toEqual(before);
        const retryEntry = page.getByRole('link', { name: card.is_cka ? 'Open practice for this lesson' : 'Review or retry this activity', exact: true });
        await retryEntry.press('Enter');
        const started = page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname.endsWith('/attempts'));
        await page.getByRole('button', { name: /^(Start practice|New practice)$/ }).press('Enter');
        const retry: EnrollmentAttempt = await (await started).json();
        expect(retry.id).not.toBe(attempt.id);
        expect(retry.lesson_id).toBe(lesson);
        const feedback = closed.review!.find(r => r.item_id === missed.id)!;
        if (!('correct_option_id' in feedback)) throw new Error('Expected a single-choice fixture');
        const correction = missed.options.find(o => o.id === feedback.correct_option_id)!.text;
        const retryQuestion = retry.questions.find(q => q.prompt === missed.prompt)!;
        if (card.is_cka) {
          await expect(page).toHaveURL(u => u.hash.endsWith('/' + retry.id));
          const number = retry.questions.indexOf(retryQuestion) + 1;
          const releaseFocusFrame = await holdAnimationFrames(page, new URL(page.url()).hash);
          await page.getByRole('button', { name: 'Go to question ' + number + ', unanswered', exact: true }).press('Enter');
          const answer = page.getByRole('radio', { name: correction, exact: true });
          await answer.focus();
          await releaseFocusFrame();
          await expect(answer).toBeFocused();
          const saved = page.waitForResponse(r => r.request().method() === 'PUT' && r.url().includes('/responses/'));
          await page.keyboard.press('Space');
          expect((await saved).ok()).toBe(true);
          if (number !== retry.total) await page.getByRole('button', { name: 'Go to question ' + retry.total + ', unanswered', exact: true }).press('Enter');
          await page.getByRole('button', { name: 'Submit answers', exact: true }).press('Enter');
        } else {
          await page.getByRole('group', { name: retryQuestion.prompt, exact: true }).getByRole('radio', { name: correction, exact: true }).press('Space');
          await page.getByRole('button', { name: 'Submit practice', exact: true }).press('Enter');
        }
        await expect(page.getByRole('heading', { level: 1, name: /Practice results?/ })).toBeVisible();
        const graded: EnrollmentAttempt = await read(base + '/attempts/' + retry.id);
        expect(graded.review!.find(r => r.item_id === retryQuestion.id)?.correct).toBe(true);
        if (lesson === 'values-references') {
          await page.getByRole('link', { name: 'CloudForge dashboard' }).press('Enter');
          const earlier = topics.locator('details').filter({has:page.locator('a[href*="' + attempt.id + '"]')});
          await earlier.locator('summary').press('Enter');
          await earlier.getByRole('link', {name:'Attempt 1 · 1 / 6'}).press('Enter');
          await expect(page).toHaveURL(original);
          await expect(page.getByRole('heading', { name: 'Practice result', exact: true })).toBeFocused();
        } else {
          await page.goto(original);
        }
        await expect(question).toBeVisible();
        const { server_now: _closedClock, ...originalEvidence } = closed;
        const { server_now: _draftClock, ...draftEvidence } = savedDraft;
        expect(await read(base + '/attempts/' + attempt.id)).toMatchObject(originalEvidence);
        expect(await read(draftPath)).toMatchObject(draftEvidence);
      }
    });
  });
}
