"""Original, reviewable authoring source for Terraform Associate 004 release 1.

This is build-time content, never imported by the learner server or browser.
Question tuples store the correct choice first; the builder rotates choices.
"""

DOMAINS = {
    'iac': ('Infrastructure as code', {
        'o1a': 'Express desired infrastructure as versioned configuration',
        'o1b': 'Evaluate repeatability and review in an IaC workflow',
        'o1c': 'Explain provider-based workflows across different platforms'}),
    'fundamentals': ('Terraform fundamentals', {
        'o2a': 'Select, install and lock compatible provider versions',
        'o2b': 'Explain the boundary between Terraform Core and providers',
        'o2c': 'Configure several providers and select aliases',
        'o2d': 'Explain the relationship between configuration, state and real objects'}),
    'workflow': ('Core workflow', {
        'o3a': 'Order the write, plan and apply workflow',
        'o3b': 'Initialize backend, modules and provider dependencies',
        'o3c': 'Validate configuration and identify validation limits',
        'o3d': 'Interpret and review a proposed execution plan',
        'o3e': 'Apply an explicitly reviewed change and inspect its outcome',
        'o3f': 'Review and execute scoped destruction',
        'o3g': 'Format configuration consistently'}),
    'configuration': ('Configuration and data', {
        'o4a': 'Distinguish managed resources from queried data',
        'o4b': 'Reference another resource through its attributes',
        'o4c': 'Pass inputs and expose useful module outputs',
        'o4d': 'Choose and access collection and structural types',
        'o4e': 'Transform values with expressions and functions',
        'o4f': 'Model implicit and explicit dependencies',
        'o4g': 'Enforce appropriate input and resource conditions',
        'o4h': 'Protect secrets across configuration, plans, state and logs'}),
    'modules': ('Reusable modules', {
        'o5a': 'Resolve local, registry and version-control module sources',
        'o5b': 'Respect input and local variable scope across modules',
        'o5c': 'Call a module through its declared interface',
        'o5d': 'Constrain and review module version changes'}),
    'state': ('State management', {
        'o6a': 'Describe local backend storage and its limits',
        'o6b': 'Explain state locking and safe lock recovery',
        'o6c': 'Configure and migrate a supported remote backend',
        'o6d': 'Choose how to reconcile drift without losing ownership'}),
    'maintenance': ('Maintenance and diagnosis', {
        'o7a': 'Adopt an existing object with import and matching configuration',
        'o7b': 'Inspect state through supported CLI commands',
        'o7c': 'Use bounded diagnostic logging without exposing secrets'}),
    'hcp': ('HCP Terraform', {
        'o8a': 'Trace an authorized HCP Terraform plan and apply run',
        'o8b': 'Select collaboration and governance controls',
        'o8c': 'Distinguish HCP workspaces and projects from CLI workspaces',
        'o8d': 'Choose and configure an HCP workflow integration'}),
}


def lesson(key, title, objectives, sources, outcome, body, example, practice, expected, cleanup):
    return dict(id=key, title=title, objectives=objectives.split(), sources=sources.split(),
                learning_outcome=outcome, body=body.strip(), worked_example=example.strip(),
                practice=practice, expected=expected, cleanup=cleanup)


