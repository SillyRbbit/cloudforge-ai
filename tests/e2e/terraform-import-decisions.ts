import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';
import { checkDecisionControls, openFreshDecision } from './terraform-decision-controls';

const title = 'What did the import change?';
export const openFreshImport = (reader: Locator) => openFreshDecision(reader, title);

export async function exerciseImport(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshImport(reader);
  await expect(panel).toContainText('Fictional packet I1. The owner wants to keep the existing depot');
  await expect(panel).toContainText('The plan summaries and outcomes are fictional');
  await expect(panel.locator('article h3')).toHaveText(['Identify the depot', 'Review the import', 'Respond to the next plan']);
  await expect(panel.locator('figure code')).toHaveText([
    'import {\n  to = example_depot.main\n  id = "depot-47"\n}',
    /Import depot-47 at example_depot.main\s+1 to import, 0 to add, 0 to change, 0 to destroy/,
    /replacement proposed\s+Configured location differs/,
  ]);
  const decisions = [
    { choice: 'The object ID is depot-47.', reason: /id to find depot-47.*to expression names its destination address, example_depot.main.*owns the depot.*binding at another address or in another state/ },
    { choice: 'Review proposes the binding.', reason: /Review shows a proposed binding.*saves the binding in the selected state.*keeps its identity, depot-47.*terraform state list confirms the address is tracked there.*cannot establish that every configuration argument matches/ },
    { choice: 'Pause, reconcile the configured location', reason: /could destroy the depot.*Leave the replacement unapplied.*reconcile the configuration.*Review a fresh normal plan before any apply.*fresh plan’s result is unknown/ },
  ];
  await checkDecisionControls(page, reader, title, panel, decisions, mobile, info, phase);
}
