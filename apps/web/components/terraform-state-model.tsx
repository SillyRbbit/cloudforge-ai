import capture from "../lib/terraform-state-model.json";
import { TerraformDecisionExercise } from "./terraform-decision-exercise";

const configuration = `variable "label" {
  type    = string
  default = "blue"
}

resource "terraform_data" "release" {
  input            = var.label
  triggers_replace = var.generation
}`;

const title = "What does Terraform know about this instance?";
const decisions = [
  {
    title: "Before apply",
    context: "This fresh local directory has no saved instance. The fixture uses its defaults, including generation 1.",
    excerpts: [
      { label: "Lifecycle configuration · selected declarations", code: configuration },
      { label: "terraform show -json review.tfplan · selected fields", code: JSON.stringify(capture.plan, null, 2) },
    ],
    question: "Which facts can you report from this saved plan?",
    choices: [
      "Terraform proposes creating terraform_data.release with input blue. Its ID and output are pending.",
      "The address is the generated ID, and the planned input proves the stored output is blue.",
      "Terraform must wait for an ID before it can choose a resource action.",
    ],
    reason: "The configuration supplies the address and the input, and the empty state has no binding there. Terraform can therefore plan a create. The true markers in after_unknown mean the generated ID and the resource’s output will be known after apply.",
  },
  {
    title: "After the local apply",
    excerpts: [
      { label: "terraform apply -no-color review.tfplan · completion and root output", code: capture.applySummary + "\n" + capture.rootOutput },
      { label: "terraform state list · after apply", code: capture.stateList },
    ],
    question: "Which record connects the address to this particular instance, and which gives you its stored label?",
    choices: [
      "The state list supplies the instance ID, and the reviewed plan confirms its stored label.",
      "Detailed state records the instance ID at that address. The root output reports the stored label.",
      "The blue root output identifies the instance, so it can also serve as its state binding.",
    ],
    observation: "terraform state show -no-color terraform_data.release · excerpt\n" + capture.stateShow,
    reason: "The list gives the tracked address. The detailed state entry at that address holds the generated ID, elided here. The root output label reads terraform_data.release.output and reports blue. This built-in resource stores lifecycle data locally.",
  },
  {
    title: "A missing state file",
    excerpts: [{ label: "Separate fictional case · a cloud service", code: "Configuration    In Git\nWorkspace state  File missing\nService readback None recorded" }],
    question: "What does the missing file establish, and what should happen before another apply?",
    choices: [
      "The missing file confirms the service was deleted. Apply the configuration to recreate it.",
      "Git contains the desired configuration, so applying it will recover the original binding.",
      "The saved binding is unavailable. Pause writes and verify the workspace, backup and service.",
    ],
    reason: "Losing the state file removes access to its saved binding. Losing that file does not delete the remote object. Its current condition is unknown. Pause writes, verify the selected workspace and any trusted backup, and obtain an authorized service observation before choosing a recovery action. The case ends before recovery.",
  },
];

export function TerraformStateModel() {
  return <TerraformDecisionExercise title={title} predictions={decisions} sequential>
    Read two local lifecycle lab records captured with Terraform CLI {capture.terraformVersion}, then a separate fictional service case.
    Choose a prediction and open Show reasoning to continue. Your predictions are unscored.
  </TerraformDecisionExercise>;
}
