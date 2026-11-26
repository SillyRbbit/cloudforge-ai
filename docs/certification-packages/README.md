# Package descriptor v1 design fixtures

The [runtime descriptor schema](../../services/api/cloudforge/package_schemas/descriptor-v1.schema.json) describes an offline import envelope. The [CKA fixture](fixtures/cka.json) uses the pinned CKA v1.37 source identity from the existing curriculum. Both its sample domain and its activities are invented. The [synthetic second fixture](fixtures/design-cert.json) uses a reserved example domain and placeholder digests. Neither example is a training release. All activity digests in these examples represent illustrative references.

Run the design checks from the repository root after the usual project setup.

```sh
node docs/certification-packages/verify.mjs
```

The verifier uses the Draft 2020-12 validator already installed in the locked development tree. It checks the schema and references offline. Both fixtures use the local IDs `intro`, `check` and `objective-01`. The test distinguishes them by vendor, certification, exam version and package revision. A separate assertion changes the exam version in memory. Sources, mappings, prerequisites, components, strategy and validator pairs resolve inside the candidate and its trusted capabilities. The sample capabilities exercise single selection and ordered responses. Neither sample grants lab permissions.

## Meaning of the envelope

| Field | Proposed interpretation |
| --- | --- |
| `descriptor_version` | Version of the document grammar. |
| `manifest` | Immutable release identity, curriculum, source pins and activity graph. Keys of the activity and objective maps are package-local identifiers. Preserve exact member revisions in frozen records. |
| `sources` and `curriculum` | The curriculum binds its versioned domain and objective graph to named sources. Each source has an HTTPS location, a publisher revision or dated capture identifier, and a SHA-256 over the captured bytes. Exact and ranged domain weights are supported. A curriculum-specific policy supplies additional constraints. |
| `content_sha256` and `private_grading_sha256` | Separate references into verified package blobs. Serving learner-safe content requires a validated public projection. A digest is an integrity check, never access authorization. |
| `strategy_id`, `validator_id`, `adapter_id` | Versioned names resolved through trusted application capabilities. Capability implementations, runtime credentials and commands stay outside descriptors. |
| `review_refs` | Opaque, separately resolvable review record identifiers. An empty object permits an import draft. A trusted publisher must check independent technical and editorial decisions, reviewer identities, scope, dates, review evidence and exact manifest digest before activation. Review references sit outside the reviewed manifest so an attestation can bind that manifest without a circular digest. |

## Verification boundaries

The harness exercises schema shape, local graph closure, capability matching, normalized identity tuples, weights, and safe grading-material references. Fields such as inline keys, commands or a self-declared approval flag fail the closed schema. The JSON Schema alone cannot establish origin, ensure retained byte digests match the referenced content, or authenticate a review.

The Phase 1 design requires the importer to reject duplicate JSON members before normal parsing, strictly validate referenced blob formats and byte sizes, verify source provenance and digests, and apply certification-specific editorial rules. The publisher must refuse every `design-fixture`, drafts with missing or untrusted attestations, unsupported capabilities, reused immutable revisions, and changed dependencies. A successful schema check grants no authority to publish, activate a release, run a lab or award learner credit. Phase 2 implements the bounded lesson and single-select profile. The ordered-response capability shown in the design harness remains illustrative. See the [operator guide](../CERTIFICATION_REGISTRY.md) for executable commands, review authority and supported source formats. The existing CKA paths continue to own its releases and grades.
