# Terraform Associate 004 local course

The course adds an original 24-step study path to CloudForge's existing portable course engine: **14 teaching modules**, eight domain checks, cumulative practice and the Cedar C17 review capstone. It covers all **37 official objectives** through instruction, worked examples and direct scored lesson questions. Nine additional configuration decisions bring the bank to **78 questions**. [Objective and form coverage](TERRAFORM_COVERAGE.md)

HashiCorp's [Associate 004 outline](https://docs.hashicorp.com/certifications/terraform-associate) names Terraform 1.12 as its exam baseline. Language, CLI, introductory and debugging sources use explicit 1.12 documentation paths. HCP sources are dated snapshots, and illustrative provider references identify their historical tags. This is independent local study material, not official exam content or a credential. No exam score or pass prediction is made.

## Learn and resume

After an operator installs and explicitly activates the reviewed package in the selected registry, sign in and open **Certification catalog**. Choose **Terraform Associate (004) · Local course → Enroll → Start course**. The inactive `hashicorp/terraform-associate` card is replaced by the server-provided active course automatically. The first module is **Describe the system before changing it**.

Read a module's outcome, instruction, worked example, practice, expected result and cleanup. **Mark as studied** records your own reading claim. **Start practice** explicitly starts a separate server-scored form with the existing ten-minute deadline. **Save answers** persists a partial answer; switching courses does not restart its timer. A second tab can work in another enrollment.

After submission, the result releases the original selected answers, score and explanations. Missed criteria link to their teaching modules. **Continue to …** opens the next study-path activity. From the final result, open your study record. **Review or retry this activity** opens the original activity, where you can choose **Start practice**. The course overview offers the same next step after a finished attempt and keeps an explicit link to the last result. **Saved practice** reopens an exact prior result after restart. A retry creates another result; repeating this bank is familiar-material practice. The eight two-question domain checks are samples, while the 46 lesson questions supply objective-level decisions. Cumulative practice and the eight-point capstone each sample all eight domains. They do not prove mastery of every operational task.

The Cedar C17 capstone is an explicitly fictional review packet. Its planned release R17 and separate legacy-label drift finding D17 have distinct facts. Some findings intentionally block release. After the graded questions, the guide offers an unscored go/no-go reflection; that reflection is neither saved nor graded by CloudForge.

### My Terraform study record

In a revision 1 enrollment, open **Course overview → My Terraform study record**. Follow the syllabus to see which teaching lessons you marked as studied and which assessments have saved attempts. You can open the record before starting the course. Optional browser exercises leave study marks and grades unchanged.

To try scheduled dates, open **Course overview → Course study plan**, choose a lesson and a study date, and select **Save study date**. Schedule a second lesson for a different day. Open **My Terraform study record** to see **Scheduled for** beside each matching lesson. A lesson you marked as studied shows both the mark and its date. To move one date, change it in **Course study plan** and reopen the record. If dates fail to load, **Retry study dates** reloads the schedule while the lesson and attempt links remain available.

To try the agenda, schedule a lesson for today, a domain check for tomorrow, and another lesson for yesterday. In **Course study plan**, find them under **Today**, **Upcoming**, and **Earlier**. Select the domain check’s title to open its assessment page. You choose when to start practice. The groups use your device’s local calendar day. Items scheduled for the same day follow syllabus order, and a studied lesson stays on its saved date. **Earlier** includes any item scheduled before today, regardless of its study mark or practice deadline.

To use your dates in a calendar app, save a lesson and a domain check in **Course study plan**, then choose **Download study calendar (.ics)** beside the schedule. The file, `terraform-associate-004-study-plan.ics`, contains an all-day event for each saved item. Try editing a date, then download before saving. The file uses the last saved day and your draft stays in the editor. After you save a new day or remove an item, download again for a fresh snapshot. Manage previously imported events in your calendar app.

To take a lesson off the calendar, select it in **Course study plan**, check its saved date, and choose **Remove study date**. Open **My Terraform study record** to see the lesson alongside its study mark and saved practice. To put it back on the calendar, choose a day in the overview and select **Save study date**. If another tab moved the date, review the refreshed day before choosing whether to remove it.