LESSONS = [
    lesson('iac-foundations', 'Describe the system before changing it', 'o1a o1b o1c', 'intro',
        'Compare a repeatable, reviewable desired-state workflow with an undocumented manual change.',
        '''Terraform configuration describes objects and relationships that should exist. A configuration is a desired state, not a recording of the order in which someone clicked a console. Terraform compares that intent with its saved resource bindings and current observations to propose operations. A successful run is evidence of the operations it completed; it does not prove that every architectural decision is sound.

Version control makes a proposed configuration change reviewable. A colleague can inspect the difference and its plan before an authorized apply. Reusing a tested module with explicit inputs reduces accidental differences between environments. Repeatable does not mean identical output in every context: credentials, provider versions, remote APIs, data sources and input values affect results. Preserve these assumptions alongside the configuration.

Terraform Core evaluates expressions and builds a dependency graph. Provider plugins translate resource and data-source operations into a platform's API. A single workflow can describe a network in one platform and DNS in another, but the resource types and permissions remain provider-specific. Changing a provider name cannot translate one cloud architecture into another. A dependency between resources is also not a distributed transaction; an apply may partially succeed.

Common mistake: treating a checked-in file as proof that production matches it. A commit establishes intent. A plan describes a proposed transition. Execution observations establish what happened. In this course, quizzes concern supplied scenarios; the optional terminal exercises produce a separate kind of evidence.''',
        '''Fictional Cedar Workshop has two kiosks configured through console clicks. A change ticket says both need label release = blue. One kiosk still says green. The team writes a reviewed configuration and records a plan that proposes one label update. That plan improves visibility of the difference but has not changed either kiosk. After an authorized apply, the team checks the actual label and saves the outcome separately from the proposal.

Moving the DNS record into the same project does not make it a kiosk-provider resource. A DNS provider manages that resource through its own schema and credentials. A failed DNS operation need not roll back the already successful kiosk label update.''',
        'On paper, classify a commit, an unexecuted plan and a successful apply log as intent, proposal or observation. Then name one input needed to reproduce the result.',
        'Three different evidence labels, plus a concrete dependency such as provider version or input values. No infrastructure was changed.',
        'Discard only your scratch notes if no longer needed; this paper exercise creates no resources.'),
    lesson('provider-boundaries', 'Select providers and their configurations', 'o2a o2b o2c', 'providers provider-config',
        'Separate a provider requirement, its locked dependency and an aliased configuration.',
        '''A required_providers entry gives a module-local name, a provider source address and a version constraint. It declares what the module needs. A provider block configures an instance of that provider, for example its region. Terraform init installs dependencies compatible with the constraints and uses the dependency lock file's selected provider version when it still satisfies them. Commit .terraform.lock.hcl for reproducible provider selections and checksums; it is not a lock on module versions or infrastructure state.

Terraform init -upgrade asks Terraform to reconsider selections within the configured constraints. It is a deliberate dependency change to review, not a routine repair for every failure. A broad constraint allows more changes than a narrow one. For example, ~> 5.20 permits compatible 5.x versions from 5.20, while ~> 5.20.0 limits the selection to 5.20.x. Exact version syntax uses = followed by the version.

A resource type normally selects its provider from its prefix. If two configurations of one provider are needed, use alias on the second provider block and provider = aws.secondary on the resource that should use it. The alias chooses configuration, not a second independent plugin version. Required provider versions must be compatible across the configuration. Different providers can coexist with their own requirements and state bindings.

The AWS examples here are text to inspect, not instructions to connect an account. Provider plugins can execute code and contact services. The executable course labs use only terraform.io/builtin/terraform through terraform_data, with no provisioners. They do not verify external provider installation or authentication.''',
        '''Read this unexecuted configuration: required_providers contains aws with source = "hashicorp/aws" and version = "~> 5.20.0". One provider block has region = "us-east-1"; another adds alias = "secondary" and region = "us-west-2". A resource selects provider = aws.secondary. It uses the west configuration of the same selected AWS plugin, not a plugin named secondary.

An existing lock selects 5.20.2. Ordinary init retains that selection if valid. An explicit init -upgrade can select a newer allowed 5.20 patch, but cannot satisfy a new requirement for 6.x without changing the constraint. Neither operation creates the declared infrastructure.''',
        'Annotate the supplied requirement, source, version constraint, lock selection and alias. Predict whether version 5.21.0 satisfies ~> 5.20.0 without running an external provider.',
        '5.21.0 is outside that constraint. The alias is a configured instance; the lock selects a provider dependency.',
        'No executable provider files are created. Do not run these external-provider examples without separate approval.'),
    lesson('state-model', 'Keep intent, bindings and observations separate', 'o2d', 'state terraform-data',
        'Explain why Terraform needs state even when the configuration is stored in Git.',
        '''Configuration gives Terraform addresses such as terraform_data.release. State connects these addresses to managed object identities and records attributes and metadata needed to plan and order operations. A real provider refreshes observations from its service. The built-in terraform_data resource stores its lifecycle data in state and does not create an external object, so it is a useful local teaching tool but cannot demonstrate remote drift detection.

State is neither the desired configuration nor a reliable substitute for a current service observation. A direct console edit can leave the last saved state out of date. Deleting state does not delete real objects; it removes Terraform's bindings and risks duplicate creation or unmanaged infrastructure. Manually editing JSON can corrupt identity and dependency information. Prefer supported state and import operations with a private backup and a reviewed scope.

Resources can have values unknown until apply. A generated ID marked known after apply is not a plan failure. Resource references let Terraform carry those unknowns through the graph rather than requiring you to guess the final value. The plan decides the required operations using the information available at that point.

State often contains sensitive attributes even when terminal display redacts them. Exclude state, state backups and saved plans from version control. Protect access to the storage location. The local exercise deliberately uses fictional labels only; its outcome must not be described as a cloud deployment.''',
        '''Before the first local apply, terraform_data.release has no saved instance. The plan proposes creation and an ID that will be known later. After apply, terraform state list includes terraform_data.release and terraform output reports the stored label. Changing input from blue to green proposes an update. Changing triggers_replace instead asks for a replacement.

If someone deletes only the state file, Terraform loses that saved instance. For this built-in resource the lost data is local; for a real cloud object, the object would continue existing. That difference is why this lab cannot establish cleanup of a remote service.''',
        'Use the lifecycle lab in labs/terraform-local. Predict the state address before inspecting it, and compare configuration input with terraform state show after an authorized local apply.',
        'The address identifies one local terraform_data instance. Its ID appears after apply; the observation says nothing about a remote cloud.',
        'Follow the lab destroy plan and verify an empty state list before removing the disposable directory.'),
    lesson('review-workflow', 'Initialize, validate and review a plan', 'o3a o3b o3c o3d', 'workflow validate plan',
        'Prepare a working directory and identify what each pre-apply check does and does not establish.',
        '''The usual workflow is write configuration, initialize dependencies, check formatting and validity, generate a plan, inspect it and explicitly apply the intended change. Repeat plan and review when relevant inputs or configuration change. The commands have different jobs; a clean syntax check is not an execution authorization.

Terraform init prepares the configured backend, downloads referenced modules and installs required provider dependencies. Repeating init in the same directory is normally safe; backend changes require an explicit migration or reconfiguration choice. It does not itself create the resources in the configuration. The course lab stays with the default local backend and a local module, so initialization needs no provider registry or cloud credentials.

Terraform validate checks internal consistency using installed schemas: arguments, types and references. It can run after init -backend=false when you only need validation of a backend-dependent configuration. Validation cannot prove that service credentials work, a remote quota is available or a plan will succeed. Terraform plan evaluates a specific set of inputs and ordinarily refreshes managed objects before proposing actions.

Read the actions and addresses, not just the summary count. Addition, update, deletion and replacement have different consequences. A replacement can destroy data. An output-only change can matter even with no resource count change. Terraform plan -out=review.tfplan saves the proposal; treat the file as sensitive. A saved plan can later be stale. Do not apply a plan generated for another directory, workspace, account or input set.''',
        '''The fictional plan packet P1 lists: terraform_data.release will be created; its output is known after apply; Plan: 1 to add, 0 to change, 0 to destroy. That predicts one local stored instance. It does not prove creation occurred.

Packet P2 instead shows terraform_data.release must be replaced because triggers_replace changed. Although both packets end with one instance, P2 contains destruction and recreation. The reviewer must inspect that action, confirm why it is needed and approve only the intended directory. A validate success before P2 does not approve the replacement.''',
        'In the lifecycle lab, run fmt -check, init, validate, then plan -out=review.tfplan. Run show -no-color review.tfplan and identify each planned action before applying anything.',
        'Validation succeeds and the reviewed plan proposes a local terraform_data creation. No apply evidence exists yet.',
        'If stopping before apply, remove only this lab’s saved plan and disposable directory. If applied, follow its destroy procedure.'),
    lesson('apply-cleanup', 'Apply deliberately and verify cleanup', 'o3e o3f o3g', 'apply plan fmt workflow',
        'Apply the reviewed proposal, recognize partial failure and verify scoped destruction separately.',
        '''Terraform apply without a saved plan creates a new plan and normally asks for confirmation. Applying a saved plan file uses its recorded decisions and does not ask for the same interactive approval. Inspect and deliberately choose that file before execution. A saved plan is not a reusable deployment script: changing state after it was created can invalidate it, and changing the source file does not rewrite the plan.

An apply can stop after some operations have succeeded. Terraform preserves completed state updates where possible. Read the error, inspect current state and the service, repair the cause and review a fresh plan. Do not assume rollback or delete state to hide the failure. An idempotent-looking rerun still deserves review because outside state can change.

Destruction is also a planned transition. Terraform plan -destroy -out=cleanup.tfplan lets you inspect the exact managed addresses proposed for removal. Applying that file performs those actions. The shorthand terraform destroy makes a destruction plan and asks for approval. Never treat deleting configuration files, deleting a workspace directory or running state rm as equivalent to deleting a remote object.

Terraform fmt rewrites layout into canonical style; fmt -check reports formatting differences without rewriting files. Formatting is valuable for review and can be required in CI. It does not validate types, verify permissions or prevent a destructive plan. Keep formatting changes separate in your reasoning from behavioral changes.''',
        '''A learner reviews a saved local creation plan, then executes terraform apply review.tfplan. The output records one completed operation. A following plan reports no changes. These are two observations, not a guarantee about future runs.

To finish, the learner creates and inspects cleanup.tfplan, applies it and runs terraform state list. An empty list establishes that no resources remain in this exercise’s state. Because only the built-in resource was allowed, there are no external assets to check. The learner then removes the lab directory. That cleanup observation is separate from the earlier quiz score.''',
        'Complete the lifecycle lab and retain the creation result, no-change plan and cleanup result. Compare fmt -check with validate by inspecting their purposes.',
        'Creation succeeds, the unchanged second plan has no operations, and the final state list is empty. Record the exact CLI version.',
        'Apply the reviewed destruction plan first. Delete only the task-owned directory and its local plan/state files afterwards.'),
    lesson('values-references', 'Pass typed values and query existing objects', 'o4a o4b o4c o4d', 'data variables types terraform-data',
        'Distinguish reads from managed lifecycles and trace typed inputs through references and outputs.',
        '''A resource block declares an object Terraform will manage. A data block queries information, usually about an existing object or a computed result; it does not adopt that object into the resource lifecycle. For example, data.aws_vpc.existing.id can supply the ID of a network that another team owns. Destroying your managed objects does not destroy that queried network merely because it appeared in a data source.

References are expressions, not strings that Terraform searches later. terraform_data.release.output reads the output attribute of that resource. A reference also communicates a dependency. Quoting the complete expression as ordinary text loses the value relationship; interpolation syntax inside a string is a different valid way to compose text. Prefer direct references when a whole value is needed.

Input variable blocks define a module's interface, types and optional defaults. Assign values in the caller, root variable files or supported CLI/environment mechanisms. An output block exposes a selected expression to the caller or CLI; it is not a second input. A child module cannot read a root variable simply because both use the name label.

Primitive values include strings, numbers and booleans. A list is ordered; a set removes duplicate elements and does not promise ordering; a map uses string keys with a consistent element type. An object has named attributes whose types can differ, and a tuple has position-specific element types. Choose types that express the data contract. Converting a set to a list does not recover an original business ordering. Inspect concrete example values before guessing which access expression is valid.''',
        '''Suppose var.release has type object({ name = string, replicas = number }) and value { name = "cedar", replicas = 2 }. var.release.replicas evaluates to the number 2. A local terraform_data resource stores this object as input. output "release_name" { value = terraform_data.release.output.name } exposes the string cedar after apply.

In a separate unexecuted cloud example, a data source returns network id net-71. A resource references that ID to create a service in the network. The data source read does not transfer ownership of net-71 into this state; a later destroy of the service is not authorization to delete the network.''',
        'Use the modules-and-values lab to inspect the object input and child output. On paper, compare a list containing two identical names with a set made from that list.',
        'The child output is accessed through module.<call>.<output>. The set has one unique name; it carries no duplicate count.',
        'Destroy only the local instances created by the lab and verify state is empty before removing the directory.'),
    lesson('expressions-conditions', 'Build dependencies and useful validation', 'o4e o4f o4g', 'expressions dependencies conditions',
        'Transform inputs, model dependencies and choose conditions that fail at the right point.',
        '''A for expression transforms a collection into another collection. For example, [for name in ["cedar", "elm"] : upper(name)] yields an ordered tuple of uppercase names; Terraform can convert it to a list where an appropriate type constraint requires one. A conditional expression chooses between two compatible result types. Functions such as length, lower and lookup transform or inspect values; they do not execute shell commands. Dynamic blocks generate repeated nested blocks where a resource schema permits them. They do not create arbitrary resource types or replace every use of for_each.

Resource references normally provide enough information for Terraform to infer dependencies. An explicit depends_on handles a real dependency hidden from expressions, such as an object requiring a separately managed permission to be effective. It constrains ordering and can make more values unknown during planning; it is not a general readiness probe. Adding depends_on to every resource obscures the graph and does not cure eventual consistency in a remote API.

Variable validation rejects input that violates a declared condition. Resource preconditions check assumptions before an operation; postconditions check a result and can prevent dependent work. Use an error message that tells the learner how to repair the input. A check block is different: an assertion failure reports a warning rather than blocking the operation in the same way. Choose the mechanism from the consequence you need, not from similar-looking syntax.

The local lab enforces replicas >= 1 && replicas <= 3 using input validation. This is a deliberate teaching boundary. A failure with replicas = 0 is expected evidence of a rejected input. A valid input does not establish that a real cluster has capacity for that replica count.''',
        '''The supplied input names = ["cedar", "elm"] becomes ["CEDAR", "ELM"] through a for expression. A child resource stores the derived label, and a parent output references the child's result. Those references already establish the graph; an extra depends_on for the same data relationship adds no missing business rule.

A request for replicas = 0 violates the module's stated lower bound and should stop with a useful validation message. A check that merely warns would be the wrong choice if the requirement is to reject that input before an operation. Neither mechanism substitutes for an authorized observation of an external service.''',
        'In modules-and-values, predict the label transformation, try the invalid replica input, then restore the valid value and plan again.',
        'The invalid input fails with the documented message. Valid input produces the expected uppercase label without any external provider.',
        'Restore valid inputs before cleanup; generate and inspect the local destroy plan, apply it and confirm empty state.'),
    lesson('sensitive-data', 'Protect secrets beyond terminal redaction', 'o4h', 'sensitive',
        'Explain why a hidden display value may still require private state, plan and log storage.',
        '''Marking a variable or output sensitive controls ordinary display and propagates sensitivity through expressions. It does not encrypt the value or universally keep it out of state. State snapshots, saved plans, JSON output and diagnostic logs can contain private information. Treat those files as credentials-bearing artifacts when real secrets are involved: restrict access, exclude them from source control and limit retention.

In the Terraform 1.12 exam baseline, ephemeral values and write-only resource arguments offer additional omission mechanisms where supported. Ephemeral values are restricted to contexts that do not persist them; write-only arguments require provider support. Do not put an ephemeral variable into an ordinary persistent attribute and assume it becomes safe. These mechanisms are distinct from sensitive display metadata. The bundled compatibility exercises use older supported syntax; consult the verification record for actual tested CLI versions. Read the version-pinned documentation before using features absent from an older CLI.

Keep provider credentials out of checked-in configuration. Prefer approved short-lived workload credentials and the provider's supported credential mechanisms. Vault can issue and manage secrets under a scoped policy, but fetching a secret from Vault into an ordinary persisted argument can still put it in Terraform state. A secret manager is not automatic state sanitization. Rotation and revocation remain necessary after exposure.

Use only fictional values here. The course never asks you to paste real credentials into CloudForge, into an assessment, or into a lab. The supplied incident scenarios measure your reasoning about controls. They do not verify a secret manager, encryption service or enterprise policy deployment.''',
        '''A fictional team sets sensitive = true on an output containing the placeholder demo-only-cedar. The human-readable display hides it, but a JSON export can reveal the value. Committing the state because the screen looked redacted would still be a data exposure.

The repair is to remove the artifact from the sharing path, restrict its storage and, for any actual credential incident, rotate the affected secret. Replacing the source with a Vault lookup does not by itself eliminate the need to protect state. A supported ephemeral or write-only path requires its own verified configuration and version support.''',
        'Inspect the supplied scenario only. List the artifacts that need protection and explain which control changes presentation versus persistence.',
        'Sensitive is a display control. State, saved plans and logs require independent handling. Ephemeral/write-only support is conditional, not universal.',
        'Keep no real secret in notes. This supplied scenario creates no credentials or resources.'),
    lesson('module-interfaces', 'Compose modules through explicit interfaces', 'o5a o5b o5c o5d', 'modules module-sources',
        'Select a module source, pass typed inputs and review a reproducible module upgrade.',
        '''A module is a directory of Terraform configuration. The root module calls a child with a module block. source = "./modules/label" refers to a local directory; registry addresses and Git URLs identify other distribution mechanisms. Initialization installs referenced child modules. Treat remote module code as code to review, including any providers, provisioners and nested dependencies. The course uses only the checked-in local label module.

Input variables belong to a module. The caller passes an argument with the matching input name. Local values are internal expressions, not automatically visible to a parent or sibling. A module output is its public value interface; access it with module.label.display_name. Do not reach into a child by inventing a root-level resource address. Providers are a separate concern: a caller can pass provider configurations through a providers mapping; an aliased configuration must be declared appropriately by the child.

The version argument in a module block selects registry module versions. It is not used for a local directory. For a Git source, pin a reviewed ref in the source URL, ideally an immutable commit. A moving branch can change the downloaded code without a meaningful change in your source file. The provider dependency lock file does not lock remote module versions, so an explicit module version or immutable source pin matters.

For a module upgrade, inspect its changes and input/output compatibility, initialize the intended source version, validate and review a fresh plan. A module version change can alter resource addresses or force replacement even if the call's name stays the same. Keep historical state bindings intact while planning any refactor.''',
        '''The root calls module "label" with source = "./modules/label", name = "cedar" and replicas = 2. Inside the child, a local expression upper(var.name) creates CEDAR. The child exports display_name. The root's output uses module.label.display_name, not var.name from the child scope.

For a separate registry module demonstration, version = "2.3.1" pins the selected module release. A provider lock file selecting an AWS plugin version says nothing about which release of that registry module was downloaded. Each dependency needs its own review.''',
        'Run the modules-and-values lab, change only the root name input, inspect the new child output and identify the module-owned resource address.',
        'Input crosses the declared boundary and output returns through module.label. No root variable is implicitly visible inside the child.',
        'Destroy the task-owned module instances using the root configuration; verify the state list is empty.'),
    lesson('backend-locking', 'Choose state storage and protect concurrent work', 'o6a o6b o6c', 'backends locking',
        'Distinguish local storage, backend configuration, locking and deliberate state migration.',
        '''The default local backend stores state on the local filesystem and supports local locking through operating-system mechanisms. It is convenient for a disposable exercise, but a file in one engineer's directory is not a team collaboration system. A remote backend can centralize state and, when supported, coordinate locking. Backend capabilities differ; remote storage does not universally mean locking or remote execution.

Configure a backend inside the terraform block using backend "<type>" and that backend's supported arguments. Backend initialization happens before ordinary resource expressions, so backend settings cannot refer to normal input variables, locals or resource attributes. Supply nonsecret settings through approved backend configuration mechanisms. Backend credentials may be captured in local metadata or saved plans if embedded directly; use the supported credential mechanisms and private storage.

A lock prevents cooperating writers from making conflicting state updates. If a run reports a lock, first find the process or remote run holding it. A lock timeout can wait for legitimate work to finish. Do not routinely use -lock=false. Force-unlock is a recovery operation for your own abandoned lock after checking that no writer is active, not a way to interrupt someone else's apply. It does not repair the underlying infrastructure.

Changing a backend block is not itself a completed migration. Terraform init -migrate-state explicitly attempts to move existing state; -reconfigure discards the prior backend configuration and does not automatically migrate state. For a real remote migration, confirm source and destination, permissions, backup and rollback before authorizing it. This course reasons about supplied migration plans and does not connect a remote backend.''',
        '''Two engineers start updates against a shared backend that supports locking. Run A holds the lock while applying. Run B reports the lock owner. The correct immediate response is to inspect Run A and wait or coordinate, not disable locking and write concurrently.

In a paper migration packet, a team changes from local storage to a remote backend. Running init -reconfigure alone tells Terraform to use the new configuration; it does not establish that the old state was copied. A reviewed migrate-state operation and destination readback are separate evidence requirements.''',
        'Inspect the fictional lock and migration packets. Write the next non-destructive diagnostic step and distinguish migrate-state from reconfigure.',
        'Check the lock holder before any override. State migration requires explicit action and verification; no remote storage was contacted.',
        'This paper exercise creates no state backend. Do not run migration commands against an existing workspace.'),
    lesson('drift-decisions', 'Reconcile drift without discarding ownership', 'o6d', 'plan state',
        'Choose whether to restore configured intent or explicitly accept an observed outside change.',
        '''Drift is a difference caused by changes outside Terraform's configured workflow. A normal plan usually refreshes observations and compares them with configuration. If a service label was changed manually from blue to green while configuration still says blue, the resulting plan may propose restoring blue. Reading that proposal is not the same as deciding whether the outside change was authorized.

Choose a deliberate response. If the outside edit was wrong, review and apply the normal plan that restores configured intent. If it was desired, update configuration to the new desired value and review the resulting normal plan. A refresh-only plan proposes updates to state and outputs based on observed objects; applying it records those observations without applying ordinary infrastructure changes. It does not rewrite configuration, so a later normal plan can still propose restoring the old configured value.

Avoid broad ignore_changes as an automatic response to every difference. It delegates selected update management and can hide future changes that the team actually needs to control. Use it only for a documented ownership boundary. Avoid state rm as drift repair: forgetting a binding is not the same as accepting a changed attribute, and can lead to a future duplicate creation proposal.

The built-in terraform_data lab cannot experience real remote drift because it manages local lifecycle data rather than an external service. The drift packets are explicitly supplied, fictional observations. Distinguish interpreting those packets from observing refresh against a live provider.''',
        '''Packet D1: configuration color = blue; the last saved state says blue; a fresh service read says green. The incident owner confirms green was an authorized change. The learner chooses to change configuration to green and generate a normal plan. A no-change result after that reconciliation would support the new intent.

If the learner instead applies only a refresh-only plan, state can record green while configuration still says blue. The next normal plan can again propose blue. Keeping these two comparisons separate prevents the mistaken conclusion that refresh-only permanently approves configuration drift.''',
        'For D1, write both the accept-change and restore-intent paths. Explain the later normal plan if only refresh-only was applied.',
        'Accepting an intentional change requires reconciling configuration. Refresh-only updates recorded observations, not the authored intent.',
        'No provider runs in this scenario. Keep or discard only the scratch comparison.'),
    lesson('import-diagnose', 'Adopt existing objects and inspect a failure', 'o7a o7b o7c', 'import debug state',
        'Plan an import, inspect bindings and scope diagnostic logging to a concrete incident.',
        '''Import associates an existing object with a Terraform resource address. Traditional terraform import operates on that binding and does not generate all configuration for you. Configuration-driven import blocks declare to and id and participate in the plan/apply workflow. Terraform can generate candidate configuration for eligible import plans when explicitly requested; generated code still needs review. The object must support import in its provider, and its provider-specific identifier must be correct.

Before adoption, confirm the object is not already managed at another address or in another state. Write or review configuration that reflects the intended settings. A successful import does not guarantee the next normal plan is harmless: missing or differing arguments can propose updates or replacement. Review that plan before applying anything. The course provides an import decision packet; it does not import a real object.

terraform state list shows managed addresses. terraform state show ADDRESS displays one saved object, while terraform show can inspect a state or saved plan. These commands expose recorded values and may reveal sensitive data. An empty address list means no bindings in the selected state, not that a cloud account is empty. Confirm the directory and workspace before drawing a conclusion.

For a hard-to-explain provider failure, TF_LOG enables diagnostic logging and TF_LOG_PATH can direct logs to a file. Capture the narrowest relevant reproduction and treat logs as potentially sensitive. Unset logging afterwards and follow the retention policy for the file. Turning on verbose logging does not fix credentials, undo a partial apply or authorize a retry. Report the actual error and completed operations without publishing tokens.''',
        '''Supplied packet I1 names an existing object depot-47 and a desired address example_depot.main. The operator confirms ownership and reviews a matching resource declaration plus import block. The import plan binds that identity; the next normal plan unexpectedly proposes replacement because a configured location differs. The learner stops to reconcile the mismatch instead of assuming import made every argument correct.

For a diagnostic packet with an authentication error, a bounded private log can help identify the failing request. It is not suitable to paste wholesale into a learner answer. The course answer should describe the relevant failure and the next safe check.''',
        'Use state list and state show on the local lifecycle lab only. Separately inspect I1 and explain what would need approval before a real import.',
        'CLI inspection reports local saved bindings. The import packet establishes a reasoning decision only, and a successful import still needs a subsequent plan review.',
        'Destroy the local lab through its reviewed cleanup plan. If logging was enabled for that lab, unset TF_LOG and TF_LOG_PATH and delete only its private log.'),
    lesson('hcp-runs', 'Trace a controlled HCP Terraform run', 'o8a o8d', 'hcp-workflows hcp-vcs hcp-workspaces',
        'Explain how source, inputs, run mode and approval connect in an HCP Terraform workflow.',
        '''HCP Terraform can coordinate plans, applies and state for a workspace. A workspace's configuration source, Terraform version, variables, credentials, execution mode and permissions affect the run. For a VCS-driven workflow, an approved repository connection and working directory determine what configuration a commit triggers. A speculative plan previews a proposal and is not an apply. Review the exact commit and inputs associated with the applyable run.

In a remote execution mode, Terraform runs in HCP Terraform's environment; an agent mode can run work on an approved agent with required network reachability. A local execution mode keeps CLI execution local while using HCP state features. These are distinct settings. A token that lets an operator access HCP does not automatically grant the provider access to an AWS or Azure account. Workspace execution needs its own appropriately scoped provider credentials, preferably approved dynamic credentials where supported.

VCS-driven, CLI-driven and API-driven workflows offer different entry points into runs. A VCS connection can trigger plans from repository activity; a CLI cloud block can associate configuration with an organization and workspace; an API integration submits configuration versions and manages runs through authorized API calls. Do not mix these into an assumed universal sequence. Review the execution mode and workspace rules before approving an apply.

This course uses supplied HCP run packets. It requires no HCP account, subscription, repository integration or credentials. An interpreted packet is not evidence that the learner configured or executed a real HCP run. Live practice requires separate approval for the organization, workspace, provider account, spending boundary and cleanup.''',
        '''Packet H1 describes a VCS-connected workspace, working directory environments/dev, commit c17 and remote execution. A pull request creates a speculative plan. It cannot be treated as a completed deployment. After the approved change reaches the configured branch, an applyable run must be reviewed according to workspace policy before apply.

The run fails because the remote environment lacks the intended provider credential. A valid HCP API token on the learner's laptop does not solve that provider authentication problem. The corrective design is to configure the approved workspace credential path and review a fresh run, not copy a personal token into source control.''',
        'Trace H1 from source commit to plan, approval and apply. Identify which credential controls HCP access and which enables the provider, without creating either.',
        'The speculative plan remains a preview; execution and credentials belong to the selected workspace mode and authorized integration.',
        'No HCP resources are created. Close the supplied packet; do not connect a repository or start a remote run.'),
    lesson('hcp-governance', 'Organize workspaces and govern changes', 'o8b o8c', 'hcp-workspaces hcp-projects hcp-policy',
        'Choose project, workspace, access and policy boundaries for a collaborating team.',
        '''An HCP Terraform workspace holds a configuration context, variables, state and run history. A project groups workspaces so a team can organize related work and manage access at an appropriate scope. A CLI workspace is different: it selects a separate named state for the same working configuration and backend. CLI workspace names alone are not a security boundary between teams or accounts.

Split workspaces around independent lifecycle and access needs. For example, shared networking and a frequently changed application may need different permissions and release schedules. A project can group the related workspaces without merging their state. Sharing an output or triggering a downstream run requires an intentional interface and permissions; grouping does not automatically make every state value safe to disclose.

Collaboration features can provide shared run history, team permissions, remote state coordination and reviewed module distribution. Governance can add policy checks, run tasks and approval rules where the organization's product configuration supports them. Sentinel and Open Policy Agent policies evaluate declared rules rather than replacing human review of every risk. For a classic Sentinel policy check with no policy-set override enabled, advisory failure warns, soft-mandatory failure needs an authorized override, and hard-mandatory failure blocks the run. Current policy evaluations and policy-set override settings can alter override behavior, so inspect the actual workflow and settings before making an absolute claim. These enforcement-level names refer to Sentinel, not every policy framework. Do not assume all features are included in every plan.

Terraform Enterprise is a self-hosted distribution for organizations needing that deployment model. Choosing it does not mean Terraform Community alone implements an HCP organization's collaboration and policy service. In this course these are product and workflow decisions from a pinned documentation snapshot, not evidence of an enterprise installation.''',
        '''Fictional Cedar has a platform team managing network state and an application team managing kiosk state. They place two HCP workspaces in one project, grant each team the needed access and exchange only a reviewed output. The project label does not combine the two state files.

A supplied run fails a mandatory rule prohibiting an unapproved public endpoint. The learner should repair the configuration or follow a permitted policy process; disabling the policy to obtain a green run would defeat the stated requirement. Passing policy checks also does not prove application correctness, so plan and operational review still matter.''',
        'Draw the two workspace boundaries for Cedar and assign read, plan and apply responsibilities. Classify a policy warning, a mandatory failure and an approved apply as separate events.',
        'Project organization, workspace state and team authority stay distinct. No governance feature is claimed to be universally available.',
        'This design exercise creates no organizations, projects, policies or workspaces.'),
]


