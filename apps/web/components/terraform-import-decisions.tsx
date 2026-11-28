import { TerraformDecisionExercise } from "./terraform-decision-exercise";

const decisions = [
  {
    title: "Identify the depot",
    excerpts: [{ label: "Packet I1 · import block", code: `import {
  to = example_depot.main
  id = "depot-47"
}` }],
    question: "Which value identifies the existing object, and where will Terraform track it?",
    choices: [
      "The object ID is depot-47. Its Terraform address is example_depot.main.",
      "The object ID is example_depot.main. Its Terraform address is depot-47.",
      "depot-47 is the name Terraform will assign to a new object at example_depot.main.",
    ],
    reason: "The provider uses id to find depot-47. The to expression names its destination address, example_depot.main. Confirm who owns the depot and check for a binding at another address or in another state. Two bindings could put the same object under competing management.",
  },
  {
    title: "Review the import",
    excerpts: [{ label: "Fictional import-only plan", code: "Import depot-47 at example_depot.main\n1 to import, 0 to add, 0 to change, 0 to destroy" }],
    question: "What does review establish, and what does applying this exact plan change?",
    choices: [
      "Review saves the binding. Apply copies the depot’s settings into configuration.",
      "Review proposes the binding. Apply saves it and keeps the existing depot.",
      "Review proposes creating a depot. Apply gives the new depot the old ID.",
    ],
    reason: "Review shows a proposed binding. In this fictional apply, Terraform saves the binding in the selected state and the depot keeps its identity, depot-47. Seeing example_depot.main in terraform state list confirms the address is tracked there. The listing alone cannot establish that every configuration argument matches the depot.",
  },
  {
    title: "Respond to the next plan",
    excerpts: [{ label: "Fictional normal plan after import", code: "example_depot.main · replacement proposed\nConfigured location differs from the existing depot’s location." }],
    question: "The owner wants to keep depot-47. What should the operator do next?",
    choices: [
      "Apply the replacement because the import already succeeded.",
      "Remove the binding and import the same ID again with the same configuration.",
      "Pause, reconcile the configured location with the existing depot, and review a fresh plan.",
    ],
    reason: "Applying this proposal could destroy the depot the owner wants to keep. Leave the replacement unapplied, confirm the intended location, and reconcile the configuration with the existing depot. Review a fresh normal plan before any apply. The fresh plan’s result is unknown when packet I1 ends.",
  },
];

export function TerraformImportDecisions() {
  return <TerraformDecisionExercise title="What did the import change?" predictions={decisions}>
    Fictional packet I1. The owner wants to keep the existing depot, <code>depot-47</code>, and manage it at
    {" "}<code>example_depot.main</code>. The plan summaries and outcomes are fictional. Follow the three decisions in order.
    Your choices are unscored.
  </TerraformDecisionExercise>;
}