For a demo in a disposable enrollment, submit **Infrastructure as code · Domain check** with a missed answer, then take it again. The record lists both attempts under that assessment, newest first. **Attempt 1** reopens the original answers, score and explanation, including the optional lesson exercise for the miss. Use Back and choose **Attempt 2** to open the retry, even when the two scores match. An active attempt has a **Resume practice** link and its original deadline. An expired attempt is labeled **Expired**.

### Try an exercise inside a lesson

In the enrolled revision 1 **Course overview**, find the lesson in **Study path** and choose **Open lesson**. Below the source references, open the matching exercise.

| Lesson | Exercise |
| --- | --- |
| Describe the system before changing it | What actually changed at Cedar? |
| Select providers and their configurations | Which provider will Terraform use? |
| Keep intent, bindings and observations separate | What does Terraform know about this instance? |
| Initialize, validate and review a plan | Compare Terraform plans |
| Apply deliberately and verify cleanup | Which plan actually ran? |
| Pass typed values and query existing objects | Which label reaches the resource? |
| Build dependencies and useful validation | Which condition stops the plan? |
| Protect secrets beyond terminal redaction | Where does the sensitive value go? |
| Compose modules through explicit interfaces | Trace a Terraform module |
| Choose state storage and protect concurrent work | Who holds the lock, and where is the state? |
| Reconcile drift without discarding ownership | What will the next plan propose? |
| Adopt existing objects and inspect a failure | What did the import change? |
| Trace a controlled HCP Terraform run | Can this HCP run apply? |
| Organize workspaces and govern changes | What does the project actually share? |

Make a prediction and reveal the evidence or reasoning. Reset to try again, or close the exercise to continue reading. Returning to the lesson starts with the exercise collapsed and its choices empty. Only the local app is required. **Mark as studied** and **Start practice** remain separate actions below the exercise. The catalog’s **View setup guide** also offers the plan comparison, module trace, and sensitive-value exercise before and after enrollment.

### What does Terraform know about this instance?

In the enrolled revision 1 **Study path**, open **Keep intent, bindings and observations separate → Open lesson → What does Terraform know about this instance?** Compare the configured label with the first saved plan. Choose a prediction and open **Show reasoning** to continue to the local apply, then to a separate fictional missing-state case. In the second disclosure, compare the tracked address with the detailed state entry and the root output. **Reset predictions** returns focus to the first choice. Closing or leaving clears the exercise. Learners need only the app. [Reviewed state lesson](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/9e94aa4c1698ef7657100aededb66678934439e0453a0e3d6f45a1f5141f7449)

To reproduce the first two records, run the repository checker from the worktree root. The supplied capture used Terraform CLI **1.6.6** on macOS arm64. This command creates a new private directory for the checker’s built-in fixtures.

```sh
capture_dir=$(mktemp -d)
python3 scripts/check-terraform-labs.py --terraform terraform --output "$capture_dir/check"
```

In `$capture_dir/check/commands.json`, select the entries for the `lifecycle-…` directory. These records document the default blue label before the checker’s later update to green.

| Commands in the capture | What to inspect |
| --- | --- |
| `terraform plan -no-color -out=review.tfplan`, then `terraform show -json review.tfplan` | The change for `terraform_data.release` has actions `["create"]`, `after.input = "blue"`, and both `after_unknown.id` and `after_unknown.output` set to `true`. |
| `terraform apply -no-color review.tfplan` | The exact saved plan was applied. Its completion summary reports one addition and its root output is `label = "blue"`. |
| `terraform output -json`, `terraform state list`, then `terraform state show -no-color terraform_data.release` | The output confirms blue. The list gives the address. The state entry contains the generated identity at that address. The browser excerpt elides that ID. |

For cleanup the checker ran `terraform plan -destroy -no-color -out=cleanup.tfplan`, inspected it with `terraform show -json cleanup.tfplan`, applied it with `terraform apply -no-color cleanup.tfplan`, then observed a successful `terraform state list` with empty output. The checker retains its private capture directory for inspection. Only selected teaching fields ship with the app. The missing-state case is fictional and has no CLI run or service readback. [Lifecycle fixture](../labs/terraform-local/lifecycle/main.tf) · [Repository checker](../scripts/check-terraform-labs.py) · [Teaching excerpts](../apps/web/lib/terraform-state-model.json)

### What actually changed at Cedar?