def question(objective, prompt, correct, wrong1, wrong2, wrong3, explanation):
    return dict(objective=objective, prompt=prompt, choices=[correct, wrong1, wrong2, wrong3], explanation=explanation)


QUESTIONS = [
    question('o1a', 'Cedar checks in a configuration that declares two service instances, but nobody has run Terraform. What does the file establish?',
        'The desired configuration to compare with saved bindings and observations.',
        'The current number of healthy instances reported by the service API.',
        'The sequence of console operations already performed by an engineer.',
        'The successful completion of two instance creation operations.',
        'A configuration expresses desired state. A checked-in declaration alone supplies neither a current service observation nor a completed apply. Review the intent and obtain separate execution evidence.'),
    question('o1b', 'Two Cedar environments were configured differently by hand. Which change most directly makes future differences reviewable and repeatable?',
        'Use a versioned module with explicit environment inputs and review each resulting plan.',
        'Copy the most recent state file into both environments before every change.',
        'Require the same engineer to repeat the console clicks from memory.',
        'Keep configuration unversioned so both engineers can overwrite it quickly.',
        'A reviewed versioned module plus explicit inputs preserves both shared intent and legitimate differences. Copying state can bind addresses to the wrong objects; memorized clicks and overwritten files lose the change history.'),
    question('o1c', 'A project manages a cloud network and DNS records from a different service. How can Terraform use one workflow for both?',
        'Core coordinates the graph while each provider uses its own resource schema and service API.',
        'Core translates a network resource type directly into the DNS provider resource type.',
        'The DNS provider reuses the network provider token because both share a state file.',
        'One provider implements all remote APIs when a second source is added to the lock file.',
        'Providers expose platform-specific resources and operations to Terraform Core. Sharing a workflow or state does not translate schemas or grant cross-service credentials.'),
    question('o2a', 'The requirement is ~> 5.20.0 and the lock file selects 5.20.2. Version 5.21.0 is available. What should ordinary terraform init do when the locked selection remains valid?',
        'Retain 5.20.2; 5.21.0 is outside the configured constraint.',
        'Select 5.21.0 because a newer minor version always overrides the lock.',
        'Discard the lock and select the earliest 5.20 release on every run.',
        'Install 5.20.2 and 5.21.0 simultaneously under the same provider source.',
        'The pessimistic constraint ~> 5.20.0 permits 5.20.x versions, and normal init respects a compatible locked selection. A deliberate upgrade still operates within the constraint.'),
    question('o2b', 'A resource creation needs a call to the fictional depot API. Which component normally translates that resource operation into the service request?',
        'The provider plugin implementing the depot resource.',
        'The dependency lock file after checksum validation.',
        'The HCL formatter while it rewrites the resource block.',
        'The backend simply because it stores the resource state.',
        'Terraform Core coordinates evaluation and operations, while the provider implements the service-specific resource behavior. Formatting, dependency metadata and state storage do not implement that remote resource API.'),
    question('o2c', 'Two AWS configurations exist: the default uses us-east-1 and alias secondary uses us-west-2. Which resource argument selects the west configuration?',
        'provider = aws.secondary',
        'provider = "hashicorp/aws/secondary"',
        'version = "secondary"',
        'source = aws.secondary',
        'The provider meta-argument selects the aliased configuration. An alias is neither a registry source path nor a version; source/version belong to dependency declarations, not this resource selection.'),
    question('o2d', 'A real cloud object is bound in state at example_depot.main. Someone deletes the local state file without running a destroy. What follows?',
        'The binding is lost, while the remote object may still exist.',
        'The provider automatically deletes the remote object on the next shell command.',
        'The configuration contains enough identity information to guarantee automatic adoption.',
        'The deleted file becomes a permanent lock that prevents every future plan.',
        'Deleting state removes Terraform’s saved mapping; it is not a remote delete. The remaining object needs deliberate recovery or import with correct ownership, not an assumption that configuration will reconstruct every binding.'),
    question('o3a', 'A teammate proposes running apply before inspecting the change. Which sequence preserves an explicit review boundary?',
        'Write, initialize, validate, plan, inspect the proposal, then apply the approved change.',
        'Initialize, apply, inspect the old configuration, then produce a plan for the audit.',
        'Format, delete state, apply, then ask which account was selected.',
        'Write, generate a plan, declare success and omit execution observations.',
        'Review belongs before the mutation. Preparation and validation support planning, while the apply outcome is separate evidence collected after authorized execution.'),
    question('o3b', 'A fresh working directory references a local child module and a provider requirement. What is terraform init responsible for?',
        'Preparing backend and module/provider dependencies for subsequent operations.',
        'Applying every declared resource with its default variable values.',
        'Submitting the configuration for an HCP apply regardless of its backend.',
        'Converting every module input into a globally visible root variable.',
        'Initialization prepares the working directory’s backend and dependencies. It does not create configured resources, choose a remote execution workflow automatically or change module scoping.'),
    question('o3c', 'terraform validate succeeds after initialization. The target cloud quota has not been checked. Which conclusion is supported?',
        'The configuration passed internal validation; quota and apply success remain unverified.',
        'The selected account has enough quota because validate reserves the requested capacity.',
        'The next apply cannot fail because validate exercised every provider operation.',
        'All resource values are known because validation replaces unknown values.',
        'Validate checks configuration consistency against available schemas. It does not reserve remote capacity, perform the apply or turn apply-time values into observations.'),
    question('o3d', 'A supplied plan says a database resource must be replaced. The final instance count stays one. What should the reviewer focus on?',
        'The delete/create actions and their cause, including data-loss implications.',
        'Only the final count, because one instance means no destructive operation.',
        'Only formatting, because replacement preserves the address’s physical identity.',
        'The old plan summary, because the current action cannot change after validation.',
        'Replacement is destructive even if the final count and address look familiar. Inspect the proposed operations and why they are necessary before authorizing them.'),
    question('o3e', 'You reviewed local plan file review.tfplan. What is the relevant behavior of terraform apply review.tfplan?',
        'It executes that saved proposal without the usual new-plan approval prompt, unless validity checks reject it.',
        'It always creates a different plan from the latest source and asks which one to choose.',
        'It only prints the saved plan and can never change state.',
        'It silently rewrites the saved plan to include edits made after planning.',
        'A saved-plan apply uses the recorded decisions and skips interactive plan approval. Review the exact file first; stale state can cause rejection, and subsequent source edits do not rewrite the file.'),
    question('o3f', 'The local lab still has a managed terraform_data instance. Which sequence produces meaningful cleanup evidence?',
        'Review a destroy plan, apply it, then check that this lab’s state list is empty.',
        'Delete main.tf and describe the absence of configuration as destruction.',
        'Remove the state file and conclude that every managed object was destroyed.',
        'Run fmt -check and treat exit zero as confirmation of cleanup.',
        'A completed destroy followed by a scoped state inspection demonstrates local cleanup. Deleting files or formatting provides no execution evidence. Remote labs would also require checks appropriate to their actual assets.'),
    question('o3g', 'A CI job must detect inconsistent HCL formatting without rewriting files. Which command fits that purpose?',
        'terraform fmt -check',
        'terraform validate -json',
        'terraform plan -refresh-only',
        'terraform state list',
        'fmt -check reports formatting differences without editing the configuration. Validation, refresh planning and state inspection answer different questions and cannot replace a style check.'),
    question('o4a', 'A data source reads an existing network ID and a resource uses it to create a service. Who manages the network lifecycle in this configuration?',
        'The data source only reads it; that read does not adopt the network as a managed resource.',
        'The dependent service automatically takes ownership of the queried network.',
        'The network becomes managed when its ID is copied into an output.',
        'The backend takes ownership because the read result is recorded in state.',
        'A data query supplies information without declaring ownership of that object’s lifecycle. Referencing or recording its ID does not authorize destroying it.'),
    question('o4b', 'A local resource exposes the computed attribute output.name. Which output expression preserves its value and dependency relationship?',
        'value = terraform_data.release.output.name',
        'value = "terraform_data.release.output.name"',
        'value = "release.output.name"',
        'value = var.terraform_data.release.output.name',
        'The direct resource reference evaluates the attribute and communicates the dependency. Plain quoted text is a literal, and the var namespace cannot be used to invent a resource reference.'),
    question('o4c', 'A child module declares input name and exports output display_name. Which root expression reads the result of module call label?',
        'module.label.display_name',
        'var.label.display_name',
        'local.label.output.display_name',
        'output.label.var.name',
        'A child module exposes results through its declared outputs, accessed as module.<call>.<output>. Inputs, locals and root output declarations use different scopes.'),
    question('o4d', 'names = ["elm", "cedar", "elm"]. The next expression is toset(names). Which property must a consumer account for?',
        'Duplicates are removed and the original list order is not a promised set property.',
        'Both elm entries remain because all Terraform collections retain duplicates.',
        'The set becomes an object with attributes named zero, one and two.',
        'The set retains a count of how many times each name appeared.',
        'Sets represent unique elements without preserving the input list’s ordering contract. They do not provide duplicate counts or turn positions into named object attributes.'),
    question('o4e', 'What is the result of [for name in ["elm", "cedar"] : upper(name)]?',
        '["ELM", "CEDAR"]',
        '["ELMCEDAR"]',
        '{ "elm" = 0, "cedar" = 1 }',
        '["CEDAR", "ELM"]',
        'The for expression transforms each element using upper while retaining this list’s iteration order. It neither creates a map nor sorts the names.'),
    question('o4f', 'Resource B directly references resource A’s ID. There is no hidden dependency. What is the clearest dependency declaration?',
        'Keep the direct reference; Terraform can infer this dependency from it.',
        'Replace the reference with a copied literal and depend on command execution order.',
        'Add depends_on to every resource so the graph becomes a complete chain.',
        'Use sensitive = true on the ID to require A to finish first.',
        'A reference carries the data relationship and the implicit dependency. Explicit depends_on is for a dependency not expressed by values; indiscriminate ordering and display sensitivity are not substitutes.'),
    question('o4g', 'The module must reject replicas = 0 before an operation. Which mechanism directly expresses an input bound of one through three?',
        'A variable validation condition with a useful error message.',
        'A check block whose failed assertion is only a warning.',
        'A sensitive flag on replicas to hide the invalid value.',
        'A formatting rule that aligns the replicas assignment.',
        'Input validation can reject the invalid value with actionable feedback. A warning-only check, presentation flag or formatting rule does not enforce this pre-operation input requirement.'),
    question('o4h', 'A real password is marked sensitive and hidden in ordinary CLI output. What is still required?',
        'Protect state, saved plans and logs because display redaction does not universally omit persisted values.',
        'Commit the state freely because sensitive encrypts every occurrence.',
        'Fetch it from Vault once so all later state snapshots automatically omit it.',
        'Rename the output so JSON consumers can no longer access the value.',
        'Sensitivity is primarily a display and propagation property. Ordinary persisted arguments can still retain secrets, including values read from a secret manager. Storage, access and retention controls remain necessary.'),
    question('o5a', 'A child module is stored at ./modules/label inside the checked-out project. Which source identifies it?',
        'source = "./modules/label"',
        'source = "hashicorp/label/local"',
        'source = module.label',
        'source = var.module_source with no declared value',
        'A relative filesystem source identifies the reviewed local directory. A registry-style address refers elsewhere, and module source selection is not a reference to an already instantiated module output.'),
    question('o5b', 'The root defines variable name = cedar. The child also declares input name but the call passes no argument and the child has no default. What happens?',
        'The required child input is missing; the root value is not inherited by name.',
        'The child automatically reads the identically named root variable.',
        'The child uses the module call label as its input value.',
        'The backend copies every root local into the child input scope.',
        'Module inputs are explicit interfaces. Shared names do not create inheritance; the caller must pass the required argument or the child must define an appropriate default.'),
    question('o5c', 'The root calls module label and wants its declared display_name output. Which change uses the module interface correctly?',
        'Add a root output whose value is module.label.display_name.',
        'Read the child’s internal local directly as local.label.display_name.',
        'Copy the child’s state JSON into the root variable defaults.',
        'Rename the child resource to a root resource address without a state plan.',
        'A declared child output is the supported value interface. Reaching into locals, copying state or renaming addresses bypasses that contract and can damage maintainability or ownership.'),
    question('o5d', 'A team pins providers in .terraform.lock.hcl but uses a Git module’s moving main branch. What remains unpinned?',
        'The module code; use a reviewed immutable ref because the provider lock does not lock modules.',
        'Nothing; the dependency lock records the full Git module source tree.',
        'Only the module’s output names, which are downloaded separately.',
        'Only Terraform state, which should be added to the dependency lock.',
        'The lock file selects provider dependencies. Pin registry modules using their version argument or Git modules through a reviewed source ref; a moving branch can change independently.'),
    question('o6a', 'A fresh configuration has no backend block. Where does the default backend keep its state for the usual default workspace?',
        'In a local state file in the working directory.',
        'In a newly created HCP Terraform organization.',
        'Inside the provider dependency lock file.',
        'In the resource’s source-code comments.',
        'The default local backend writes local state, normally terraform.tfstate for the default workspace. This is separate from dependency selections and does not provision hosted collaboration.'),
    question('o6b', 'Run B reports a lock held by Run A, which may still be applying. What is the best next step?',
        'Inspect the lock holder and coordinate or wait before attempting another write.',
        'Disable locking and retry B while A may still be writing.',
        'Force-unlock immediately because a second run has priority.',
        'Delete the state file so both runs start with empty bindings.',
        'The lock protects concurrent state writers. Determine whether the holder is active before recovery; force-unlock is for a verified abandoned lock under an approved scope.'),
    question('o6c', 'A team changes its backend configuration and needs to move the existing state. Which distinction matters during initialization?',
        'init -migrate-state attempts migration; init -reconfigure alone does not establish that the old state was copied.',
        'init -reconfigure always copies state while init -migrate-state only formats HCL.',
        'Changing the backend block already copies state before init runs.',
        'Any backend change is safe without checking destination permissions or source state.',
        'Migration is an explicit operation with source, destination, backup and verification needs. Reconfiguration changes initialization assumptions rather than proving state transfer.'),
    question('o6d', 'Configuration says blue; an authorized outside change makes the real value green. A refresh-only apply records green. Configuration still says blue. What can the next normal plan propose?',
        'Restoring blue, because refresh-only did not rewrite the desired configuration.',
        'Nothing, because refresh-only permanently accepts every later outside change.',
        'Deleting the configuration file because its value is now obsolete.',
        'Importing every resource again because refresh-only erases their identities.',
        'Refresh-only reconciles recorded observations, not authored intent. To retain the authorized green value, update configuration appropriately and review a new normal plan.'),
    question('o7a', 'An existing object is imported successfully into the intended address. The next normal plan proposes replacement. What should the operator do?',
        'Inspect and reconcile configuration differences before approving any replacement.',
        'Apply immediately because import guarantees the replacement is harmless.',
        'Delete state because imported objects must never appear in a plan.',
        'Assume the import created a second object and destroy both without inspection.',
        'Import binds identity but does not prove the authored arguments match the existing object or desired intent. The subsequent plan is the place to review proposed changes, including destructive ones.'),
    question('o7b', 'You need to see which addresses are managed in this lab’s selected state without changing them. Which command fits?',
        'terraform state list',
        'terraform state rm',
        'terraform apply -replace=terraform_data.release',
        'terraform init -migrate-state',
        'state list reads managed addresses in the selected state. Removal, replacement and migration change bindings or resources and are not read-only inventory commands.'),
    question('o7c', 'A narrowly scoped provider error needs more detail. Which diagnostic approach preserves useful evidence with a bounded exposure?',
        'Enable logging for the approved reproduction, keep the log private, then disable logging and apply the retention policy.',
        'Enable maximum logging indefinitely and paste the entire file into a public issue.',
        'Treat a debug log as a credential-free substitute for reviewing the failed run.',
        'Set TF_LOG_PATH alone and assume it enables the required diagnostic level.',
        'Diagnostic logs can contain sensitive data. Scope collection to the incident, protect the artifact and disable logging afterwards; logs neither sanitize secrets nor repair state.'),
    question('o8a', 'A supplied HCP packet shows a successful speculative plan for a pull request. What execution claim is supported?',
        'The proposal was evaluated; a completed infrastructure apply is not established.',
        'Every proposed resource was created because the plan status succeeded.',
        'The workspace must already be in local execution mode.',
        'The learner has passed a live provider verification because the packet includes a plan.',
        'A speculative plan is a preview, not an apply. Here even that plan is supplied evidence rather than a run the learner personally executed.'),
    question('o8b', 'An organization uses a classic Sentinel hard-mandatory policy check, with no policy-set override enabled, to block an unapproved public endpoint. The plan fails that check. Which response preserves the stated control?',
        'Repair the configuration or rule through the authorized governance process before obtaining an allowable run.',
        'Treat the failure as an advisory warning and apply the unchanged plan.',
        'Disable the policy silently so the run can show green.',
        'Assume a successful format check overrides the policy decision.',
        'A mandatory policy is intended to block noncompliant changes. Format checks do not supersede it; the specified classic hard-mandatory check without override support blocks this run.'),
    question('o8c', 'Cedar needs separate state and permissions for networking and applications, grouped for team organization. Which HCP design expresses that?',
        'Two workspaces grouped in a project, with deliberate access and output-sharing rules.',
        'Two CLI workspace names alone, treated as independent account security boundaries.',
        'One project label that automatically creates a single combined state for all teams.',
        'One shared state with every team given apply access because project membership requires it.',
        'HCP workspaces separate configuration/state/run contexts and projects organize them. Access and sharing remain deliberate; CLI named states are not equivalent security boundaries.'),
    question('o8d', 'A VCS-connected HCP workspace plans the repository root, but the intended configuration is in environments/dev. What should be checked before approving a run?',
        'The workspace repository, branch and working-directory integration settings for the exact commit.',
        'Only the laptop’s current directory, because remote runs inherit it automatically.',
        'Only the state filename, because it selects the repository subdirectory.',
        'Only the execution mode, because it also selects the repository subdirectory.',
        'The VCS workspace configuration determines the source and working directory used remotely. A local shell path or display title does not repair an incorrect integration target.'),
]

