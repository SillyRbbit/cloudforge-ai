import capture from "../lib/terraform-input-precedence.json";
import { TerraformDecisionExercise } from "./terraform-decision-exercise";

const { automatic, explicitFile, valueLast, fileLast } = capture.plans;
const decisions = [
  {
    title: "Plan without variable flags",
    excerpts: [{ label: "Local command", code: automatic.command }],
    question: "Which input does Terraform plan, and which source supplies it?",
    choices: [
      '"green" from terraform.tfvars',
      '"gold" from release.tfvars',
      '"blue" from TF_VAR_label',
    ],
    reason: `The saved plan shows input = "${automatic.input}". Terraform automatically loads terraform.tfvars for the root module. Its assignment takes precedence over TF_VAR_label. The name release.tfvars does not trigger automatic loading, so placing that file beside the configuration leaves it unused here.`,
  },
  {
    title: "Select a variable file",
    excerpts: [{ label: "Local command", code: explicitFile.command }],
    question: "Which value reaches the resource input, and where does it come from?",
    choices: [
      '"green" from terraform.tfvars',
      '"gold" from release.tfvars',
      '"blue" from the variable default',
    ],
    reason: `The saved plan shows input = "${explicitFile.input}". The -var-file flag selects release.tfvars explicitly. Its label assignment overrides the automatically loaded file, so var.label carries that string into the resource’s input expression.`,
  },
  {
    title: "Reverse the two flags",
    excerpts: [{ label: "Command A", code: valueLast.command }, { label: "Command B", code: fileLast.command }],
    question: "Which input and source win in A and in B?",
    choices: [
      'A and B both use "blue" from -var.',
      'A uses "blue" from TF_VAR_label. B uses "gold" from release.tfvars.',
      'A uses "blue" from -var. B uses "gold" from release.tfvars.',
    ],
    reason: `Plan A shows input = "${valueLast.input}". Plan B shows input = "${fileLast.input}". Terraform processes these command-line assignments in order. A ends with -var, so that explicit assignment supplies blue. B ends with -var-file, so release.tfvars supplies gold. Blue also matches the default and environment value. Only the assignment order identifies its source in A.`,
  },
];

export function TerraformInputPrecedence() {
  return <TerraformDecisionExercise title="Which label reaches the resource?" predictions={decisions}>
    Each supplied plan starts from empty local state with the same root module. The string variable <code>label</code> defaults
    to <code>"blue"</code>. The environment sets <code>TF_VAR_label=blue</code>. The file <code>terraform.tfvars</code> sets
    {" "}<code>label = "green"</code>, and <code>release.tfvars</code> sets <code>label = "gold"</code>.
    {" "}<code>{capture.address}</code> uses <code>input = var.label</code>. Only the flags shown below add assignments.
    The saved Terraform {capture.terraformVersion} plans show the input values. Use the setup and commands to infer their sources.
    Your predictions are unscored.
  </TerraformDecisionExercise>;
}