In the enrolled revision 1 **Study path**, open **Describe the system before changing it → Open lesson → What actually changed at Cedar?** Read the reviewed commit and choose what you could report about the two kiosks. Open **Show reasoning** to see the explanation and the next record. Repeat for the plan and the partial apply. Compare the last observed shop label at each step and decide what still needs a DNS readback.

All three records and their outcomes are fictional. Learners need only the local app. **Reset predictions** takes you back to the commit and focuses the first choice. Closing the exercise or leaving the lesson also clears your choices. [Reviewed Cedar worked example](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/7885eaeb72ff5647c2f8e62029d5acf56124699986a69f07065583a9cf75af3b)

### Can this HCP run apply?

In the enrolled revision 1 **Study path**, open **Trace a controlled HCP Terraform run** and expand **Can this HCP run apply?** Read the workspace settings at the top, choose a prediction for each record, and open **Show reasoning** beside it. The local app supplies all three fictional records. [Reviewed lesson and packet H1](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/2a473665aa4c0ca360836c93afe86dbcc10e6b3750e35980606beb3953b81739)

1. Inspect the pull request’s speculative plan. Decide what deployment claim the preview supports.
2. Follow the merged change to the separate branch run. Identify the source, inputs, plan, and workspace controls you would review before authorizing an apply.
3. Compare the remote provider failure with the laptop’s successful HCP access. Identify where the credential needs attention and what evidence a fresh run would provide. The packet ends at the failure.

**Reset predictions** clears the choices, closes the disclosures, and focuses the first choice. Close the exercise to continue reading. Returning to the lesson starts a fresh exercise.

### Which condition stops the plan?

Open **Study path → Build dependencies and useful validation → Open lesson → Which condition stops the plan?** Each card puts the same range rule in a different declaration. Read the HCL, predict what happens with `replicas=4`, and open **Show reasoning** to see the CLI diagnostic and exit status. The advisory card also shows the address, action and input from the saved plan. **Reset predictions** clears the choices and disclosures and returns focus to the first option. Learners need only the app. [Reviewed public lesson](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/f35ac51b6747338a774b9bdd46aac34e6ba494991535f1926ba00eca061f254a)

| Location of the rule | Observed with 4 | When to use it |
| --- | --- | --- |
| Variable validation | Error, exit 1 | The caller must supply a value within the input contract. |
| Resource precondition | Error, exit 1 | The resource operation requires a prerequisite. This input was known during planning. |
| Top-level check assertion | Warning, exit 0. The saved plan proposed one `create` for `terraform_data.release` with input `4`. | The operator should review a budget while planning may continue. |

To reproduce the supplied observations with Terraform CLI 1.6.6, run this from the repository root. A successful comparison prints nothing.

```sh
python3 scripts/capture-terraform-condition-outcomes.py | diff - apps/web/lib/terraform-condition-outcomes.json
```

The capture uses six fresh local directories, one per mechanism and value. It runs the following commands in each directory. The capture substitutes its empty plugin directory and the case value (`2` or `4`). The successful plans also receive the JSON inspection.

```sh
terraform init -input=false -no-color -get=false -plugin-dir="$empty_plugin_dir"
terraform plan -input=false -no-color -var="replicas=$value" -out=review.tfplan
terraform show -json review.tfplan
```

Each control with `replicas=2` exited 0 without warnings and proposed one create with input `2`. All six plans used ordinary exit codes. The capture stopped at planning, then removed the temporary configurations and saved plans. The browser receives only the declaration excerpts, CLI version, selected diagnostics, exit statuses and advisory plan fields. [Capture script](../scripts/capture-terraform-condition-outcomes.py) · [Supplied excerpts](../apps/web/lib/terraform-condition-outcomes.json)

### Who holds the lock, and where is the state?

In the enrolled revision 1 **Study path**, open **Choose state storage and protect concurrent work**, then choose **Who holds the lock, and where is the state?** Read the evidence above each question, select a prediction, and open its **Show reasoning** disclosure. All records are fictional. The local app supplies the command excerpts and readback. The example binding, `example_depot.main → depot-47`, comes from the course’s public import example. [Reviewed import example](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/cb0c7518a2644e4e47d9456406b2457aac0108d494b184a43bb85ee9d58ec94c) · [Reviewed backend lesson](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/51318ecbcce8703c6d9ddb10f027bdb1953fac50593fe11400f47aac4f24c8c1)

