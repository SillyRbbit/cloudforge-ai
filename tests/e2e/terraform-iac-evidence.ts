import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';
import { checkDecisionControls, openFreshDecision } from './terraform-decision-controls';

const title = 'What actually changed at Cedar?';
export const openFreshIacEvidence = (reader: Locator) => openFreshDecision(reader, title, true);

export async function exerciseIacEvidence(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshIacEvidence(reader);
  await expect(panel).toContainText('All records and outcomes are fictional');
  await expect(panel.getByRole('heading')).toHaveText(['Read the commit']);
  await expect(panel.locator('figure code')).toHaveText([/lobby = \{ release = "blue" \}.*shop = \{ release = "blue" \}/s]);
  await checkDecisionControls(page, reader, title, panel, [
    { choice: 'Cedar intends both kiosks', reason: /declares release = blue for both lobby and shop.*current labels and the outcome of any apply are still unknown/ },
    { choice: 'Review changed neither kiosk', reason: /Lobby already matched.*changing only shop from green to blue.*performs no update.*last observation.*green/ },
    { choice: 'Shop is confirmed blue', reason: /readback confirms blue.*DNS error failed the overall apply.*does not automatically undo.*Read the DNS record.*recovery remains open/ },
  ], mobile, info, phase, true);
  await expect(panel.getByRole('heading')).toHaveText(['Read the commit', 'Read the plan', 'Read the partial apply']);
  const cards = panel.getByRole('article');
  await expect(cards.nth(1).locator('figure code')).toHaveText([
    /lobby\s+release = blue\s+shop\s+release = green/, /shop\s+release: green → blue\s+1 kiosk label update proposed/,
  ]);
  await expect(cards.nth(2).locator('figure code')).toHaveText([
    /shop label update\s+succeeded\s+DNS record update\s+error\s+Overall apply\s+failed/, /shop\s+release = blue/,
  ]);
}
