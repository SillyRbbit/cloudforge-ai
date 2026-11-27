# Train for Microsoft AI-103 locally

Open the [private certification catalog](http://127.0.0.1:3014/#certifications) on the demo Mac and sign in with your owner account. On **Microsoft AI-103 · Developing AI apps and agents on Azure**, choose **Enroll**, or choose **Use release 3** from an existing pilot enrollment. Open the course overview and select **Start course**. The first lesson is **Choose the components of a Foundry solution**. Upgraded learners can use its lesson card or resume an earlier saved activity.

1. Follow the 21-step study path. Each of the 14 teaching modules explains a set of related skills, gives you a fictional evidence packet and asks you to make a decision before comparing your reasoning with the worked answer. Use **Start practice** to check your decisions and **Mark as studied** to record reading. The two original pilot lessons are available as supplementary practice.
2. Take the two-question domain check after each domain. Finish with the eight-question cumulative practice and the five-criterion **Integrated capstone · Release the Kestrel depot assistant**. Each practice form has its own ten-minute server deadline, starting when you select **Start practice**. Use **Save answers** and **Resume activity** to reopen the form with its original deadline.
3. After submission or expiry, inspect the saved score and item feedback. For a missed criterion, follow its review link and return to the result from **Saved practice**. A complete local capstone solution earns 5/5 on the same K17 evidence packet. Retrying the same packet is practice on familiar material. Your CKA and earlier AI-103 grades keep their own records.

The optional [guided Foundry inventory lab](AI103_FOUNDRY_LAB.md) adds two agent responses, a learner review and a separate cleanup receipt. Start with its offline rehearsal to practice the workflow locally.

## Coach my next 15 minutes

On the release 3 course overview, use **Coaching focus** to keep the whole course in view or choose a domain or objective. **Open supporting result** takes you to the saved check behind the recommendation. A first-time learner starts with **Choose the components of a Foundry solution**. Returning learners can encounter a due review, an unfinished assessment with its original deadline, or a lesson tied to a missed criterion.

Choose **Start recommended activity** when you are ready. If another activity is unfinished, you can resume it or explicitly **Switch to recommendation**. A practice recommendation opens the assessment options. The timer starts when you choose **Start practice**.

To reserve time, choose **Plan for later**, set your weekly budget, and accept an available date. The course overview and study plan then link to the same saved activity and its original evidence. Each pending scheduled lesson, claim review, and coach block reserves 15 minutes. A full week or an assessment deadline can limit the available dates.

## What the course measures

The [coverage map](AI103_COVERAGE.md) links each of the 64 English outline bullets to its Microsoft Learn section, an original lesson and a server-scored decision. The catalog counts 65 CloudForge objectives because it also retains the narrower pilot objective. There are 93 scored questions across the course including the six from the pilot. Lesson completion is self-reported. Practice, domain, cumulative and capstone scores measure decisions about deterministic local fixtures. Microsoft sets its own exam requirements and scoring. [Effective English skills outline](https://learn.microsoft.com/en-us/credentials/certifications/resources/study-guides/ai-103#skills-measured-as-of-april-16-2026)

| Domain | Local evidence | Outstanding live verification |
| --- | --- | --- |
| Planning and management | Capacity calculations, deployment decisions, scoped roles, safety and release gates | Use an approved project and test identity to verify scoped access and denial, service quota, monitoring and a reversible deployment. |
| Generative AI and agents | Grounded responses, tool calls, bounded agent actions and trace diagnosis | Invoke an approved model from the project, retrieve permission-filtered evidence and inspect a real agent/tool trace, including an approval-bound action. |
| Vision | Image and video requests, localization, timestamped observations, content and accessibility checks | Generate or edit approved media using a supported regional deployment and inspect outputs, moderation decisions and visual analysis results. |
| Text and speech | Structured extraction, translation, privacy, recognition errors and confirmation | Run text, speech recognition, translation and synthesis on approved test inputs, then compare terminology, transcripts and critical quantities with references. |
| Information extraction | OCR, field provenance, index probes, retrieval and grounded normalization | Ingest a permission-scoped sample into Azure AI Search and Content Understanding. Check a live index query and extracted field against the source page. |

Those live checks require separate authorization for a specific Azure subscription/resource group, Foundry project, region and supported deployments, a least-privilege identity, permitted inputs, spending limit and cleanup scope. The local course requires only CloudForge on loopback.

## Operator runbook

On a fresh installation, follow the [normal setup](../README.md#start). From the project root, audit and install the reviewed release into the same registry used by the API.

```sh
.venv/bin/python scripts/check-ai103-course.py
.venv/bin/python scripts/install-ai103-pilot.py --revision 3
```

The installer checks the canonical manifest digest and both trusted review records before publication. It activates the new default once. Already enrolled learners choose when to upgrade. The reviewed predecessor releases and their historical activity IDs remain available. [Release reviews](../packages/certifications/microsoft/ai-103/2026-04-16/r3-reviews.json)

**Rollback.** Inspect the exact registry using `npm run packages -- list`. In the [registry activation command](CERTIFICATION_REGISTRY.md#review-publish-and-change-the-default), select `microsoft ai-103 2026-04-16 2` and pass the current activation generation with the operator’s trusted Microsoft Learn source policy. This changes the default for new selections. Existing release 3 enrollments remain bound to the published course and their saved work. Keep the application build that can read all three releases available. The local verification record includes the rollback rehearsal. [Implementation status](../IMPLEMENTATION_STATUS.md)