- In the shared-lock packet, identify the holder from Run B’s report. The packet ends with Run A still applying.
- In the independent migration packet, compare the local binding with the intended S3 destination. Decide what a successful `terraform init -reconfigure` establishes.
- For the owner’s acceptance decision, choose the evidence you would require. Reveal the fictional destination readback and compare both the resource address and the object ID with the verified backup.

Use **Reset predictions** to clear all three choices, close the disclosures, and focus the first choice. Closing the exercise or leaving the lesson also clears it.

### What did the import change?

In the enrolled revision 1 **Study path**, open **Adopt existing objects and inspect a failure**. Below the lesson sources, choose **What did the import change?** The owner wants to keep the existing depot. Read each excerpt, choose an answer, and open **Show reasoning** beside the question. The packet, plan summaries, and outcomes are fictional. [Reviewed lesson and packet I1](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/cb0c7518a2644e4e47d9456406b2457aac0108d494b184a43bb85ee9d58ec94c)

1. In the import block, follow `id` to the existing object, `depot-47`, and `to` to its intended address, `example_depot.main`. Check ownership and existing bindings before adoption.
2. Review the import-only plan. Applying that exact plan saves the proposed binding while preserving the depot’s identity. An address in `terraform state list` confirms tracking in the selected state. Configuration arguments still need review.
3. Inspect the subsequent normal plan. The location mismatch proposes replacing the depot. Leave that plan unapplied, reconcile the configured location with the existing depot, and review a fresh plan. Its result is unknown.

**Reset predictions** clears every choice, closes the reasoning, and returns focus to the first choice. Closing the exercise or leaving the lesson also clears it. The exercise runs entirely in the local browser app.

### What does the project actually share?

From the enrolled revision 1 **Study path**, open **Organize workspaces and govern changes** and expand **What does the project actually share?** Read Cedar’s workspace arrangement, then use the three fictional records to decide where to inspect the kiosk change, what access a single output warrants, and whether the policy result permits an apply. Choose **Show reasoning** under each question to check your interpretation. [Reviewed governance lesson](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/2d15f0b89c8994e66442fa57d7dfb0f856709dffc5385744a19c5c2110cba731)

The policy record ends at the mandatory failure. Correcting the configuration and reviewing a fresh plan are possible next steps. **Reset predictions** clears the choices and returns focus to the first one. Close the exercise to continue reading. The exercise needs only the local app.

### Which provider will Terraform use?

From the enrolled revision 1 **Study path**, open **Select providers and their configurations**. Below the sources, choose **Which provider will Terraform use?** Read the supplied excerpts, make a prediction in each case, and open **Show reasoning** beneath that question. Both initialization cases start with the original lock file. The available versions in the upgrade case are hypothetical.

| Prediction | Excerpt to inspect | Reasoning |
| --- | --- | --- |
| Which version does ordinary `terraform init` retain? | The supplied `.terraform.lock.hcl` entry | The locked `5.20.2` satisfies `~> 5.20.0`. |
| Which version does `terraform init -upgrade` choose? | The provider requirement and hypothetical candidates `5.20.2`, `5.20.3`, `5.21.0` | The newest allowed candidate is `5.20.3`. The upper bound excludes `5.21.0`. |
| Which provider and region does the archive bucket use? | The resource’s `provider = aws.secondary` and AWS block with `alias = "secondary"` | That configuration selects `us-west-2`. The default and aliased configurations share the selected `hashicorp/aws` provider version. |

**Reset predictions** clears all three choices, closes the reasoning, and returns focus to the first choice. The exercise uses unexecuted teaching excerpts from the [reviewed provider lesson](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/a8325fad1a55f6dcae7a67a153092207f427ab9397d64ca6be4b48405c4a53e2). Learners need only the local app.

### What will the next plan propose?

Open **Study path → Reconcile drift without discarding ownership → Open lesson**. Below the sources, choose **What will the next plan propose?** The exercise uses [fictional packet D1 from the reviewed lesson](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/4c36b09fea3dd42eaf1b22b2729983cadbef3c8d1642b80979d8f197dcc552ce). Configuration and last saved state say blue. The fresh service observation says green, and the owner wants to keep green.

Choose a prediction for each independent path, then open **Show reasoning** under that prediction. You can keep several explanations open to compare them. These fictional outcomes assume the label is the only difference and the service stays green during review.