EXTRA = {
    'check-iac': [
        question('o1a', 'A review note says “the desired replicas changed from two to three.” The only attached artifact is a Git diff. Which label fits this evidence?',
            'A proposed change to configured intent.', 'An observed three-replica deployment.', 'A completed state migration.', 'A successful provider authentication check.',
            'The Git diff records a change in desired configuration. It contains no apply result or service observation, so execution and access claims are unsupported.'),
        question('o1c', 'One Terraform project configures a hosted database and an unrelated DNS service. A DNS API failure follows a successful database update. Which assumption would be unsafe?',
            'Assuming Terraform automatically rolled back the completed database update.', 'Inspecting which operations completed before the error.', 'Reviewing a fresh plan after repairing the DNS problem.', 'Checking the DNS provider’s separate credentials.',
            'A cross-provider apply is not a distributed transaction. Completed operations can remain after a later failure, so inspect the actual state and review recovery.'),
    ],
    'check-fundamentals': [
        question('o2a', 'The provider lock selects an allowed patch. A teammate wants to try a newer allowed patch deliberately. Which action belongs in a reviewed dependency change?',
            'Run init -upgrade, inspect the lock difference and review the resulting plan.', 'Delete state to make the provider reinstall itself.', 'Rename the provider alias and assume a newer plugin was installed.', 'Apply the old saved plan to test the new dependency selection.',
            'init -upgrade explicitly reconsiders dependency selections within constraints. Inspect the new selection and a fresh plan; aliases and state deletion are not dependency upgrade mechanisms.'),
        question('o2d', 'A stored state entry says the remote label is blue. Nobody has refreshed it since yesterday. Which statement is justified?',
            'Blue is the recorded value, but a current remote observation is still needed.', 'The remote label cannot have changed because Terraform owns it.', 'Reading state automatically restores the remote label to blue.', 'The saved value proves today’s service request will succeed.',
            'State records the last known attributes and bindings. External edits or service failures can occur later; reading a saved value neither refreshes nor repairs the remote object by itself.'),
    ],
    'check-workflow': [
        question('o3c', 'A file is consistently formatted but contains a reference to an undeclared variable. What should the team use to check that internal configuration error?',
            'Initialize as needed and run terraform validate.', 'Accept fmt -check success as full validity.', 'Destroy the existing resources to remove the reference.', 'Upload the dependency lock as a replacement for the variable declaration.',
            'Formatting and validation are distinct. Validate can identify an undeclared reference using the prepared configuration, without requiring a destructive operation.'),
        question('o3e', 'A saved plan is rejected because the state changed after planning. What is the appropriate response?',
            'Inspect the intervening change, create a fresh plan and review it before applying.', 'Edit the binary plan to remove its state-version check.', 'Force the old plan through by deleting the current state.', 'Treat the rejection as successful execution because the old plan was reviewed.',
            'The saved proposal no longer matches its expected state. Regenerate and review against the actual current situation; bypassing the safeguard can invalidate both ownership and the review.'),
    ],
    'check-configuration': [
        question('o4f', 'A service requires a permission binding, but no resource argument references that binding. The dependency is real and otherwise invisible in expressions. What may express it?',
            'A targeted depends_on on the permission binding.', 'Sorting the two blocks alphabetically in the file.', 'Changing the permission resource name to come first.', 'Marking the service output sensitive.',
            'depends_on can express a genuine hidden dependency. File order and names do not define Terraform’s execution graph, and sensitivity controls disclosure rather than ordering.'),
        question('o4h', 'A team replaces a hardcoded password with a Vault lookup, then assigns the retrieved value to an ordinary persistent resource argument. Which review concern remains?',
            'The secret can still be retained in state or plan data through that argument.', 'Vault turns every persistent Terraform argument into an ephemeral argument.', 'The provider no longer needs permission because Vault issued the value.', 'The state file can now be committed without any access review.',
            'Secret retrieval and Terraform persistence are separate boundaries. A secret manager can improve issuance and rotation, while ordinary state/plan paths still need protection.'),
    ],
    'check-modules': [
        question('o5b', 'A child module computes local.prefix. The parent needs the computed value. What is the maintainable interface change?',
            'Add a child output for the value and read it through the module call.', 'Read local.child.prefix directly from the root.', 'Make all root variables implicitly global to child modules.', 'Copy the child’s internal state file into the parent source directory.',
            'A declared output exposes a stable interface while keeping implementation locals private. Global inheritance and direct state-file coupling are not the module value contract.'),
        question('o5d', 'A registry module upgrade changes resource addressing. The proposed plan includes replacement. What belongs before apply?',
            'Review the module change and its migration guidance, then reconcile and review the resource plan.', 'Assume semantic version numbering guarantees no state impact.', 'Delete the dependency lock to preserve existing resource addresses.', 'Rename the root output to suppress the replacement plan.',
            'Module upgrades can alter addresses and behavior. Review migration implications and current state; dependency-lock deletion and output names do not preserve those bindings.'),
    ],
    'check-state': [
        question('o6b', 'A lock appears abandoned after a workstation crash. What evidence is needed before a scoped force-unlock recovery?',
            'Confirmation that the identified lock is yours to recover and no writer remains active.', 'Only proof that another teammate wants to run apply now.', 'A passing format check on the configuration.', 'A smaller planned resource count than the interrupted run.',
            'Recovery must not allow two active writers. Confirm the lock identity and absence of an active process under the approved ownership boundary before using a recovery command.'),
        question('o6d', 'The approved desired label is blue, but an unauthorized outside edit changed it to red. Which workflow restores the approved intent?',
            'Review a normal plan that restores blue, then authorize and verify that change.', 'Apply refresh-only and assume it changes the service back to blue.', 'Remove the binding from state so the red object is destroyed.', 'Add ignore_changes to hide all future label differences without an ownership decision.',
            'A normal plan compares observed reality with desired configuration and can propose restoration. Refresh-only records observations; forgetting a binding or hiding differences does not perform the requested repair.'),
    ],
    'check-maintenance': [
        question('o7a', 'The object proposed for import is already managed by another team’s Terraform state. What is the first necessary step?',
            'Coordinate ownership and migration before attempting to bind the same object again.', 'Import it immediately because two states automatically share a lock.', 'Delete the other team’s state to avoid duplicate addresses.', 'Use a new local resource name and assume ownership duplication is solved.',
            'Two independent states managing one real object can conflict. Resolve the ownership and migration plan explicitly; changing an address does not resolve shared real-world identity.'),
        question('o7c', 'A private diagnostic log captured the relevant failure. The investigation is complete. What should happen to logging and the artifact?',
            'Disable the logging variables and handle the private file under its retention policy.', 'Keep verbose logging permanently enabled for every future run.', 'Attach the unredacted log to the public course result for completeness.', 'Unset TF_LOG_PATH but leave TF_LOG enabled, assuming all logging has stopped.',
            'Logs may contain sensitive operational values. Stop unnecessary collection and retain or remove the private artifact deliberately; it is neither public learning evidence nor a dependency lock.'),
    ],
    'check-hcp': [
        question('o8a', 'A remote HCP run has permission to start but cannot authenticate to the target provider. Which missing boundary is most relevant?',
            'The workspace’s approved provider credential configuration.', 'The operator’s HCP user token copied into an AWS access-key field.', 'Changing only the execution mode while leaving provider credentials absent.', 'Renaming the HCP workspace without changing its credential configuration.',
            'HCP access and target-provider authentication are distinct. A run needs approved provider credentials in its actual execution environment; local display or naming changes do not grant that access.'),
        question('o8c', 'Two HCP workspaces are placed in one project. What should a reviewer avoid assuming?',
            'That their state is merged and every project member automatically has unrestricted apply access.', 'That the project provides an organizational grouping.', 'That workspace-specific configuration can remain distinct.', 'That access and state-sharing decisions need explicit review.',
            'A project groups workspaces; it does not inherently merge state or justify unrestricted permissions. Review the actual access and sharing configuration.'),
    ],
    'cumulative-check': [
        question('o1b', 'A release review needs to reconstruct why dev and production differ. Which artifact set best supports that reasoning?',
            'The reviewed module revision, explicit environment inputs and corresponding plans.', 'Only a screenshot of the latest production console.', 'Only the most recent engineer’s shell history.', 'A shared state file copied between the two environments.',
            'Versioned shared code plus explicit inputs explains both common intent and controlled differences. A screenshot or history is incomplete, and copying state risks wrong object bindings.'),
        question('o2c', 'Two regions use aliases of the same provider source in one root configuration. Which dependency statement is accurate?',
            'They use one compatible selected plugin version with separate configurations.', 'Every alias requires a different provider plugin version.', 'Aliases remove the need to declare a provider source.', 'The backend chooses a region for each alias from the state filename.',
            'Aliases distinguish configurations of a provider, not independently selected versions of the same source within this configuration. Region and credentials remain configuration concerns.'),
        question('o3d', 'The plan shows 1 to add and 1 to destroy at the same resource address. What does the review need to determine?',
            'Whether the replacement and its destructive consequences are intended.', 'Whether the final count is unchanged, which alone proves safety.', 'Whether fmt aligned the resource block, which authorizes replacement.', 'Whether the old object should be forgotten without deletion to conceal the change.',
            'A replacement has a destructive part even when the final count is unchanged. Inspect the reason and consequences before deciding whether the operation is appropriate.'),
        question('o4g', 'A team needs to block invalid input, but implements only a warning check. What is the relevant correction?',
            'Use an input validation or appropriate blocking condition that enforces the stated requirement.', 'Hide the warning with sensitive so invalid input becomes valid.', 'Treat every warning check as equivalent to a failed precondition.', 'Move the check into a comment so the plan proceeds quietly.',
            'The consequence must match the requirement. Warning checks do not supply the same blocking behavior as input validation or an appropriate precondition.'),
        question('o5d', 'A Git module source is pinned to a reviewed commit. A newer commit is proposed. What should be reviewed with the source change?',
            'The module behavior/interface changes and a fresh plan against current state.', 'Only the repository title because commit pins guarantee compatibility.', 'Only the provider checksum because it covers all module source bytes.', 'Only the output description because resource behavior cannot change in modules.',
            'An immutable pin controls which code is used, not whether a new version is compatible. Inspect the diff and the proposed infrastructure/state consequences.'),
        question('o6c', 'A new remote backend has been configured, but there is no record of migration or destination readback. What can the team claim?',
            'The desired backend settings were changed; successful state transfer is not established.', 'All historical bindings were copied because the block exists.', 'The local state was destroyed as part of editing HCL.', 'Remote locking is guaranteed for every backend without checking its capabilities.',
            'Configuration expresses intent. Migration and readback are separate operations, and backend locking support must be checked for the chosen implementation.'),
        question('o7b', 'terraform state list is empty in directory A, while the team expected objects in directory B. What is the first useful check?',
            'Confirm the selected working directory, backend and workspace before concluding objects are absent.', 'Declare the whole provider account empty.', 'Import all known objects into A without checking ownership.', 'Delete directory B because A already proved cleanup.',
            'State inventory is scoped to a selected configuration/backend/workspace. An empty list there does not inventory an account or justify destructive actions elsewhere.'),
        question('o8d', 'A CI system must submit configurations and manage HCP runs without a VCS event. Which workflow is designed for that integration?',
            'An authorized API-driven workflow with configuration versions and run controls.', 'A speculative pull-request plan treated as an unconditional apply.', 'A CLI-driven workflow assumed to accept configuration-version API uploads without an API integration.', 'A VCS-driven workflow with no repository event or configuration submission.',
            'API-driven integration explicitly submits configuration versions and controls runs under permissions. Speculative previews and naming conventions do not implement this workflow.'),
    ],
    'integrated-capstone': [
        question('o1a', 'Cedar packet C17 is fictional. Its planned release R17 contains a Git change to label green and an unexecuted plan. No R17 apply result is supplied. Which release note is accurate?',
            'The desired change and proposal are recorded; deployment is still unverified.', 'The green release has been observed running in the provider account.', 'The plan proves every service health check passed.', 'The Git commit guarantees all remote labels match green.',
            'R17 provides intent and a proposal only. No R17 execution or health observation is supplied, so a deployment claim would exceed that evidence. The separate D17 refresh-only result does not establish an R17 deployment.'),
        question('o2a', 'C17 requires ~> 5.20.0 for its illustrative external provider; its lock selects 5.20.2. A reviewer proposes 6.0.0 without changing the requirement. What should happen?',
            'Reject that dependency selection as outside the declared constraint and review any intended constraint change separately.', 'Accept it because major versions always satisfy a patch constraint.', 'Delete the state so the unsupported version becomes compatible.', 'Rename the provider alias to make 6.0.0 a 5.20 patch.',
            'The declared range excludes 6.0.0. A deliberate major-version change needs a reviewed requirement and compatibility plan; state deletion and alias names do not alter version semantics.'),
        question('o3d', 'C17’s supplied plan replaces a managed depot because its location differs. The count remains one after apply. Which decision follows from that evidence?',
            'Stop to review the intended location and replacement consequences before authorization.', 'Approve automatically because the net count is zero.', 'Treat replacement as a formatting-only change.', 'Record cleanup as completed even though no apply has run.',
            'A replacement can destroy the existing object. The unchanged final count does not establish safety, and no execution or cleanup has been observed in this packet.'),
        question('o4h', 'C17 marks its fictional token output sensitive and includes a saved plan. The team wants to share the plan publicly. What is the correct review decision?',
            'Keep the plan private; redacted terminal display does not prove the artifact omits sensitive data.', 'Share it because sensitive encrypts all saved plans.', 'Share it after renaming the output, which removes all stored values.', 'Assume using Vault would make every existing plan safe to publish.',
            'The disclosure decision concerns the artifact, not its ordinary terminal rendering. State and saved plans can retain values despite sensitivity flags or secret-manager retrieval.'),
        question('o5c', 'C17’s root calls module label. The child exposes display_name and keeps prefix as an internal local. Which root expression respects that interface?',
            'module.label.display_name', 'local.label.prefix', 'var.label.prefix', 'terraform_data.label.local.prefix',
            'The module’s declared output is the supported cross-module interface. Internal locals and invented root resource paths are not accessible through those alternative expressions.'),
        question('o6d', 'C17’s separate legacy-label finding D17 still configures blue. Its supplied observation says green, and a refresh-only apply is recorded as updating state. Which remaining action accepts green as desired intent?',
            'Update configuration to green and review the next normal plan.', 'Assume refresh-only rewrote the HCL to green.', 'Forget the binding so Terraform can create a duplicate.', 'Add a blanket ignore_changes rule without an ownership review.',
            'The supplied refresh-only result reconciles recorded state. Configuration still expresses blue until deliberately changed; accepting the outside edit requires that separate intent decision.'),
        question('o7a', 'C17 proposes importing depot-47, but another team’s state already manages it. What is the release blocker?',
            'Ownership must be coordinated before a second state can safely adopt the same object.', 'The new resource address needs a shorter name before two owners can write concurrently.', 'A new backend filename is sufficient to give both states independent ownership.', 'Successful import alone proves the first owner has released the object.',
            'A distinct local address does not make an already managed remote object safe for a second independent owner. Agree and verify the ownership transition before import.'),
        question('o8a', 'C17’s HCP packet identifies a speculative plan from a pull request. A mandatory policy failed, and no apply exists. What should the learner record?',
            'A blocked proposal requiring remediation and a separately authorized applyable run.', 'A successful deployment because Terraform generated a plan.', 'Verified live skill because the supplied packet uses an HCP workspace.', 'Completed cleanup because no successful apply is shown.',
            'The packet supports a blocked proposal, not deployment, live learner execution or cleanup. Remediation and a later approved applyable run would be distinct events.'),
    ],
}

