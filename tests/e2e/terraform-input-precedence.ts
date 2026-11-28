import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';
import { checkDecisionControls, openFreshDecision } from './terraform-decision-controls';

const title = 'Which label reaches the resource?';
export const openFreshPrecedence = (reader: Locator) => openFreshDecision(reader, title);

export async function exercisePrecedence(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshPrecedence(reader);
  const setup = panel.getByText('Each supplied plan starts', { exact: false });
  await expect(setup.locator('code')).toHaveText([
    'label', '"blue"', 'TF_VAR_label=blue', 'terraform.tfvars', 'label = "green"',
    'release.tfvars', 'label = "gold"', 'terraform_data.release', 'input = var.label',
  ]);
  await expect(setup).toContainText('saved Terraform 1.6.6 plans show the input values');
  await expect(panel.locator('figure code')).toHaveText([
    'terraform plan', 'terraform plan -var-file=release.tfvars',
    "terraform plan -var-file=release.tfvars -var='label=blue'",
    "terraform plan -var='label=blue' -var-file=release.tfvars",
  ]);
  await checkDecisionControls(page, reader, title, panel, [
    { choice: '"green" from terraform.tfvars', reason: /input = "green".*automatically loads terraform.tfvars.*takes precedence over TF_VAR_label.*release.tfvars does not trigger automatic loading/ },
    { choice: '"gold" from release.tfvars', reason: /input = "gold".*selects release.tfvars explicitly.*overrides the automatically loaded file.*var.label.*resource’s input/ },
    { choice: 'A uses "blue" from -var. B uses "gold" from release.tfvars.', reason: /Plan A shows input = "blue".*Plan B shows input = "gold".*A ends with -var,.*B ends with -var-file,.*matches the default and environment.*assignment order identifies its source/ },
  ], mobile, info, phase);
}
