import capture from "../lib/terraform-condition-outcomes.json";
import { TerraformDecisionExercise } from "./terraform-decision-exercise";

function diagnostic(record: typeof capture.validation) {
  return [record.diagnostic, record.message, `Plan exit status: ${record.exitStatus}`].join("\n");
}

const { validation, precondition, check } = capture;
const decisions = [
  {
    title: "Variable validation",
    excerpts: [{ label: "Root variable declaration", code: validation.hcl }],
    question: "Does the plan succeed with 4, and which declaration explains the result?",
    choices: [
      "Planning stops at the range validation on var.replicas.",
      "Planning stops at the number type constraint on var.replicas.",
      "Planning succeeds once Terraform accepts 4 as a number.",
    ],
    observation: diagnostic(validation),
    reason: "The value 4 satisfies the number type. It exceeds the upper bound of 3 in the variable’s validation block. Use variable validation for an input contract that callers must meet.",
  },
  {
    title: "Resource precondition",
    excerpts: [{ label: "Managed resource declaration", code: precondition.hcl }],
    question: "Can Terraform successfully plan this resource with the supplied input?",
    choices: [
      "Yes. Terraform evaluates this prerequisite only during apply.",
      "No. The precondition fails while Terraform plans terraform_data.release.",
      "Yes. Terraform omits the resource when its precondition fails.",
    ],
    observation: diagnostic(precondition),
    reason: "The supplied value is known during planning. Terraform can evaluate the precondition on terraform_data.release immediately, and 4 exceeds its limit. Use a resource precondition when an operation requires a prerequisite specific to that resource.",
  },
  {
    title: "Advisory check",
    excerpts: [{ label: "Top-level check declaration", code: check.hcl }],
    question: "What happens to the proposed resource when this assertion warns?",
    choices: [
      "Terraform rejects the plan until the budget check passes.",
      "Terraform lowers the planned input to 3 and warns about the adjustment.",
      "Terraform warns and saves a plan to create one resource with input 4.",
    ],
    observation: [diagnostic(check), "", "Saved plan · selected fields", check.planned.address,
      `actions: ${JSON.stringify(check.planned.actions)}`, `after.input: ${check.planned.input}`].join("\n"),
    reason: "Use a check for an advisory budget that deserves attention while planning can proceed. The saved plan proposes one create with input 4. The capture ended before apply and supplies no evidence of a running service.",
  },
];

export function TerraformConditionOutcomes() {
  return <TerraformDecisionExercise title="Which condition stops the plan?" predictions={decisions}>
    Each case starts from empty local state. The root number variable <code>replicas</code> receives <code>4</code>.
    One built-in resource, <code>terraform_data.release</code>, stores it as <code>input = var.replicas</code>.
    This value is data on a single resource. Compare the same rule, <code>var.replicas &gt;= 1 &amp;&amp; var.replicas &lt;= 3</code>,
    in three independent configurations. Each uses only the mechanism shown. Predict the result, then reveal
    the supplied observations from Terraform CLI {capture.terraformVersion}. Your choices are unscored.
  </TerraformDecisionExercise>;
}
