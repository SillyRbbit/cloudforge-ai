# Microsoft AI-103 grounded answers pilot

This guide documents retained releases 1 and 2. For the full five-domain course, use the [release 3 learner guide](AI103_COURSE.md).

Open **Certification catalog → Microsoft AI-103 · Grounded answers pilot → Enroll**. Select **Open lesson** for **Evaluate a grounded answer**. In the worked example, a workshop notice gives a Saturday collection window and directs the learner to a booking receipt for the return deadline. Decide which claims the notice supports, then compare your judgment with the worked correction.

Choose **Start practice** for four original single-select cases. Each correct selection earns one point. CloudForge freezes the form and its ten-minute deadline on the server. After the check closes, the result shows the score out of four and a rationale for each item. To pause, save an answer and choose **Switch course**. **Resume course** on the AI-103 card reopens your saved activity. The timer continues while you study CKA.

## Release 2 practice — Which claims does the evidence support?

Open the [local certification catalog](http://127.0.0.1:3014/#certifications). In an existing release 1 enrollment, choose **Use release 2**. For a new enrollment, choose **Enroll**. From the course overview open **Which claims does the evidence support?**, read the worked example, then choose **Start practice**.

Each scenario shows a fictional source passage, an AI reply and a checkbox for each claim. Select every supported claim in the archive and ferry replies. Each exact set earns one point. After submission the result shows the score out of two, the score for each scenario and an explanation beside each claim. **Save answers** keeps a partial selection. **Save and switch** saves edits as you leave. **Resume course** returns to the same attempt with its original ten-minute deadline.

Release 2 adds the lesson and scenarios to the original four-question pilot. Choosing the release keeps the same enrollment and its saved work. Open an earlier result under **Saved practice** or follow its original bookmark to see its frozen release, choices, score and explanations. [Release 2 review records](../packages/certifications/microsoft/ai-103/2026-04-16/r2-reviews.json)

## Scope and sources

This CloudForge pilot teaches one part of model and application evaluation in the English AI-103 skills outline effective April 16, 2026. Its single package objective concerns groundedness and relevance. The parent generative AI and agentic solutions domain carries 30–35% of the exam weight. The pilot’s coverage and practice score refer to the supplied materials. The workshop notice and all practice passages are fictional. All evaluation and scoring run locally.

| Primary source | Source revision in Microsoft Learn page metadata | Use |
| --- | --- | --- |
| [Microsoft AI-103 study guide](https://learn.microsoft.com/en-us/credentials/certifications/resources/study-guides/ai-103) | `f443a368528dc3b16b6496319af301ffd4b04bca` | Effective outline, domain and skill alignment |
| [Microsoft Foundry RAG evaluators](https://learn.microsoft.com/en-us/azure/foundry/concepts/evaluation-evaluators/rag-evaluators?view=foundry) | `dd51407505f3b7ad6e90a9c8c73423ae0fe975b9` | Groundedness and relevance terminology |

The original release key is `microsoft/ai-103/2026-04-16/1`. The descriptor contains the SHA-256 of each local excerpt, lesson, question and private grading asset. The technical and editorial reviewers independently inspected the final bytes, solved the cases and validated the same manifest digest. Both reviewers were Codex agents. [Descriptor](../packages/certifications/microsoft/ai-103/2026-04-16/r1/descriptor.json) · [Digest-bound review records](../packages/certifications/microsoft/ai-103/2026-04-16/r1-reviews.json)

## Install on a fresh local checkout

After the regular project setup, install the reviewed second release from the repository root with the same registry configuration as the API.

```sh
.venv/bin/python scripts/install-ai103-pilot.py --revision 2
```

The installer checks the selected manifest digest and records its two independent review decisions in the local operator registry. The explicit release 2 command installs it and advances an older default. Omitting the revision installs the original pilot. Repeating either installation preserves an equal or newer default. Pass `--registry PATH` for a disposable registry. Refresh the catalog to see the new release. Each existing learner chooses when to upgrade.
