import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';
import { checkDecisionControls, openFreshDecision } from './terraform-decision-controls';

const title = 'What does the project actually share?';
export const openFreshGovernance = (reader: Locator) => openFreshDecision(reader, title);

export async function exerciseGovernance(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshGovernance(reader);
  await expect(panel.getByText('Cedar groups two workspaces')).toHaveText(
    /one HCP Terraform project.*platform team manages the network workspace.*application team manages the kiosk workspace.*one reviewed network output.*fictional.*unscored/,
  );
  await expect(panel.locator('article h3')).toHaveText(['Locate the state', 'Share one output', 'Interpret the policy result']);
  await expect(panel.locator('figure code')).toHaveText([
    /Update the kiosk application\s+Review requested\s+Current state and previous runs/,
    /Consumer\s+Kiosk configuration\s+Needs\s+One reviewed network output/,
    /Public endpoints require approval\s+Finding\s+Endpoint lacks approval\s+Result\s+Mandatory check failed/,
  ]);
  await checkDecisionControls(page, reader, title, panel, [
    { choice: 'The kiosk workspace’s state and run history.', reason: /kiosk workspace owns the application’s execution context, state, and run history.*project groups the workspaces.*Network state and run history stay in the network workspace.*CLI workspace name selects a named state.*name alone grants no team permissions/ },
    { choice: 'The teams need an explicit way to share the output', reason: /membership alone does not authorize this read.*agree on the output to expose and authorize the kiosk to consume it.*justifies reading one value.*no reason to grant access to the entire network state or permission to apply/ },
    { choice: 'Keep the apply blocked', reason: /mandatory rule blocks this apply.*correct the configuration and submit a fresh plan.*exception only if the organization permits one.*no exception, passing rerun, or apply.*inspect the plan and verify that the application works/ },
  ], mobile, info, phase);
}
