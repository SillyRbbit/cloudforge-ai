import { TerraformStateModel } from "./terraform-state-model";
import { TerraformIacEvidence } from "./terraform-iac-evidence";
import { TerraformHcpRunPractice } from "./terraform-hcp-run-practice";
import { TerraformBackendLocking } from "./terraform-backend-locking";
import { TerraformImportDecisions } from "./terraform-import-decisions";
import { TerraformProviderSelection } from "./terraform-provider-selection";
import { TerraformConditionOutcomes } from "./terraform-condition-outcomes";
import { TerraformDriftDecisions } from "./terraform-drift-decisions";
import { TerraformInputPrecedence } from "./terraform-input-precedence";
import { TerraformApplyCleanup } from "./terraform-apply-cleanup";
import { TerraformPlanPractice } from "./terraform-plan-practice";
import { TerraformModulePractice } from "./terraform-module-practice";
import { TerraformHcpGovernance } from "./terraform-hcp-governance";
import { TerraformSensitiveDisplay } from "./terraform-sensitive-display";

export function terraformExercise(lessonId: string) {
  switch (lessonId) {
    case "state-model": return <TerraformStateModel />;
    case "iac-foundations": return <TerraformIacEvidence />;
    case "hcp-runs": return <TerraformHcpRunPractice />;
    case "backend-locking": return <TerraformBackendLocking />;
    case "import-diagnose": return <TerraformImportDecisions />;
    case "provider-boundaries": return <TerraformProviderSelection />;
    case "expressions-conditions": return <TerraformConditionOutcomes />;
    case "drift-decisions": return <TerraformDriftDecisions />;
    case "values-references": return <TerraformInputPrecedence />;
    case "apply-cleanup": return <TerraformApplyCleanup />;
    case "review-workflow": return <TerraformPlanPractice />;
    case "module-interfaces": return <TerraformModulePractice />;
    case "hcp-governance": return <TerraformHcpGovernance />;
    case "sensitive-data": return <TerraformSensitiveDisplay />;
    default: return null;
  }
}
