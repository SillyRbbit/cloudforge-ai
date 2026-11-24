# ADR 0002 — Expand learning without rewriting evidence

Accepted for the second local MVP slice, November 24, 2026. Public shapes are recorded in `docs/SLICE2_CONTRACT.md`.

## Content boundary

Add five lessons to the existing Kubernetes Service lesson, for six lessons and thirty original concept questions. The source-backed topics are contexts, RBAC, Deployments, Services, persistent storage and troubleshooting. Each practice form still contains five questions and uses the existing server scoring/deadline boundary. This is a bounded starter pack; broader CKA preparation and practical execution remain out of scope.

The objective map groups CloudForge learning outcomes under the five official CKA domains. Domain names and weights are vendor metadata. The individual starter outcomes are authored by CloudForge and are not a complete reproduction of the official exam blueprint. Every domain includes visible uncovered outcomes and a link to the official curriculum. Studied lessons are self-report, not demonstrated practical competence or a weighted readiness estimate.

## Preserve existing records

Upgrade schema version1 to2 explicitly and additively before starting the new backend. Assign existing attempts to the original `cka-service-selectors` lesson/revision1. Do not regenerate their private snapshots, opaque option IDs, saved responses, scores, deadlines, ownership or idempotency records. Keep legacy lesson routes as aliases. Old lesson completion remains attached to the same owner and lesson ID.

A new attempt selects a lesson explicitly; an omitted lesson ID retains the original default for legacy callers. Resume an active attempt only within that lesson. Reusing an idempotency key with a different lesson is a conflict, preventing a retry from silently changing subject.

The coordinator creates a private SQLite backup before the live upgrade and compares old table columns after migration. Automated tests must include genuine old-schema records, repeated initialization, unknown-future-version rejection and cross-owner access failures. PostgreSQL receives the same migration and behavior checks before support is reported as verified for this slice.

## Plans as editable schedules

One persisted plan per owner stores weekly minutes, a date-only start, stable entry IDs, manual scheduled dates/skips and a revision for optimistic concurrency. Generation is deterministic and follows lesson prerequisites. One plan entry combines reading a lesson and its ten-minute practice; scheduled effort fits the weekly budget in seven-day windows anchored to the chosen start.

Plan completion is derived from recorded lesson completion and submitted concept practice, not an AI opinion or an independent mastery claim. Completed/skipped entries contribute no remaining minutes. Changing a lesson completion updates the activity checklist without rewriting dates. Manually moving an entry may create budget or prerequisite warnings; the application reports those and preserves the edit. Regeneration requires explicit user intent because it replaces the edited schedule.

Store calendar dates as YYYY-MM-DD without converting to UTC instants. Use the learner's local calendar date for the initial form value. Sessions and assessment timestamps remain UTC. No calendar account, reminder automation, external service or model call is needed for this slice.

## Boundaries retained

Local owner sign-in, account-scoped persistence, CSRF/Origin enforcement, loopback services and private grading keys remain unchanged. Source content and generated assessment forms are still code-backed in this slice; a general editorial publication system is later work. The public API never returns an unpublished answer key, even while objective and study-plan views aggregate progress.
