import { expect, type Page, type TestInfo } from '@playwright/test';
import { learnerDigest } from './doctor-report-fixture';
import { exercisePlanComparison, openFreshComparison } from './terraform-plan-comparison';
import { exerciseGovernance, openFreshGovernance } from './terraform-hcp-governance';
import { exerciseModuleTrace, openFreshTrace } from './terraform-module-trace';
import { exerciseSensitiveDisplay, openFreshDisplay } from './terraform-sensitive-display';
import { exercisePrecedence, openFreshPrecedence } from './terraform-input-precedence';
import { exerciseCleanup, openFreshCleanup } from './terraform-apply-cleanup';
import { exerciseConditionOutcomes, openFreshConditions } from './terraform-condition-outcomes';
import { exerciseDrift, openFreshDrift } from './terraform-drift-decisions';
import { exerciseProviderSelection, openFreshProviderSelection } from './terraform-provider-selection';
import { exerciseStateModel, openFreshStateModel } from './terraform-state-model';
import { exerciseIacEvidence, openFreshIacEvidence } from './terraform-iac-evidence';
import { exerciseHcpRun, openFreshHcpRun } from './terraform-hcp-run-practice';
import { exerciseBackendLocking, openFreshBackendLocking } from './terraform-backend-locking';
import { exerciseImport, openFreshImport } from './terraform-import-decisions';

export const lessonExercises = [
  { id: 'state-model', lesson: 'Keep intent, bindings and observations separate', action: 'What does Terraform know about this instance?',
    exercise: exerciseStateModel, reopen: openFreshStateModel },
  { id: 'iac-foundations', lesson: 'Describe the system before changing it', action: 'What actually changed at Cedar?',
    exercise: exerciseIacEvidence, reopen: openFreshIacEvidence },
  { id: 'hcp-runs', lesson: 'Trace a controlled HCP Terraform run', action: 'Can this HCP run apply?',
    exercise: exerciseHcpRun, reopen: openFreshHcpRun },
  { id: 'backend-locking', lesson: 'Choose state storage and protect concurrent work', action: 'Who holds the lock, and where is the state?',
    exercise: exerciseBackendLocking, reopen: openFreshBackendLocking },
  { id: 'import-diagnose', lesson: 'Adopt existing objects and inspect a failure', action: 'What did the import change?',
    exercise: exerciseImport, reopen: openFreshImport },
  { id: 'provider-boundaries', lesson: 'Select providers and their configurations', action: 'Which provider will Terraform use?',
    exercise: exerciseProviderSelection, reopen: openFreshProviderSelection },
  { id: 'expressions-conditions', lesson: 'Build dependencies and useful validation', action: 'Which condition stops the plan?',
    exercise: exerciseConditionOutcomes, reopen: openFreshConditions },
  { id: 'drift-decisions', lesson: 'Reconcile drift without discarding ownership', action: 'What will the next plan propose?',
    exercise: exerciseDrift, reopen: openFreshDrift },
  { id: 'values-references', lesson: 'Pass typed values and query existing objects', action: 'Which label reaches the resource?',
    exercise: exercisePrecedence, reopen: openFreshPrecedence },
  { id: 'review-workflow', lesson: 'Initialize, validate and review a plan', action: 'Compare Terraform plans',
    exercise: exercisePlanComparison, reopen: openFreshComparison },
  { id: 'apply-cleanup', lesson: 'Apply deliberately and verify cleanup', action: 'Which plan actually ran?',
    exercise: exerciseCleanup, reopen: openFreshCleanup },
  { id: 'hcp-governance', lesson: 'Organize workspaces and govern changes', action: 'What does the project actually share?',
    exercise: exerciseGovernance, reopen: openFreshGovernance },
  { id: 'module-interfaces', lesson: 'Compose modules through explicit interfaces', action: 'Trace a Terraform module',
    exercise: exerciseModuleTrace, reopen: openFreshTrace },
  { id: 'sensitive-data', lesson: 'Protect secrets beyond terminal redaction', action: 'Where does the sensitive value go?',
    exercise: exerciseSensitiveDisplay, reopen: openFreshDisplay },
];

export async function exerciseSyllabus(page: Page, database: string, mobile: boolean, info: TestInfo, writes: readonly string[]) {
  const reader = page.getByRole('main');
  const navigation = page.getByRole('link', { name: 'Course overview', exact: true });
  const exerciseButtons = lessonExercises.map(({ action }) => reader.getByRole('button', { name: action, exact: true }))
    .reduce((all, button) => all.or(button));
  for (const entry of lessonExercises) {
    await reader.getByRole('article', { name: entry.lesson, exact: true }).getByRole('button', { name: 'Open lesson' }).click();
    await expect(page).toHaveURL(new RegExp('/lessons/' + entry.id + '$'));
    const trigger = reader.getByRole('button', { name: entry.action, exact: true });
    const study = reader.getByRole('button', { name: 'Mark as studied' });
    await expect(trigger).toHaveAttribute('aria-expanded', 'false');
    await expect(exerciseButtons).toHaveCount(1);
    const blocks = [reader.getByText('Sources and revisions', { exact: true }), trigger, study];
    let bottom = -Infinity;
    for (const block of blocks) {
      const box = await block.boundingBox();
      expect(box!.y).toBeGreaterThanOrEqual(bottom - 1);
      bottom = box!.y + box!.height;
    }
    // Opening a syllabus item explicitly saves position. Snapshot after that write.
    const before = learnerDigest(database);
    const writeCount = writes.length;
    await entry.exercise(page, reader, mobile, info, 'lesson-' + entry.id);
    await expect(study).toBeVisible();
    expect(learnerDigest(database)).toEqual(before);
    expect(writes.slice(writeCount)).toEqual([]);

    // Each helper leaves a prediction in place. Continue and return through
    // browser history in the same document, then inspect the fresh exercise.
    const documentStart = await page.evaluate(() => performance.timeOrigin);
    const original = page.url();
    const next = reader.getByRole('button', { name: /^Continue to / });
    const nextTitle = (await next.innerText()).replace(/^Continue to /, '');
    await next.click();
    await expect(reader.getByRole('heading', { level: 1, name: nextTitle, exact: true })).toBeVisible();
    await page.goBack();
    await expect(page).toHaveURL(original);
    await entry.reopen(reader);
    expect(await page.evaluate(() => performance.timeOrigin)).toBe(documentStart);
    await navigation.click();
  }
  for (const title of ['State management · Domain check', 'Integrated capstone · Review Cedar release C17']) {
    await reader.getByRole('article', { name: title, exact: true }).getByRole('button', { name: /^Open / }).click();
    await expect(reader.getByRole('heading', { name: title, exact: true })).toBeVisible();
    await expect(reader.getByRole('button', { name: 'Start practice', exact: true })).toBeVisible();
    await expect(exerciseButtons).toHaveCount(0);
    await navigation.click();
  }
}
