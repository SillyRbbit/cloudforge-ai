import { TerraformDecisionExercise } from "./terraform-decision-exercise";

const decisions = [
  {
    title: "Who holds the lock?",
    excerpts: [{ label: "Fictional lock report", code: "Run A   Applying to shared state\nRun B   Waiting for the state lock\nHolder  Run A" }],
    question: "Run B needs to update the same state. What should its operator do next?",
    choices: [
      "Find Run A, confirm it is active, and coordinate with its operator or wait.",
      "Release Run A’s lock so Run B can finish first.",
      "Let Run B write with locking disabled while Run A finishes.",
    ],
    reason: "The holder in Run B’s report identifies Run A. Check that run and contact its operator. Run A is still applying when this packet ends. Bypassing its lock could let both runs write from different views of the same state and overwrite each other’s updates.",
  },
  {
    title: "What did reconfiguration establish?",
    excerpts: [
      { label: "Fictional migration packet · source", code: "Local terraform.tfstate\nexample_depot.main → depot-47" },
      { label: "Intended S3 destination", code: 'bucket = "cedar-state-example"\nkey    = "training/dev/terraform.tfstate"\nregion = "us-east-1"' },
      { label: "Operator’s record", code: "terraform init -reconfigure\nInitialization succeeded." },
    ],
    question: "What can the owner conclude from successful initialization?",
    choices: [
      "The depot binding was copied to the S3 object.",
      "Terraform accepted the S3 configuration. The destination contents are still unknown.",
      "The S3 state is empty and the local state has been deleted.",
    ],
    reason: "The -reconfigure option tells Terraform to use the new backend settings. Initialization can succeed without copying the old local state. The packet has supplied neither a migration record nor a readback from that S3 key.",
  },
  {
    title: "When can the owner accept the migration?",
    excerpts: [{ label: "Fictional migration packet · acceptance request", code: "Retain every address and its existing object binding.\nSource of record: the verified local backup\nDestination readback: pending" }],
    question: "Which evidence would justify accepting the move?",
    choices: [
      "A successful migration command recorded in the operator’s log.",
      "A destination resource count equal to the source count.",
      "A readback from the intended destination matching every address and bound object in the verified source.",
    ],
    reason: "First verify the local backup, confirm the source and exact destination, and coordinate a pause with all writers. Starting with the verified local state as the migration source, the authorized operator can use terraform init -migrate-state to attempt the move. Fictional readback from cedar-state-example, key training/dev/terraform.tfstate in us-east-1: example_depot.main → depot-47. This matches the sole binding in the backup. A successful command alone gives no comparison, and an equal count could hide a different address or object.",
  },
];

export function TerraformBackendLocking() {
  return <TerraformDecisionExercise title="Who holds the lock, and where is the state?" predictions={decisions}>
    Read two independent fictional packets. The first follows a shared lock. The next two decisions follow a local
    state file intended for S3. All command records and outcomes are fictional. Your choices are unscored.
  </TerraformDecisionExercise>;
}