CAPSTONE_PACKET = '''Cedar Workshop release C17 — fictional review packet, not a live deployment.

The requested release R17 changes the planned depot label to green. The Git change and proposed plan exist; no general apply result is supplied. An illustrative external provider requirement is ~> 5.20.0 with 5.20.2 selected in the lock. A proposed 6.0.0 upgrade has not changed that requirement. One depot replacement is planned because its location differs, despite the final instance count staying one.

The token output is marked sensitive and a saved plan is present. The root calls a label module exposing display_name; prefix is internal. In the separate legacy-label drift finding D17, the configuration still says blue, the observed label is green and a supplied refresh-only result records green in state. Import candidate depot-47 is already managed by another team. The HCP preview is a speculative pull-request plan that failed a mandatory policy; no apply is recorded.

Review each criterion using only these stated facts and the relevant Terraform semantics. Some findings intentionally block release. Select one best response per question. A high score establishes decisions about this packet, not that you performed an import, deployed a cloud service or configured HCP. The course’s server controls the ten-minute form deadline. Repeating the same packet is familiar-material practice.

Unscored reflection after reviewing the feedback: write a short go/no-go release recommendation, name the unresolved blockers and identify the evidence needed to clear each one. This reflection is not saved or graded by the app.'''


# Concrete inspect-only configurations complement the executable built-in labs.
EXAMPLES = {
    'provider-boundaries': (['random-id', 'aws-bucket'], '''Inspect only; do not initialize or apply this external-provider configuration. It requires separate provider/cloud authorization. The example declares two different plugin sources as well as an alias of one of them:

terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.20.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6.0"
    }
  }
}
provider "aws" {
  region = "us-east-1"
}
provider "aws" {
  alias  = "secondary"
  region = "us-west-2"
}
resource "random_id" "suffix" {
  byte_length = 4
}
resource "aws_s3_bucket" "archive" {
  provider = aws.secondary
  bucket   = "cedar-demo-${random_id.suffix.hex}"
}

random_id uses the random plugin and has no AWS region. aws_s3_bucket uses the AWS plugin's secondary configuration. The bucket expression references the random result, so Terraform also infers that dependency. These are two providers; the two AWS blocks alone would still be one provider source with two configurations. The version pins describe this teaching snapshot, not a recommendation to deploy these historical provider releases today. No provider install or bucket creation is performed by the course.'''),
    'values-references': (['aws-bucket', 'aws-bucket-data'], '''Inspect-only contrast; both AWS declarations below would need separately approved provider access. They are not part of the executable local lab:

data "aws_s3_bucket" "existing" {
  bucket = "cedar-existing-example"
}
resource "aws_s3_bucket" "managed" {
  bucket = "cedar-managed-example"
}

data.aws_s3_bucket.existing.id queries an existing bucket. aws_s3_bucket.managed.id refers to a managed lifecycle. Using the first ID in another resource does not turn the queried bucket into the second kind.

Concrete values and access: for map(string) { dev = "blue", prod = "green" }, value["prod"] is green. For object({ name = string, replicas = number }) { name = "cedar", replicas = 2 }, value.replicas is the number 2. For tuple([string, number]) ["cedar", 2], value[1] is 2. A list(number) permits a varying number of numbers; that tuple fixes two positions with different types.

Root input examples for variable label: TF_VAR_label=blue supplies an environment value; terraform.tfvars can contain label = "green"; release.tfvars can contain label = "gold" and is selected with terraform plan -var-file=release.tfvars. For local CLI runs, a default is overridden by the environment, then terraform.tfvars/terraform.tfvars.json, then automatically loaded .auto.tfvars files in lexical order, then command-line -var/-var-file assignments in their supplied order. Later higher-precedence assignments win. In this example, the explicit file selects gold. A child module still receives inputs only through its call. HCP workspace variable precedence is its own documented workflow; do not infer it from this local example.'''),
    'expressions-conditions': (['dynamic'], '''A conditional expression such as var.environment == "prod" ? 3 : 1 chooses the number 3 for prod and 1 otherwise. In an appropriate resource that accepts repeated ingress blocks, the following inspect-only fragment produces two nested blocks, not two separate resource instances:

dynamic "ingress" {
  for_each = [443, 8443]
  content {
    from_port = ingress.value
    to_port   = ingress.value
    protocol  = "tcp"
    cidr_blocks = ["192.0.2.0/24"]
  }
}

The fragment requires a resource schema with those nested arguments and is not an executable course lab. A resource-level for_each instead creates separately addressed resource instances. A dynamic block cannot generate meta-argument blocks such as lifecycle.

Input validation syntax, also demonstrated by the local module:

variable "replicas" {
  type = number
  validation {
    condition     = var.replicas >= 1 && var.replicas <= 3
    error_message = "Use one through three replicas."
  }
}

An inspect-only resource condition can be placed in lifecycle:

lifecycle {
  precondition {
    condition     = var.replicas >= 1
    error_message = "A positive replica count is required."
  }
  postcondition {
    condition     = self.output != null
    error_message = "The stored output must be present."
  }
}

The postcondition example belongs to a terraform_data resource with an output attribute; it is not a universal attribute name. It tests the resulting value, whereas the precondition tests an assumption for the operation. By contrast, this check expresses an advisory assertion:

check "replica_advice" {
  assert {
    condition     = var.replicas <= 3
    error_message = "Review the replica budget."
  }
}

A check failure warns; it does not enforce the same blocking boundary. Choose validation/preconditions when rejection is required.'''),
    'backend-locking': (['backend-s3'], '''Inspect-only S3 backend for the Terraform 1.12 baseline. The identifiers are fictional. Do not initialize this block or provision the bucket as part of this course:

terraform {
  backend "s3" {
    bucket       = "cedar-state-example"
    key          = "training/dev/terraform.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}

The bucket must already exist under separately approved ownership. key chooses the state object path; region locates the bucket. use_lockfile explicitly enables the S3 lock-file mechanism supported by this baseline. It is not syntax for every older CLI. Access needs the documented state-object and lock-object permissions, an approved credential mechanism and a recovery plan such as bucket versioning. Do not embed credentials in this block. A bucket = var.state_bucket reference would be invalid here because normal input variables are unavailable during backend initialization.

For an authorized migration, first back up and verify the existing state, confirm the exact source and destination and stop conflicting writers. Then an explicit terraform init -migrate-state can attempt the move. Verify the expected addresses and state at the destination before accepting the migration. terraform init -reconfigure has a different meaning and does not prove the old state was copied. These steps describe a future separately approved run; no remote migration has been performed.'''),
    'import-diagnose': (['aws-bucket'], '''Inspect-only import example for a separately approved AWS bucket whose exact identity and ownership have been checked. The name here is fictional:

resource "aws_s3_bucket" "archive" {
  bucket = "cedar-existing-example"
}
import {
  to = aws_s3_bucket.archive
  id = "cedar-existing-example"
}

The import block identifies the destination resource address and the provider-specific object ID. An authorized plan/apply would review and perform the import. The traditional CLI alternative, after writing the resource configuration, is terraform import aws_s3_bucket.archive cedar-existing-example. It binds the existing object; it does not mean the matching configuration was generated or the next plan is safe. Do not run either alternative in this course.

For the local built-in lab only, a scoped logging example is TF_LOG=DEBUG TF_LOG_PATH="$TF_LAB/debug.log" terraform -chdir="$TF_LAB" plan -no-color. This uses a private directory you created for the lab. TRACE, DEBUG, INFO, WARN and ERROR are supported levels. TF_LOG_PATH chooses the file; it does not enable logging without TF_LOG. A one-command environment assignment limits its lifetime. If you previously exported either variable, use unset TF_LOG TF_LOG_PATH afterwards. Inspect only the relevant sanitized information and remove the lab log after the exercise. Never apply this logging recipe to a real provider workspace without its own authorization.'''),
    'hcp-runs': (['cloud'], '''Inspect-only CLI integration example, using fictional organization and workspace names. It must not be added to the executable local labs:

terraform {
  cloud {
    organization = "cedar-example"
    workspaces {
      name = "training-dev"
    }
  }
}

Do not combine a cloud block with a backend block in the same configuration. For a separately approved CLI-driven remote run, the operator would choose an existing authorized organization/workspace and authenticate through an approved token mechanism in the terminal. Confirm workspace execution mode, Terraform version, variable values and provider credential configuration; initialize the association; submit a plan; inspect its source/input context and policy results; then approve an applyable run through the permitted workflow. A cloud block alone is not proof that any of these operations occurred.

For H1's VCS path, the settings packet instead specifies repository cedar/iac, branch main and working directory environments/dev. The authorized integration reads that path from commit c17. In the proposed corrected configuration, workspace variables must supply the declared environment inputs, and approved provider credentials must be configured and verified in the remote run environment before a new run. This is the repair plan for H1’s missing credential, not a second observation that the failed run already had one. A pull request previews a speculative plan; the applicable branch run must pass its controls and receive its required approval before an apply. Afterwards inspect the run result and planned outputs. These are ordered configuration and evidence requirements, not actions this course performs.'''),
}

