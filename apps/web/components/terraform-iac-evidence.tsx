import { TerraformDecisionExercise } from "./terraform-decision-exercise";

const decisions = [
  {
    title: "Read the commit",
    excerpts: [{ label: "Reviewed commit · added kiosk labels", code: 'kiosk_labels = {\n  lobby = { release = "blue" }\n  shop = { release = "blue" }\n}' }],
    question: "Which statement can you enter in the change ticket from this commit alone?",
    choices: [
      "Cedar intends both kiosks to carry the blue release label.",
      "An operator has read back blue on both kiosks.",
      "Terraform has applied the new label to both kiosks.",
    ],
    reason: "The reviewed configuration declares release = blue for both lobby and shop. The commit contains no kiosk readback or apply record. Both current labels and the outcome of any apply are still unknown.",
  },
  {
    title: "Read the plan",
    excerpts: [
      { label: "Kiosk observation before planning", code: "lobby   release = blue\nshop    release = green" },
      { label: "Plan excerpt · kiosk labels · reviewed only", code: "shop    release: green → blue\n1 kiosk label update proposed" },
    ],
    question: "What changed at the kiosks when the operator reviewed this plan?",
    choices: [
      "Shop changed to blue when the operator accepted the plan for review.",
      "Review changed neither kiosk. Shop was last observed green.",
      "Both kiosks received a label update because both appear in the commit.",
    ],
    reason: "Lobby already matched the desired blue label. The plan proposes changing only shop from green to blue. Reading the plan performs no update. The last observation of shop at this point is green.",
  },
  {
    title: "Read the partial apply",
    excerpts: [
      { label: "Authorized apply · operation results", code: "shop label update    succeeded\nDNS record update    error\nOverall apply        failed" },
      { label: "Kiosk readback after the error", code: "shop    release = blue" },
    ],
    question: "What should the operator report at the end of this record?",
    choices: [
      "The overall error means shop reverted to green.",
      "The blue kiosk readback confirms the DNS update also succeeded.",
      "Shop is confirmed blue. The apply failed, and DNS needs its own readback.",
    ],
    reason: "The shop update succeeded and the later kiosk readback confirms blue. The DNS error failed the overall apply. Operations across the two providers are separate, so a later failure does not automatically undo a completed kiosk update. Read the DNS record to establish its current value. Its recovery remains open.",
  },
];

export function TerraformIacEvidence() {
  return <TerraformDecisionExercise title="What actually changed at Cedar?" predictions={decisions} sequential>
    Cedar Workshop wants a blue release label on two kiosks. All records and outcomes are fictional.
    Predict what each record establishes, then open Show reasoning to read the explanation and continue.
    Your predictions are unscored.
  </TerraformDecisionExercise>;
}
