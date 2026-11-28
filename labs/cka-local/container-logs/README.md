# Which log explains the restart?

**CKA troubleshooting-04 · snapshot exercise · revision 1**

The inventory Pod is serving again. Its API container restarted while the collector stayed healthy. Your task is to tell the incident responder what the evidence actually establishes.

From the checkout containing this lab, launch it with Python 3.8 or later.

```sh
python3 labs/cka-local/container-logs/exercise.py
```

1. Choose **1. Harbor**. Read the capture time, readiness, restart count and last exit for each container.
2. Choose a container, then its current or previous instance. The displayed command identifies the Kubernetes lookup that the snapshot represents. You can inspect several streams before answering.
3. Choose **Prepare my answer**. Select the most relevant lookup, cite one observation from the streams you opened, and submit a conclusion. You receive separate feedback on all three choices.
4. Launch the command again and choose **2. Orchard**. Consider how confidently you can explain a restart when the snapshot is incomplete.

The exercise reads bundled synthetic JSON and keeps choices in memory. Enter `q` to leave at any prompt. Python alone runs it offline. Its feedback applies only to this rehearsal.

### Logging guidance

A Pod can contain several independently running containers. The container selector identifies whose output you are reading. The current instance can report healthy requests after recovery. The previous-instance option asks for output from the preceding terminated instance when that output remains available. The status snapshot supplies an additional observation about whether the container restarted. [Kubernetes logging architecture, Pod and container logs](https://kubernetes.io/docs/concepts/cluster-administration/logging/#pod-and-container-logs)

### Case review and verification

Revision 1 builds on **Choose the right logs** in the [CKA release 4 lesson pack](../../../services/api/cloudforge/content_packs/cka-starter-v4.json). Both fixtures received an author technical and editorial review against the Kubernetes guidance. The review checked container identity, timestamps relative to the last exit and capture, stream availability, and whether the cited evidence warrants the conclusion. Review details below contain solutions.

| Case | Evidence and grading decision |
| --- | --- |
| Harbor v1 | The second line of the previous API instance reports an invalid index header and explicitly says the process is exiting. Its timestamp matches the API’s last exit. A later HTTP 200 establishes recovery. The collector’s delayed batch describes a different process. |
| Orchard v1 | Pod status records one API restart with exit code 1. Looking up previous API output returns an availability notice. Taken together these support reporting the restart and leaving its cause undetermined. The reason the output is unavailable is unspecified. |

Fixture SHA-256 values are `05bcf9ed696b13fcb730b218daa6a888052737624000cb64b94a63f2a810790a` for Harbor and `7f24c17d3015b6c31e3e319092a74ea9d6ae029b9ca1a899426b516027c29fb3` for Orchard.

From the checkout root, reproduce the checks with:

```sh
python3 -B -m unittest discover -s labs/cka-local/container-logs -v
```

All eight tests passed on the SSD checkout. CLI journeys ran from disposable working directories with an empty executable search path. They verified both supported conclusions, confusing the healthy collector or current API with the previous API in either case, distinguishing an absent collector instance from missing API output, reopening the stream menu, citing an unrelated line, claiming a specific cause without evidence, invalid input and quitting before feedback. The fixture check resolves both answer references to actual evidence.