| Starting from D1 | Configured color | Last saved color going into the normal plan | Fresh service color | Proposed label change |
| --- | --- | --- | --- | --- |
| Review a normal plan immediately | blue | blue | green | Restore blue |
| Apply a refresh-only plan first | blue | green | green | Restore blue |
| Edit the configuration to green first | green | blue | green | None |

The refresh-only apply records the observation. Editing the configuration preserves the owner’s decision as the desired color. **Reset predictions** clears all choices, closes the reasoning and returns focus to the first choice. This exercise runs entirely in the local app. The built-in `terraform_data` lab manages local lifecycle data and cannot demonstrate remote drift.

## Practice from a missed answer

In a disposable revision 1 enrollment, open **Infrastructure as code · Domain check**, choose **Start practice**, and submit with a missed answer. Under that question, read the released explanation. Beside **Review Describe the system before changing it**, open **What actually changed at Cedar?** to practice interpreting a commit, a plan, and a partial apply. This optional exercise covers the lesson’s broader topic. Your submitted choice and score stay visible while you practice.

Make a prediction and open **Show reasoning**. **Reset predictions** lets you try again. Select the exercise title again to close it and return focus to the trigger. You can also follow the ordinary review link to the lesson, then choose **Course overview → Saved practice → Open result** for the original attempt. The exercise opens with fresh choices each time. Only missed findings with a released link to a mapped lesson offer this practice.

## What each result means

| Activity | Evidence | Limit |
| --- | --- | --- |
| Mark as studied | Learner-reported reading | No comprehension or execution claim |
| Lesson, domain and cumulative questions | Server-scored decisions from original supplied situations | Fixed bank; no official readiness estimate |
| Cedar capstone | Eight separately scored decisions about the fictional packet | No actual deployment, import or HCP action |
| Optional built-in CLI exercises | Actual commands, local plan/state observations and cleanup when run | No external provider, remote object or cloud evidence; not ingested by the app |
| Inspect-only AWS, backend, import and HCP examples | Configuration interpretation and proposed workflow reasoning | No installation, authentication, migration or live run performed |

The [local lab guide](../labs/terraform-local/README.md) provides three reproducible exercises: lifecycle/update/replacement planning, typed module values with invalid-input rejection, and sensitive display versus JSON/state. The retained checks used Terraform **1.6.6** and **1.12.2** on macOS arm64. Those tested versions are separate from the course's 1.12 exam baseline. The fixtures deliberately stay within common syntax. Ephemeral/write-only values, provider installation, import, remote drift/locking, Vault and HCP remain conceptual or inspect-only here.

In the Certification Library, open **View setup guide** on the Terraform Associate (004) release 1 card before or after enrollment. You can start lessons and scored assessments with just the local app. If you choose terminal practice, the guide links to the three CLI exercises and their cleanup instructions. Preparation checkboxes are temporary self-reports. An imported doctor report shows observations from the time recorded in the file.

## Compare two supplied lifecycle plans

In **Certification catalog → HashiCorp → View setup guide**, choose **Compare Terraform plans** on the 004 release 1 card. You can use it before or after enrollment. Read the current and proposed attribute values, predict what happens to the existing instance in each plan, then choose **Show plan details**. Compare the resource address, the ordered actions and the input that changed. **Reset comparison** clears both choices and hides the details. Closing the exercise or leaving the guide also clears your predictions. This unscored exercise works in the browser.

Both excerpts come from the [local lifecycle fixture](../labs/terraform-local/lifecycle/main.tf). The [repository fixture check](../scripts/check-terraform-labs.py) ran Terraform CLI 1.12.2 in a fresh disposable directory. Plan A comes from `terraform show -json update.tfplan` after changing `var.label` from blue to green. The check applied that saved update. Plan B comes from `terraform show -json replace.tfplan` with the label still green and `var.generation` changed from 1 to 2. Its proposed delete/create sequence was inspected only. The check later applied a separate destroy plan and observed an empty state list. The browser uses [selected teaching fields](../apps/web/lib/terraform-lifecycle-plans.json) from the two resource changes.

## Which plan actually ran?

In the enrolled revision 1 **Study path**, open **Apply deliberately and verify cleanup**, then **Which plan actually ran?** Read the commands above each prediction. Choose the label from the applied update, identify the command that inspected the replacement, and select the file and observation that establish cleanup. Choose **Show evidence** to compare your predictions with the actual run. **Reset predictions** clears your choices and returns focus to the first one.

