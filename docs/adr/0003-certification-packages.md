# ADR 0003 — Scope content by release and learning by enrollment

**Status:** the local Phase 2 implementation adopts scoped immutable releases and the operator publication workflow. Phase 3 adopts CKA enrollment ownership and frozen assessment provenance in learner schema 20. [Migration details](../ENROLLMENT_MIGRATION.md) [Implemented surface](../CERTIFICATION_REGISTRY.md)

## Decision

Keep one local FastAPI service, one SQLAlchemy database and the existing Next.js client. Add a versioned catalog inside the API. A certification identifies a credential track, an edition identifies the exam blueprint being studied, and a package release identifies an immutable delivery of content for that edition. Register vendors independently of certification display names. Treat the exam code and human title as metadata. Different credential tracks may eventually share an exam or change names.

Use the tuple **vendor ID, certification ID, exam version, package revision** for exact release lookup. A release also pins a curriculum revision and digest. For example, CKA pack 4 is the fourth delivery of content for the same observed v1.37 curriculum. Retain the existing pack ID, revision, file bytes and hashes as legacy aliases. Use one curated package lineage per certification edition in the first implementation. Adding another release with the same tuple and different bytes is a conflict. Local domain, objective, lesson and assessment IDs are meaningful only inside their owning scope.

An enrollment belongs to one owner and one edition. Its current release determines which materials are offered for new work. An assignment binds a concrete release, form, strategy and version at creation. Previously assigned work resumes with its frozen inputs. The owner can study two exam editions independently. New activation affects availability for new enrollments. Moving an existing enrollment to a later compatible release requires a checked transition and an explicit learner choice. Retiring a release removes it from new selection and retains it for historical reads.

## Boundaries

- Keep the existing CKA graders, coaching rules and terminal verifier as trusted host capabilities. Packages declare supported, versioned capabilities and curated data. Only deployed, reviewed application code implements handlers. Rendering a catalog, selecting a card or enrolling grants no execution authority.
- The account service continues to own authentication and CSRF protection. A catalog is a projection of published metadata. An enrollment is the owner boundary for progress, plan entries, new attempts, coaching and learner actions. Record-level lookups verify ownership and scope even for globally unique IDs.
- Existing CKA API paths and app bookmarks resolve to CKA regardless of the learner’s later selection. New versioned contracts may support question formats and progress displays beyond the legacy five-question form.
- Keep study, knowledge, static validation, supplied snapshots, actual renders, guided observations, timed observations and cleanup distinct. Competency relationships can suggest relevant practice or link to original evidence. Only the destination assessment’s own scoring policy can give it a passing result.

## Consequences and alternatives

Prefixing new lesson IDs alone would leave owner-only plan keys, attempt lookups and UI caches capable of mixing data. A global current-certification flag would also make two tabs disagree about which course a submission targets. Binding routes, commands and records to enrollment solves both problems. Separate services or duplicate learning tables per certification would require independent migrations, scorers and history readers for equivalent work. The chosen approach changes several existing keys once and keeps the application’s service boundaries.

The release catalog now exposes the original CKA archives and separately reviewed packages. Disposable fixtures verified colliding local IDs and concurrently accessible curriculum revisions. Legacy CKA routes now use the account’s CKA enrollment. Phase 4 adds the learner catalog and tab-local enrollment selection. Portable assignments bind to their edition and published revision. [Learner and API behavior](../COURSE_SWITCHING.md) The [implementation design](../MULTI_CERTIFICATION.md) specifies the acceptance gates and staged cutover.
