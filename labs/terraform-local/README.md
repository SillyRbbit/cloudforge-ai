# Terraform exercises on a disposable local filesystem

These three exercises use only the Terraform CLI's built-in `terraform_data` resource. They have no cloud provider plugins, provisioners, remote modules, remote backends or HCP connection. They do not create a server, bucket, account or cloud resource. Never add the course's inspect-only AWS/HCP examples to these directories.

Use the [course](../../docs/TERRAFORM_COURSE.md) for concepts and scored reasoning. Terminal observations are separate: the app does not ingest these files, authenticate their origin or award practical credit for running them. A quiz score does not establish CLI execution.

The exam outline specifies Terraform 1.12. The fixture constraint permits 1.6–1.12, and the retained verification runs used **1.6.6** and **1.12.2**, both on macOS arm64. Newer versions are deliberately outside this reviewed compatibility range. The ephemeral/write-only discussion is conceptual and is not tested by these fixtures.

## Create a fresh copy

From this checkout's root, choose one fixture: `lifecycle`, `modules-and-values`, or `sensitive-display`. Use a fresh directory for each. Do not point these commands at existing Terraform work.

```sh
TF_COURSE_ROOT="$PWD"
TF_BIN="$(command -v terraform)"
TF_LAB="$(mktemp -d /private/tmp/cloudforge-tf.XXXXXX)"
chmod 700 "$TF_LAB"
cp -R "$TF_COURSE_ROOT/labs/terraform-local/lifecycle/." "$TF_LAB/"
mkdir "$TF_LAB/empty-mirror"
cat > "$TF_LAB/terraform.rc" <<EOF
disable_checkpoint = true
provider_installation {
  filesystem_mirror { path = "$TF_LAB/empty-mirror" }
}
EOF
tf_local() {
  env -i PATH="$PATH" CHECKPOINT_DISABLE=1 TF_INPUT=0 \
    TF_CLI_CONFIG_FILE="$TF_LAB/terraform.rc" \
    "$TF_BIN" -chdir="$TF_LAB" "$@"
}
tf_local version
```

On platforms without `/private/tmp`, substitute a private temporary parent directory. The empty provider mirror prevents external provider downloads, and the command wrapper omits inherited Terraform arguments, variables and cloud credentials. It does not sandbox arbitrary Terraform code: use only these reviewed fixtures. If init requests an external provider, stop and inspect the copied files.

## 1. Lifecycle, planning and cleanup

Before each command, predict what it changes. `fmt -check`, `validate` and a plan answer different questions.

```sh
tf_local fmt -check -recursive
tf_local init -no-color
tf_local validate -no-color
tf_local plan -no-color -out=review.tfplan
tf_local show -no-color review.tfplan
```

Expected: one `terraform_data.release` creation, input `blue`, and an ID/output that may be known only after apply. Stop before apply if the address or resource type differs. A plan is still a proposal.

Apply the exact reviewed local plan deliberately. Saved-plan apply does not ask for the normal new-plan confirmation.

```sh
tf_local apply -no-color review.tfplan
tf_local plan -no-color -detailed-exitcode
tf_local state list
tf_local state show terraform_data.release
tf_local output label
```

Expected: apply completes, the next unchanged plan exits zero with no changes, the state contains `terraform_data.release`, and the output is `blue`. The ID is generated; do not compare it to a hard-coded example.

Inspect an update, apply it, then inspect a replacement without applying the replacement:

```sh
tf_local plan -no-color -var=label=green -out=update.tfplan
tf_local show -no-color update.tfplan
tf_local apply -no-color update.tfplan
tf_local plan -no-color -var=label=green -var=generation=2 -out=replace.tfplan
tf_local show -no-color replace.tfplan
```

Expected: changing input proposes an in-place update; changing `triggers_replace` proposes delete/create. The latter remains an unexecuted plan. The CLI variable values apply to that command, not a permanent default; a later normal plan without `-var=label=green` would propose restoring `blue`. This is an input difference, not observed remote drift.

## 2. Module interface and invalid input

Repeat the fresh-copy setup with `modules-and-values` instead of `lifecycle`. The copied local child module is at `modules/label`. Run `fmt -check -recursive`, `init` and `validate` through `tf_local`.

Try an invalid input before creation:

```sh
tf_local plan -no-color '-var=release={name="cedar",replicas=0}'
```

Expected: nonzero exit and “Choose an integer replica count from one through three.” This failure is intentional. The one-command value has not changed the default, so continue with a normal valid plan:

```sh
tf_local plan -no-color -out=review.tfplan
tf_local show -no-color review.tfplan
tf_local apply -no-color review.tfplan
tf_local output
tf_local state list
```

Expected: `display_name` is `CEDAR`, `replicas` is `2`, and the address is `module.label.terraform_data.label`. The root passes an object’s attributes to child inputs; the child's uppercase expression and outputs form the interface.

For an optional input experiment, plan with `'-var=release={name="elm",replicas=3}'`, inspect it, then apply that saved plan. Predict `ELM` and `3` before reading the outputs. Keep that observation separate from the earlier one. Destroy using the same root configuration when finished.

## 3. Redacted display is not omitted state

Repeat the fresh-copy setup with `sensitive-display`. Keep the fixed fictional value `demo-only-cedar`; never substitute a real token. Initialize, validate, plan, inspect and apply as above.

```sh
tf_local output
tf_local output -json
tf_local show -json
```

Expected: the ordinary output displays `<sensitive>`, while JSON includes the fictional value. The state also retains that value. This demonstrates a disclosure boundary with harmless data; it is not permission to publish real state or plan files. No secret manager, ephemeral value or write-only provider argument is exercised.

## Cleanup for every fixture

Use the same `TF_LAB` and wrapper belonging to that fresh copy. Review the addresses before applying:

```sh
tf_local plan -destroy -no-color -out=cleanup.tfplan
tf_local show -no-color cleanup.tfplan
tf_local apply -no-color cleanup.tfplan
tf_local state list
unset TF_LOG TF_LOG_PATH
```

Expected: one local instance is deleted and the final state list is empty. If any step fails, keep the directory for diagnosis and do not claim cleanup. Never delete state first as a substitute for a destroy. Once empty state is confirmed, remove only the generated exercise directory, including plans and any logs:

```sh
case "$TF_LAB" in
  /private/tmp/cloudforge-tf.*) rm -rf -- "$TF_LAB" ;;
  *) printf '%s\n' 'Inspect the path manually; automatic deletion refused.' ;;
esac
unset TF_LAB TF_BIN TF_COURSE_ROOT
unset -f tf_local
```

## Repository verification

The repository check copies all three fixed fixtures to a new private directory, asserts plan actions and outputs, checks the expected rejection, and verifies cleanup. It is a test of the fixtures, not an app execution adapter or learner verification service. It retains actual command output and local state for review, including on failure. Choose a new output path per run:

```sh
.venv/bin/python scripts/check-terraform-labs.py \
  --terraform /absolute/path/to/terraform \
  --output work/terraform-course/my-lab-check
```

No import, external-provider installation, remote drift, remote locking, remote migration, HCP run, Vault access or cloud cleanup is claimed by this script. Those topics use clearly labeled inspect-only configurations and fictional packets in the course. Any future real exercise needs a separately approved environment, identity, scope, cost boundary and cleanup plan.