for _lesson in LESSONS:
    if _lesson['id'] in EXAMPLES:
        _sources, _example = EXAMPLES[_lesson['id']]
        _lesson['sources'] += _sources
        _lesson['worked_example'] += '\n\n' + _example
    if _lesson['id'] == 'hcp-governance':
        _lesson['sources'] += ['sentinel', 'sentinel-results', 'sentinel-overrides']

SUPPLEMENTAL = [
    ('practice-provider-sources', question('o2c', 'Inspect the two-provider example: random_id.suffix feeds aws_s3_bucket.archive, which selects aws.secondary. Which dependency description is correct?',
        'Two plugin sources are required; secondary selects one AWS configuration.',
        'Three plugin sources are required because every alias is a separate provider.',
        'Only AWS is required because it consumes the generated random value.',
        'Only random is required because it appears first in the expression graph.',
        'The random and AWS resource types come from separate provider sources. An AWS alias chooses a configuration of that source, and a data dependency does not eliminate either plugin requirement.')),
    ('practice-backend-config', question('o6c', 'The inspect-only S3 backend has bucket, key, region and use_lockfile settings. A teammate changes bucket to var.state_bucket. What is the issue?',
        'Normal input variables are unavailable in backend initialization settings.',
        'A variable reference automatically creates the bucket before initialization.',
        'use_lockfile permits variable references in all other backend arguments.',
        'The key setting makes the bucket argument optional for this backend.',
        'Backend initialization precedes ordinary configuration expression evaluation. Supply approved backend settings through its supported mechanisms; a normal var reference is not valid here.')),
    ('practice-import-binding', question('o7a', 'For the fictional existing bucket cedar-existing-example, which import-block pairing binds the declared resource address correctly?',
        'to = aws_s3_bucket.archive; id = "cedar-existing-example"',
        'to = "cedar-existing-example"; id = aws_s3_bucket.archive',
        'to = var.bucket_name; id = "aws_s3_bucket.archive"',
        'to = data.aws_s3_bucket.existing; id = "archive"',
        'The to field names the managed resource address and id supplies the provider-specific existing object identity. A data query or reversed pairing does not express this resource adoption.')),
    ('practice-log-enablement', question('o7c', 'For an authorized local lab reproduction, TF_LOG_PATH points to a private file but TF_LOG is unset. Which change enables DEBUG logging for one plan command?',
        'Prefix that command with TF_LOG=DEBUG while retaining the private path.',
        'Rename the path to debug.log without setting a level.',
        'Export TF_LOG_PATH twice so the second assignment enables tracing.',
        'Set TF_LOG=OFF and assume the filename chooses the level.',
        'TF_LOG enables a supported logging level; TF_LOG_PATH selects where logs go. A scoped assignment limits collection to the chosen command, and the file still needs private handling.')),
    ('practice-input-precedence', question('o4c', 'A local CLI run has TF_VAR_label=blue, terraform.tfvars sets green, and -var-file=release.tfvars supplies gold. No later assignment exists. Which value is selected?',
        'gold', 'blue', 'green', 'The variable’s default regardless of these assignments',
        'For this local CLI sequence, the explicit variable file has higher precedence than the automatically loaded file and environment. HCP workspace precedence should be evaluated using that workflow’s separate rules.')),
    ('practice-object-access', question('o4d', 'A map labels is { dev = "blue", prod = "green" }; an object release is { name = "cedar", replicas = 2 }. Which pair reads the intended production label and replica count?',
        'labels["prod"] and release.replicas', 'labels[1] and release["count"]', 'labels.prod[0] and release.name', 'labels["green"] and release[2]',
        'The map is keyed by environment name and the object exposes a declared replicas attribute. Numeric positions, nonexistent attribute names and reversing key/value roles do not read these values.')),
    ('practice-dynamic-block', question('o4e', 'The supplied dynamic ingress fragment iterates over [443, 8443] inside one resource that supports ingress blocks. What does it generate?',
        'Two nested ingress blocks in that resource.', 'Two independently addressed resource instances.', 'Two provider configurations named after the port numbers.', 'A lifecycle meta-argument block for each port.',
        'A dynamic block expands supported repeatable nested blocks. Resource for_each is the mechanism for separately addressed instances, and dynamic blocks cannot generate meta-arguments such as lifecycle.')),
    ('practice-condition-boundary', question('o4g', 'A resource result must satisfy an invariant before dependent work proceeds. Which condition is designed to check that result rather than merely issue a check warning?',
        'A resource postcondition that evaluates the resulting attribute.', 'A check assertion assumed to block every apply on failure.', 'A formatting check applied to the condition’s indentation.', 'An input default that never inspects the resulting attribute.',
        'A postcondition can validate a resulting resource value and prevent dependent work on failure. Warning checks and defaults have different consequences and cannot be treated as the same boundary.')),
    ('practice-cloud-config', question('o8d', 'An inspect-only CLI integration has a cloud block naming organization cedar-example and workspace training-dev. Which addition conflicts with that configuration?',
        'A backend block in the same terraform configuration.', 'A required_version constraint for the CLI.', 'A required_providers declaration for the managed resources.', 'A root output exposing a nonsensitive module result.',
        'The cloud integration block and a backend block cannot be combined in the same configuration. Version/provider requirements and outputs serve separate purposes and are not inherently in conflict.')),
]
for _id, _question in SUPPLEMENTAL:
    QUESTIONS.append(dict(_question, id=_id))
