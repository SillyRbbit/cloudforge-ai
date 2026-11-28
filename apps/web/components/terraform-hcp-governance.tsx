import { TerraformDecisionExercise } from "./terraform-decision-exercise";

const decisions = [
  {
    title: "Locate the state",
    excerpts: [{ label: "Change request", code: "Proposed change   Update the kiosk application\nReview requested  Current state and previous runs" }],
    question: "Which record should the reviewer open?",
    choices: [
      "The kiosk workspace’s state and run history.",
      "A combined state and run history for the project.",
      "The network workspace’s state and run history because the kiosk uses a network output.",
    ],
    reason: "The kiosk workspace owns the application’s execution context, state, and run history. The project groups the workspaces. Network state and run history stay in the network workspace. A Terraform CLI workspace name selects a named state for a working configuration and backend. That name alone grants no team permissions.",
  },
  {
    title: "Share one output",
    excerpts: [{ label: "Kiosk input request", code: "Consumer   Kiosk configuration\nNeeds      One reviewed network output" }],
    question: "What access follows from sharing a project?",
    choices: [
      "Project membership lets the application team read every value in network state.",
      "The teams need an explicit way to share the output and permission for the kiosk to read it.",
      "The application team needs permission to apply network changes before the kiosk can use the output.",
    ],
    reason: "Project membership alone does not authorize this read. The teams must agree on the output to expose and authorize the kiosk to consume it. This request justifies reading one value. It gives no reason to grant access to the entire network state or permission to apply network changes.",
  },
  {
    title: "Interpret the policy result",
    excerpts: [{ label: "Kiosk run record", code: "Rule      Public endpoints require approval\nFinding   Endpoint lacks approval\nResult    Mandatory check failed" }],
    question: "What does this record allow the reviewer to authorize?",
    choices: [
      "Approve the apply and obtain endpoint approval afterward.",
      "Treat the mandatory finding as a warning because the application team manages the kiosk.",
      "Keep the apply blocked and request a correction or an exception through a permitted process.",
    ],
    reason: "The failed mandatory rule blocks this apply. The operator can correct the configuration and submit a fresh plan, or seek an exception only if the organization permits one. The record ends at the failure. It shows no exception, passing rerun, or apply. Even if a later check passes, the reviewer still needs to inspect the plan and verify that the application works as intended.",
  },
];

export function TerraformHcpGovernance() {
  return <TerraformDecisionExercise title="What does the project actually share?" predictions={decisions}>
    Cedar groups two workspaces in one HCP Terraform project. The platform team manages the network workspace.
    The application team manages the kiosk workspace. The teams exchange one reviewed network output.
    All records and outcomes below are fictional. Your choices are unscored.
  </TerraformDecisionExercise>;
}
