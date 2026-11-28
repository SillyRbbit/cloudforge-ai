import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';
import { checkDecisionControls, openFreshDecision } from './terraform-decision-controls';

const title = 'Which condition stops the plan?';
export const openFreshConditions = (reader: Locator) => openFreshDecision(reader, title);

export async function exerciseConditionOutcomes(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshConditions(reader);
  await expect(panel).toContainText('Each case starts from empty local state');
  await expect(panel).toContainText('stores it as input = var.replicas');
  await expect(panel.locator('figure code')).toHaveText([
    /variable "replicas"\s*\{\s*type = number\s*validation \{\s*condition\s*= var.replicas >= 1 && var.replicas <= 3/,
    /resource "terraform_data" "release"\s*\{\s*input = var.replicas\s*lifecycle \{\s*precondition \{\s*condition\s*= var.replicas >= 1 && var.replicas <= 3/,
    /check "replica_advice"\s*\{\s*assert \{\s*condition\s*= var.replicas >= 1 && var.replicas <= 3/,
  ]);
  const observations = panel.locator('details pre');
  await expect(observations).toHaveCount(3);
  for (const observation of await observations.all()) await expect(observation).toBeHidden();
  await checkDecisionControls(page, reader, title, panel, [
    { choice: 'Planning stops at the range validation', reason: /4 satisfies the number type.*upper bound of 3.*input contract/ },
    { choice: 'No. The precondition fails', reason: /known during planning.*precondition on terraform_data.release.*prerequisite/ },
    { choice: 'Terraform warns and saves', reason: /advisory budget.*one create with input 4.*ended before apply/ },
  ], mobile, info, phase);
  await expect(observations).toHaveText([
    'Error: Invalid value for variable\nUse one through three replicas.\nPlan exit status: 1',
    'Error: Resource precondition failed\nThis release requires one through three replicas.\nPlan exit status: 1',
    'Warning: Check block assertion failed\nReview the replica budget.\nPlan exit status: 0\n\nSaved plan · selected fields\nterraform_data.release\nactions: ["create"]\nafter.input: 4',
  ]);
}
