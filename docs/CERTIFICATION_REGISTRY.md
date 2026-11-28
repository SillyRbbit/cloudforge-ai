# Local certification release registry

From the repository root after normal setup, inspect the four archived CKA releases and reopen a historical lesson question:

```sh
npm run packages -- list
npm run packages -- show cncf cka v1.37 1
npm run packages -- activity cncf cka v1.37 1 cka-contexts-q01
```

These reads work before a custom registry exists. The private owner API exposes the same published release metadata through `GET /v1/certifications/releases`. The existing CKA learner paths continue to use their original course and graders. Activated generic editions now support learner enrollment and practice. The [AI-103 pilot](AI103_PILOT.md) uses this workflow.

## Compare two checked-in course revisions

From the repository root, compare vendor, certification, exam version, old revision and new revision in that order:

```sh
.venv/bin/python -m scripts.compare_course_releases microsoft ai-103 2026-04-16 1 3
```

Add `--json` for the full, sorted activity IDs and change indicators. The terminal previews up to eight IDs per category. Both formats identify each validated manifest by its RFC 8785 digest. Release changes cover metadata, source definitions, curriculum and the ordered study path. Activity changes use stable IDs, including changes to source pins used by a retained activity. A private grading change appears only as `private_grading` on the affected activity.

The semantic comparison ignores JSON object order, source and objective ID set order, and the order of correct options in exact-set grading. It preserves displayed option order, study-path order and meaningful lesson prerequisite order (including question placement). Exact manifest digests can differ even when the semantic activity comparison is empty.

The command reads the Microsoft and HashiCorp generic packages under `packages/certifications` with their local source-host policies. It works offline before creating a registry or learner database. CKA uses its separate archived pack format. Exit 0 means both releases were successfully compared, including when they differ. A missing, invalid or unsupported release produces a nonzero exit and a diagnostic on stderr. Review, publication, activation and learner upgrades are separate operations.

## What is bound to a release

The release key consists of vendor ID, certification ID, exam version and numeric package revision. The digest of a generic release is SHA-256 over RFC 8785 canonical UTF-8 manifest bytes. Referenced sources, public content and private grading files are hashed as exact bytes. The registry also binds each curriculum revision and each local activity revision to its reviewed definition and named source pins within the edition. A changed definition requires a new corresponding revision. An older release keeps its content and links when the default moves.

The CKA adapter verifies the raw-byte digests from the original published index and validates each pack against its pinned curriculum manifest. Its digest is the archived CKA pack hash. Generic imports cannot claim the reserved `cncf/cka` identity. Use the existing CKA release workflow for that track.

## Author a local candidate

Supply a directory containing only `descriptor.json` and a `blobs` directory of regular files named by their lowercase SHA-256. Use the [descriptor schema](../services/api/cloudforge/package_schemas/descriptor-v1.schema.json). Choose purpose `release-candidate` and supply empty `review_refs`. The design fixtures intentionally cannot be published.

| Input | Supported contents |
| --- | --- |
| Manifest | Version 1, scoped identity, title, original attribution, versioned curriculum graph, pinned primary sources, activities, direct/supporting objective mappings and prerequisites. |
| Source | Retain a nonblank UTF-8 text capture. An initial BOM, tabs and line endings are allowed. Other C0/C1 controls, executable shebangs and PDF headers are rejected. The digest covers the original bytes. Declare an HTTPS locator and its revision. The operator maintains an independent allowlist of exact hostnames per vendor. The technical reviewer verifies that the bytes and locator correspond to the official source. |
| Lesson public blob | UTF-8 JSON with nonempty string fields `title`, `body`, `learning_outcome` and `worked_example`. |
| Single-select public blob | UTF-8 JSON with `prompt` and `options`, with 2–12 distinct choices of the form `{"id":"choice-a","text":"…"}`. |
| Single-select private blob | UTF-8 JSON with `correct_option_id` and `explanation`. Use `single-select-v1` and `answer-key-v1`. Public activity reads return only the validated public blob. |
| Multi-select public blob | Use `multi-select-v1` and `exact-set-v1`. Supply `prompt` and 2–12 distinct options with stable IDs and display text. Evidence scenarios also supply the pair `source_passage` and `ai_reply`. |
| Multi-select private blob | `correct_option_ids` is a nonempty set encoded as an array of distinct option IDs. `option_explanations` maps every option ID to a nonempty rationale. The server awards one point for exact set equality, independent of selection order. |

