import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';
import { checkDecisionControls, openFreshDecision } from './terraform-decision-controls';

const title = 'What does Terraform know about this instance?';
export const openFreshStateModel = (reader: Locator) => openFreshDecision(reader, title, true);

export async function exerciseStateModel(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshStateModel(reader);
  await expect(panel).toContainText('captured with Terraform CLI 1.6.6');
  await expect(panel.getByRole('heading')).toHaveText(['Before apply']);
  const figures = panel.locator('figure code');
  await expect(figures.first()).toHaveText(/variable "label".*default = "blue".*resource "terraform_data" "release".*input\s+= var.label/s);
  expect(JSON.parse(await figures.nth(1).innerText())).toEqual({
    address: 'terraform_data.release',
    change: { actions: ['create'], after: { input: 'blue' }, after_unknown: { id: true, output: true } },
  });

  await checkDecisionControls(page, reader, title, panel, [
    { choice: 'Terraform proposes creating terraform_data.release', reason: /empty state has no binding.*plan a create.*after_unknown.*ID and the resource’s output will be known after apply/ },
    { choice: 'Detailed state records the instance ID', reason: /list gives the tracked address.*detailed state entry.*generated ID.*root output label.*reports blue.*locally/ },
    { choice: 'The saved binding is unavailable', reason: /does not delete the remote object.*current condition is unknown.*Pause writes.*workspace and any trusted backup.*authorized service observation.*ends before recovery/ },
  ], mobile, info, phase, true);
  const cards = panel.getByRole('article');
  await expect(cards.nth(1).locator('figure code')).toHaveText([
    'Apply complete! Resources: 1 added, 0 changed, 0 destroyed.\nlabel = "blue"', 'terraform_data.release',
  ]);
  await expect(cards.nth(1).locator('details pre')).toHaveText(/state show -no-color terraform_data.release.*# terraform_data.release:.*id\s+= "\[ID elided\]"/s);
  await expect(cards.nth(2).getByText('Separate fictional case · a cloud service')).toBeVisible();
  await expect(cards.nth(2).locator('figure code')).toHaveText(/In Git.*File missing.*None recorded/s);
}
