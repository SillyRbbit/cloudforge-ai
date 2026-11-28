import { TerraformDecisionExercise } from "./terraform-decision-exercise";

const versions = ["5.20.2", "5.20.3", "5.21.0"];
const predictions = [
  {
    title: "Ordinary initialization",
    excerpts: [{ label: "Supplied lock entry · .terraform.lock.hcl", code: `provider "registry.terraform.io/hashicorp/aws" {
  version = "5.20.2"
}` }],
    question: "Which version does terraform init retain?",
    choices: versions,
    reason: "5.20.2. The supplied lock entry selects this version of hashicorp/aws. It satisfies the requirement, so ordinary initialization keeps it.",
  },
  {
    title: "Initialization with an upgrade",
    excerpts: [{ label: "Provider requirement · required_providers", code: `aws = {
  source  = "hashicorp/aws"
  version = "~> 5.20.0"
}` }],
    context: "Hypothetical available versions: 5.20.2, 5.20.3, and 5.21.0. Assume no other constraints.",
    question: "Which version does terraform init -upgrade select?",
    choices: versions,
    reason: "5.20.3. The provider requirement allows versions from 5.20.0 up to, but excluding, 5.21.0. An upgrade reconsiders the locked version and selects the newest allowed candidate in this list.",
  },
  {
    title: "Provider for the archive bucket",
    excerpts: [
      { label: "Default AWS configuration", code: `provider "aws" {
  region = "us-east-1"
}` },
      { label: "Aliased AWS configuration", code: `provider "aws" {
  alias  = "secondary"
  region = "us-west-2"
}` },
      { label: "Resource selection", code: `resource "aws_s3_bucket" "archive" {
  provider = aws.secondary
  # Other arguments omitted.
}` },
    ],
    question: "Which provider and region does aws_s3_bucket.archive use?",
    choices: ["hashicorp/aws in us-east-1", "hashicorp/aws in us-west-2", "hashicorp/secondary in us-west-2"],
    reason: "hashicorp/aws in us-west-2. Follow provider = aws.secondary in the resource to the AWS block with alias = \"secondary\". That block sets the western region. Both AWS blocks use the same selected hashicorp/aws version: 5.20.2 with ordinary initialization or 5.20.3 in the hypothetical upgrade.",
  },
];

export function TerraformProviderSelection() {
  return <TerraformDecisionExercise title="Which provider will Terraform use?" predictions={predictions}>
    Unexecuted teaching scenario. Both initialization cases start independently with the supplied lock file and the same
    {" "}<code>~&gt; 5.20.0</code> requirement. Read the excerpts and make three unscored predictions.
  </TerraformDecisionExercise>;
}
