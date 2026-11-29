import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';
import { checkDecisionControls, openFreshDecision } from './terraform-decision-controls';

const title = 'Can this HCP run apply?';
export const openFreshHcpRun = (reader: Locator) => openFreshDecision(reader, title);

export async function exerciseHcpRun(page: Page, reader: Locator, mobile: boolean, info: TestInfo, phase: string) {
  const panel = await openFreshHcpRun(reader);
  const packet = panel.getByText('Packet H1 follows', { exact: false });
  await expect(packet).toContainText('remote execution');
  await expect(packet.locator('code')).toHaveText(['cedar/iac', 'main', 'environments/dev', 'c17']);
  await expect(packet).toContainText('All run records and outcomes are fictional');
  await expect(panel.locator('article h3')).toHaveText(['Read the preview', 'Review the branch run', 'Diagnose the failure']);
  await expect(panel.locator('figure code')).toHaveText([
    /Pull request opened\s+Run type\s+Speculative plan/,
    /Approved change merged to the configured branch\s+Run type\s+Separate run eligible for apply/,
    /Remote run\s+Provider authentication failed\s+Laptop\s+HCP API access succeeded/,
  ]);
  await checkDecisionControls(page, reader, title, panel, [
    { choice: 'The reviewer can describe the proposed changes', reason: /previews the changes.*supplied configuration.*cannot apply this plan.*no deployment/ },
    { choice: 'Match the run to the intended source', reason: /exact commit and working directory.*workspace inputs.*this run’s plan.*required controls.*separate authorization.*outcome is still open/ },
    { choice: 'Verify the provider credential in the remote execution environment', reason: /laptop token grants the operator access to HCP.*provider running in the remote workspace.*target account.*configure and verify the approved provider credential path.*review a fresh run.*ends at the authentication failure.*neither a verified repair nor a successful apply/ },
  ], mobile, info, phase);
}