To reproduce the observations, run the [fixture checker](../scripts/check-terraform-labs.py) from the worktree root with a supported CLI and an unused private output directory.

```sh
python3 scripts/check-terraform-labs.py --terraform "$(command -v terraform)" \
  --output work/apply-cleanup/my-capture
```

The supplied run used Terraform CLI **1.6.6** on macOS arm64. In the private `commands.json`, select the entries whose working directory starts with `lifecycle-` under the capture directory. After creating the blue `terraform_data.release`, the checker recorded these steps in order.

| Saved file | Commands to inspect in the capture | Observation |
| --- | --- | --- |
| `update.tfplan` | `terraform plan -no-color -var=label=green -out=update.tfplan`, `terraform show -json update.tfplan`, `terraform apply -no-color update.tfplan` | Apply changed one instance and printed `label = "green"`. |
| `replace.tfplan` | `terraform plan -no-color -var=label=green -var=generation=2 -out=replace.tfplan`, `terraform show -json replace.tfplan` | The saved plan proposed delete then create. The run moved directly from inspecting it to planning cleanup. |
| `cleanup.tfplan` | `terraform plan -destroy -no-color -out=cleanup.tfplan`, `terraform show -json cleanup.tfplan`, `terraform apply -no-color cleanup.tfplan`, `terraform state list` | Apply destroyed one instance. The final listing exited with code 0 and empty stdout. Saved plans, backups and logs can still exist on disk. |

The browser uses [selected commands and excerpts](../apps/web/lib/terraform-apply-cleanup.json) from this repository run. Learners can try the exercise without installing Terraform.

## Which label reaches the resource?

In the enrolled revision 1 **Study path**, open **Pass typed values and query existing objects**, then **Which label reaches the resource?** Read the shared root-module settings and predict the planned input and its source for each command. In the last decision, read the flags left to right in both commands. Open **Show reasoning** under each prediction. **Reset predictions** clears the choices, closes the disclosures, and focuses the first choice. The browser supplies the plans. Learners need only the local app. [Reviewed lesson](../packages/certifications/hashicorp/terraform-associate/004/r1/blobs/b782ea70f3c61a0338a687eefbbde18975e938058a46b6265233b94e8facd8cc) · [Lifecycle fixture](../labs/terraform-local/lifecycle/main.tf)

To reproduce from the repository root with Terraform on your PATH, run:

```sh
python3 scripts/capture-terraform-input-precedence.py
```

Terraform CLI **1.6.6** on macOS arm64 generated the supplied excerpts. The script creates four fresh local directories, each with the fixture's `main.tf`, `label = "green"` in `terraform.tfvars`, and `label = "gold"` in `release.tfvars`. Each process receives `TF_VAR_label=blue` in an isolated environment. The declared string default is also blue. Each directory starts with empty state and uses only the built-in `terraform_data.release`.

| Local root-module command | Planned input | Source inferred from the command and setup |
| --- | --- | --- |
| `terraform plan` | `"green"` | Automatically loaded `terraform.tfvars` |
| `terraform plan -var-file=release.tfvars` | `"gold"` | Explicit file |
| `terraform plan -var-file=release.tfvars -var='label=blue'` | `"blue"` | Final explicit value |
| `terraform plan -var='label=blue' -var-file=release.tfvars` | `"gold"` | Final explicit file |

For each row, the script runs `terraform init -input=false -get=false -plugin-dir=<empty-directory>`, appends `-input=false -out=review.tfplan` to the plan command, then runs `terraform show -json review.tfplan`. It checks the resource address and create action and reads `change.after.input`. That field establishes the value Terraform planned. The assignment order explains which source supplied it. The script removes its temporary directories and saved plans before printing the excerpts. No apply or destroy ran. [Capture script](../scripts/capture-terraform-input-precedence.py) · [Supplied excerpts](../apps/web/lib/terraform-input-precedence.json)

## Trace a Terraform module

Open **Certification catalog → HashiCorp → View setup guide → Trace a Terraform module** on the 004 release 1 card. You can try it before enrollment or from the catalog after enrollment. Read the root and child HCL excerpts. For the default `cedar` release, predict the resource address and both root outputs. Then change only the replica count to zero in your reasoning and predict where the plan will stop. Choose **Show module trace** to compare your predictions with the supplied CLI evidence. **Reset predictions** clears all four fields and returns focus to the address. Closing the exercise or the guide also clears the fields.