A portable manifest can include an ordered `study_path` of core lesson IDs. Each entry must be a unique lesson in the release, with its prerequisite lessons already listed. Optional activities stay addressable outside the path. The first lesson on the path is the entry for a new learner. On an ordered course, a question’s first lesson prerequisite hosts its form. Additional lesson prerequisites identify the review lessons for that criterion. The server freezes their identifiers and titles with the attempt and returns them with the closed result. The learner can open the corresponding lesson from a missed criterion.

The importer snapshots files into private storage. Validation checks schema, graph closure, source hosts, byte digests, choice references and complete separation of public and private blobs. Limits are 512 KiB per descriptor, 256 blobs, 2 MiB per blob and 16 MiB total. Imported data cannot select host code, request an adapter or execute a command. Use `npm run test:packages` for a disposable end-to-end example with synthetic content.

## Review, publish and change the default

Use a private operator directory. The default registry is `.data/certification-packages.sqlite3`; override it with `--registry FILE` or `CLOUDFORGE_PACKAGE_REGISTRY`. Use the same configured path in the API process to display published metadata. The registry is a separate operator-owned file with owner-only permissions. The learner database and schema version remain independent.

Set the source policy in a trusted local JSON file. Its keys are vendor IDs and values are lists of exact, lowercase hostnames approved for that vendor. Keep the policy outside the submitted bundle. In the examples below, substitute the actual bundle path, returned candidate ID, validated digest, edition and reviewer records.

```sh
npm run packages -- --policy /path/to/approved-hosts.json import /path/to/bundle
npm run packages -- --policy /path/to/approved-hosts.json validate CANDIDATE
```

Reviewers inspect the source, public/private content and rubric in their local copy. Reimport and validate that inspected directory to confirm its digest matches the candidate being attested. An edited copy produces a different digest when its content or source changes. The trusted terminal operator records two distinct technical and editorial reviewer identities and their evidence. These are local operator attestations; the implementation does not independently authenticate each reviewer or verify external signatures. Anyone with full access to the operator account is inside the trust boundary.

```sh
npm run packages -- --policy /path/to/approved-hosts.json review CANDIDATE --digest DIGEST --role technical --reviewer REVIEWER_A --evidence "Technical review record and findings"
npm run packages -- --policy /path/to/approved-hosts.json review CANDIDATE --digest DIGEST --role editorial --reviewer REVIEWER_B --evidence "Editorial review record and findings"
npm run packages -- --policy /path/to/approved-hosts.json publish CANDIDATE
```

Publication revalidates the stored bytes, version bindings and approvals for the current source policy. An identical retry is idempotent. A conflicting immutable release fails atomically. Publication makes metadata visible; activation is a separate explicit choice.

```sh
npm run packages -- --policy /path/to/approved-hosts.json activate VENDOR CERT EXAM 1 --expected-generation 0
npm run packages -- list
npm run packages -- activity VENDOR CERT EXAM 1 ACTIVITY
```

Use generation zero only for the first activation of that edition. To change the default or roll it back to an earlier published revision, pass the generation from a fresh list. A stale generation fails even when the pointer has since returned to the same release. A policy change requires reviews that match the new policy before activation. For machine-readable stdout invoke `PYTHONPATH=services/api .venv/bin/python -m cloudforge.packages` directly with the same arguments.
