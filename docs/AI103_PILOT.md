# Microsoft AI-103 pilot — Evaluate a grounded answer

Open **Certification catalog → Microsoft AI-103 · Grounded answers pilot → Enroll**. Select **Open lesson** for **Evaluate a grounded answer**. In the worked example, a workshop notice gives a Saturday collection window and directs the learner to a booking receipt for the return deadline. Decide which claims the notice supports, then compare your judgment with the worked correction.

Choose **Start practice** for four original single-select cases. Each correct selection earns one point. CloudForge freezes the form and its ten-minute deadline on the server. After the check closes, the result shows the score out of four and a rationale for each item. To pause, save an answer and choose **Switch course**. **Resume course** on the AI-103 card reopens your saved activity. The timer continues while you study CKA.

## Scope and sources

This CloudForge pilot teaches one part of model and application evaluation in the English AI-103 skills outline effective April 16, 2026. Its single package objective concerns groundedness and relevance. The parent generative AI and agentic solutions domain carries 30–35% of the exam weight. The pilot’s coverage and practice score refer only to this lesson. The workshop notice and all practice passages are fictional. All evaluation and scoring run locally.

| Primary source | Source revision in Microsoft Learn page metadata | Use |
| --- | --- | --- |
| [Microsoft AI-103 study guide](https://learn.microsoft.com/en-us/credentials/certifications/resources/study-guides/ai-103) | `f443a368528dc3b16b6496319af301ffd4b04bca` | Effective outline, domain and skill alignment |
| [Microsoft Foundry RAG evaluators](https://learn.microsoft.com/en-us/azure/foundry/concepts/evaluation-evaluators/rag-evaluators?view=foundry) | `dd51407505f3b7ad6e90a9c8c73423ae0fe975b9` | Groundedness and relevance terminology |

The release key is `microsoft/ai-103/2026-04-16/1`. The descriptor contains the SHA-256 of each local excerpt, lesson, question and private grading asset. The technical and editorial reviewers independently inspected the final bytes, solved the cases and validated the same manifest digest. Both reviewers were Codex agents. [Descriptor](../packages/certifications/microsoft/ai-103/2026-04-16/r1/descriptor.json) · [Digest-bound review records](../packages/certifications/microsoft/ai-103/2026-04-16/r1-reviews.json)

## Install on a fresh local checkout

After the regular project setup, run this command from the repository root with the same registry configuration as the API.

```sh
.venv/bin/python scripts/install-ai103-pilot.py
```

The installer checks the pinned manifest digest, records the two independent review decisions and publishes through the existing local package registry. It activates revision 1 if the edition has no default. Repeating the command preserves the current default, existing enrollments, saved work and CKA history. Pass `--registry PATH` to target a disposable operator registry. Refresh the catalog to see the active edition. Enrollment remains a learner action.