The root passes two attributes to the child module. The valid plan proposes creating one `module.label.terraform_data.label` with the input `{ name = "CEDAR", replicas = 2 }`. The replica count is data on that instance. Its `id` and `output` are unknown at plan time. Both root outputs depend on that resource output and are also unknown until apply. The observed root outputs after apply were `display_name = "CEDAR"` and `replicas = 2`. The separate zero-replica plan exited with code 1 during root variable validation. Both cases use the [local module fixture](../labs/terraform-local/modules-and-values/main.tf) and its [child module](../labs/terraform-local/modules-and-values/modules/label/main.tf).

To reproduce the capture with a supported Terraform CLI, run the repository checker from the worktree root. Supply a new output directory each time.

```sh
python3 scripts/check-terraform-labs.py --terraform "$(command -v terraform)" \
  --output work/module-practice/my-capture
```

The checker runs all three local fixtures. For this exercise, inspect the `modules-and-values` entries in its private `commands.json`. Terraform CLI 1.12.2 on macOS arm64 ran the following commands after formatting, initialization and validation.

| Stage | Terraform command | Observed result |
| --- | --- | --- |
| Reject the override | `plan -no-color '-var=release={name="cedar",replicas=0}'` | The diagnostic identifies the root release variable and its integer range rule. |
| Plan with defaults | `plan -no-color -out=review.tfplan`, then `show -json review.tfplan` | One create, known input values and the unknown values described above. |
| Apply and inspect | `apply -no-color review.tfplan`, then `output -json` and `state list` | The two root output values and one module resource address. |
| Clean up | `plan -destroy -no-color -out=cleanup.tfplan`, `show -json cleanup.tfplan`, `apply -no-color cleanup.tfplan`, then `state list` | The saved destroy plan deleted one instance. The final state list was empty. |

