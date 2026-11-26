# Timed live CKA practical

Open the [private assessment on the verification Mac](http://127.0.0.1:3014/#live-practical). You can take it independently of the course final. Read the assigned incident ticket and its three success criteria before starting the terminal setup. You need the [existing approved operator profile](../runtime/README.md#configure-the-operator-terminal-once) and the [pinned local storage class](../storage/README.md#operator-prerequisites).

**Lab adapter.** New attempts record `cka-kubernetes-practical`, revision 1, when the learner starts them. Run details and saved event links show the adapter separately from the scenario fixture revision. Schema 21 assigns pre-upgrade practicals their original revision 1 handler. The original run ID, deadline, hint, grade and observations stay on that attempt. If the recorded adapter or fixture is unavailable, open its history to read the saved evidence. Restore the corresponding trusted implementation before continuing execution.

The timed verifier checks the private operator profile before running a command that can change the cluster. The context, exact HTTPS endpoint, cluster UID, witness namespace, dedicated kubeconfig path and both StorageClass pins must match that profile. A terminal can select a separate local SQLite learner database for a disposable run with the same approved target. The browser and API receive only the run details and bounded observations. [Operator profile](../runtime/README.md#configure-the-operator-terminal-once)

**You have 20 minutes.** The server starts the clock when the terminal finishes setting up the scenario. Refreshing the page, signing in again or restarting either service preserves the deadline. Leave time for the live checks to finish. The browser displays progress and results. The terminal is the only component with access to the cluster.

Use the run-specific commands shown in the assessment page. Preparation checks the target and reserves a fresh namespace. Inspect the actual resources and decide how to meet the ticket. A requested hint is recorded. Ordinary inspection is part of the assessment. In the terminal, `inspect` shows the actual Pod labels, ready endpoint targets, ingress source selector, claim and consumer mounts. Read `submit --help` for the response format. You can submit equality selectors for the Service and allowed source, and name a consumer and storage choice for its replacement. Omitted choices leave that part of the scenario as it stands. The verifier applies these bounded changes and observes the result.

One submission produces a result for each requirement:

- The intended client reaches the intended API through its Service.
- The worker cannot reach the healthy API.
- A different Pod reads the writer’s exact synthetic marker from the original claim and bound persistent volume.

A pass requires all three observations within the deadline. Use the saved result to inspect each measurement and find the relevant course material. Cleanup remains available after a submission or expiry. It removes the run’s resources and checks storage reclamation. The separate namespaces make it possible to revisit the old evidence while trying the next variant. Your existing course final, practice grades and guided lab results have their own histories.

From a submitted result, choose **Coach me from my live practical** to see what to practice next. The coach uses the newest graded observation for each requirement. When several requirements failed, it offers the guided Service repair lab first, the NetworkPolicy exercise second, and the storage persistence lab third. Its explanation links to the exact observation. Reopening an earlier miss also shows the submission that resolved it. You can return to unfinished work, explicitly switch activities, or view the timed attempts and choose when to start another. An expired attempt has its own record and contributes no grade.

For a volume miss, choose **Practice this storage miss, then retry** on the result or in its coaching view. Choose **Link and start storage practice** to create a guided run, or **Link and resume storage practice** to use an unfinished one. The saved link takes you back to the same run and source grade. After the replacement reads the marker, finish cleanup in the terminal. Then review the readback and cleanup evidence, or choose **View timed practical attempts**. Starting a timed retry is a separate decision. If a later timed submission already passed storage, the page opens that resolving result.
