import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';
import { checkDecisionControls, openFreshDecision } from './terraform-decision-controls';

const title = 'Who holds the lock, and where is the state?';
export const openFreshBackendLocking = (reader: Locator) => openFreshDecision(reader, title);

export async function exerciseBackendLocking(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshBackendLocking(reader);
  await expect(panel).toContainText('two independent fictional packets');
  await expect(panel).toContainText('All command records and outcomes are fictional');
  await expect(panel.locator('figure code')).toHaveText([
    /Run A\s+Applying to shared state.*Holder\s+Run A/s,
    /Local terraform.tfstate\s+example_depot.main → depot-47/,
    /bucket = "cedar-state-example".*key\s+= "training\/dev\/terraform.tfstate".*region = "us-east-1"/s,
    /terraform init -reconfigure\s+Initialization succeeded/,
    /verified local backup\s+Destination readback: pending/,
  ]);
  await expect(panel.getByText(/Fictional readback from cedar-state-example/)).toBeHidden();
  const decisions = [
    { choice: 'Find Run A', reason: /holder in Run B’s report identifies Run A.*contact its operator.*still applying.*both runs write.*overwrite/ },
    { choice: 'Terraform accepted the S3 configuration', reason: /new backend settings.*without copying the old local state.*neither a migration record nor a readback/ },
    { choice: 'A readback from the intended destination', reason: /verify the local backup.*exact destination.*pause with all writers.*verified local state as the migration source.*authorized operator.*terraform init -migrate-state.*Fictional readback from cedar-state-example, key training\/dev\/terraform.tfstate in us-east-1: example_depot.main → depot-47.*equal count could hide a different address or object/ },
  ];
  await checkDecisionControls(page, reader, title, panel, decisions, mobile, info, phase);
}