The browser reads [selected teaching fields](../apps/web/lib/terraform-module-trace.json). Learners can explore both cases using only the local app. Terminal reproduction and cleanup are documented in the [lab runbook](../labs/terraform-local/README.md#cleanup-for-every-fixture).

## Where does the sensitive value go?

Open **Certification catalog → HashiCorp → View setup guide → Where does the sensitive value go?** on the Terraform Associate 004 release 1 card. Before or after enrollment, read the HCL and predict what you could see in the terminal summary, JSON output and local state after an apply. Choose **Show observations**. Compare the redaction marker with the JSON value, then read the pre-destroy state finding. **Reset predictions** clears all three choices and returns focus to the first. Closing the exercise or its guide clears them too. The browser exercise needs only the local app.

To reproduce the supplied observations, run the repository fixture check from the worktree root using a supported CLI and a new private output directory. It copies the three built-in labs to disposable directories. This exercise uses only the [sensitive-display fixture](../labs/terraform-local/sensitive-display/main.tf) with its fixed fictional value.

```sh
python3 scripts/check-terraform-labs.py --terraform "$(command -v terraform)" \
  --output work/sensitive-display/my-capture
```

Terraform CLI 1.12.2 on macOS arm64 ran `plan -no-color -out=review.tfplan` and `apply -no-color review.tfplan`. The following observations belong to that applied local instance.

| View | How it was checked | What was visible |
| --- | --- | --- |
| Terminal summary | `terraform output -no-color` | `demo_token = <sensitive>` |
| Machine-readable output | `terraform output -json` | The `demo_token` object included both `"sensitive": true` and `"value": "demo-only-cedar"`. |
| Local state before destroy | The checker read `terraform.tfstate` after apply and before planning cleanup. | The file contained `demo-only-cedar`. Sharing it or the JSON output would disclose the value. |

For cleanup the checker ran `terraform plan -destroy -no-color -out=cleanup.tfplan`, inspected the saved plan with `terraform show -json cleanup.tfplan`, and applied it with `terraform apply -no-color cleanup.tfplan`. The final `terraform state list` returned no resource addresses. That observation describes the managed instances only. The retained local backup from this run still contained the fictional value. The checker keeps its plans, state and command log in the private output directory for review. [Local lab and cleanup instructions](../labs/terraform-local/README.md#cleanup-for-every-fixture)

## Audit and explicit installation

Use the project's existing Python environment. These audit commands read the course and verify deterministic generation, the captured objective inventory, activity grouping, public/private separation and actual review records:

```sh
.venv/bin/python scripts/build-terraform-course.py --check
.venv/bin/python scripts/check-terraform-course.py --require-reviews
```

The source authoring module and grading blobs are operator/repository material. They are never copied into browser public assets. The installer accepts only the checked-in release with matching technical and editorial approvals. Changing any manifest-referenced bytes invalidates those approvals. The review identities describe actual independent agent reviews, not human or vendor certification.

For an isolated review, select a fresh private directory and registry. The installer requires an explicit registry path; it never silently selects your existing learner registry. Publishing and activation are separate unless `--activate` is deliberately supplied:

```sh
TF_DEMO="$(mktemp -d /private/tmp/cloudforge-terraform-demo.XXXXXX)"
chmod 700 "$TF_DEMO"
.venv/bin/python scripts/install-terraform-course.py --registry "$TF_DEMO/packages.sqlite3"
.venv/bin/python scripts/install-terraform-course.py --registry "$TF_DEMO/packages.sqlite3" --activate
```

The first command publishes metadata; the second activates release 1 if this edition has no active default. Repeat installation is safe and retains the same default generation. An existing later default is not rolled back. Installation does not enroll an account, upgrade it or change a learner deadline. Missing, stale or incomplete approvals fail before the registry is created or changed.

## Run a separate local review app

Use this worktree's own installed dependencies and build output. Choose two unused loopback ports; the following numbers are examples, not permission to replace listeners. Preserve `TF_DEMO` from the preceding shell commands. The web build's API target must match the chosen API port:

```sh
export CLOUDFORGE_API_PORT=8127
export CLOUDFORGE_WEB_PORT=3127
export CLOUDFORGE_DATABASE_URL="sqlite:///$TF_DEMO/learner.sqlite3"
export CLOUDFORGE_PACKAGE_REGISTRY="$TF_DEMO/packages.sqlite3"
CLOUDFORGE_API_URL="http://127.0.0.1:$CLOUDFORGE_API_PORT" npm run build
npm run demo
```

Open the printed loopback URL and create a disposable owner account. In **Certification catalog**, filter by **HashiCorp** and open **View setup guide** on the release 1 card. Choose **Compare Terraform plans** and try the [prediction and reveal steps](#compare-two-supplied-lifecycle-plans). To see the enrolled view, close the guide, choose **Enroll**, then return through **Switch course** and reopen the guide. These paths keep the original learner database and registry separate. Stop only this demo with Ctrl+C. Keep its private directory to resume the same work; remove it only when the disposable records are no longer needed. Do not use the terminal lab approval or credentials from a CKA environment.

## Rollback and historical records

This is the first release, so there is no earlier Terraform revision to activate. Do not invent release 0, delete historical attempts or remove a registry that existing enrollments still need. For the disposable demo, stop it and return to your original app/database/registry to undo the introduction without touching your original learning history.

For a future revision 2 rollback, retain both immutable packages and their compatible application reader. Inspect the exact registry's current generation, then use the standard operator activation workflow to select `hashicorp terraform-associate 004 1` with that expected generation and the trusted HashiCorp source-host policy. This changes the default for new selections; existing revision-2 enrollments retain their bound records. Review the current registry guide before executing it. [Activation and generation checks](CERTIFICATION_REGISTRY.md#review-publish-and-change-the-default)

## Maintenance and verification

Original authoring lives in `scripts/terraform_course_content.py`; the deterministic builder emits `packages/certifications/hashicorp/terraform-associate/004/r1`. Source provenance is in `r1-sources.json`, with exact text captures in `sources/` and mirrored digest-named bundle assets. HTML captures omit scripts/styles and can flatten code spacing; they are review references, not executable fixtures. Capture hashes and retrieval dates are not an upstream commit. Provider Markdown captures retain their original bytes after the provenance header.

The builder refuses to overwrite a changed reviewed r1. Future published content changes need a new release and corresponding review. The coverage audit checks source correspondence and mapping mechanically; independent content review supplies the semantic judgment that a count cannot establish. Installer/API tests and desktop/emulated-mobile browser journeys use disposable registries and accounts. Actual outcomes, source digest, limitations and concurrent integration boundaries are recorded in [IMPLEMENTATION_STATUS.md](../IMPLEMENTATION_STATUS.md).
