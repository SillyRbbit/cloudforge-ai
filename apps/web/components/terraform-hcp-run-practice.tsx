import { TerraformDecisionExercise } from "./terraform-decision-exercise";

const decisions = [
  {
    title: "Read the preview",
    excerpts: [{ label: "Pull request record", code: "Trigger   Pull request opened\nRun type  Speculative plan" }],
    question: "What can the reviewer record about deployment?",
    choices: [
      "The reviewer can describe the proposed changes. Deployment is still unconfirmed.",
      "The workspace deployed the changes when it produced the plan.",
      "The workspace can apply this preview once the pull request is approved.",
    ],
    reason: "The speculative plan previews the changes Terraform proposes for the supplied configuration. HCP Terraform cannot apply this plan. The pull request record contains no deployment.",
  },
  {
    title: "Review the branch run",
    excerpts: [{ label: "Branch run record", code: "Trigger   Approved change merged to the configured branch\nRun type  Separate run eligible for apply" }],
    question: "Before authorizing an apply, what should the reviewer check?",
    choices: [
      "Confirm that the pull request was approved and use its preview as the final plan.",
      "Match the run to the intended source and inputs, then inspect its plan and required controls.",
      "Confirm that the workspace started the branch run and record the deployment as complete.",
    ],
    reason: "Match this run’s exact commit and working directory to the packet settings. Verify the workspace inputs, inspect this run’s plan, and check the results of its required controls. Pull request approval allowed the source change to merge. Applying the plan requires separate authorization under the workspace rules. The apply outcome is still open at this step.",
  },
  {
    title: "Diagnose the failure",
    excerpts: [{ label: "Authentication evidence", code: "Remote run   Provider authentication failed\nLaptop       HCP API access succeeded with the operator’s token" }],
    question: "Where does the credential need attention, and what would justify proceeding?",
    choices: [
      "Renew the laptop’s HCP API token and use a successful sign-in as evidence of repair.",
      "Retry the same run because the operator already has access to the workspace.",
      "Verify the provider credential in the remote execution environment, then review a fresh run.",
    ],
    reason: "The laptop token grants the operator access to HCP. The provider running in the remote workspace needs credentials for the target account. The proposed repair is to configure and verify the approved provider credential path in the remote workspace environment, then review a fresh run. H1 ends at the authentication failure. It records neither a verified repair nor a successful apply.",
  },
];

export function TerraformHcpRunPractice() {
  return <TerraformDecisionExercise title="Can this HCP run apply?" predictions={decisions}>
    Packet H1 follows a workspace with remote execution. Its repository is <code>cedar/iac</code>, its configured
    branch is <code>main</code>, and its working directory is <code>environments/dev</code>. Follow commit <code>c17</code> through
    the three decisions. All run records and outcomes are fictional. Your predictions are unscored.
  </TerraformDecisionExercise>;
}
