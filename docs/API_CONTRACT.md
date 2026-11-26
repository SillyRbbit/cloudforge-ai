# First-slice contract v1

Schema 20 resolves existing CKA course and result URLs through the authenticated owner’s CKA enrollment. Historical URLs and HTTP response shapes are preserved. A result from another enrollment returns 404 even under the same account. [Enrollment migration](ENROLLMENT_MIGRATION.md)

This document records the original compatibility surface. The second slice extends it through `docs/SLICE2_CONTRACT.md`; the original single-lesson routes remain aliases for the Service lesson. Generated `packages/contracts/openapi.json` and `schema.d.ts` describe the integrated implementation.

Browser calls same-origin `/api/v1/...`; Next.js proxies to backend `/v1/...` at 127.0.0.1:8000. Backend auth uses opaque HttpOnly SameSite=Strict cookie `cf_session`; server sessions persistent in DB. All mutations (including initial setup/login) require `X-CSRF-Token` from session response, and permitted Origin. Every response containing personal/session/assessment data is no-store. Unknown foreign attempt returns 404. Standard errors `{code,message,details?}`.

The current [objective evidence contract](OBJECTIVE_EVIDENCE.md) extends the read surface for three CKA objectives. The original interfaces below retain their historical scope.

## Certification catalog and enrolled courses

The owner can browse activated editions, explicitly enroll and reopen a course by its enrollment ID. Scoped endpoints cover progress, lessons, positions, study dates and server-scored attempts. The URL identifies the enrollment separately on every call. [Course API and status codes](COURSE_SWITCHING.md#http-contract)

## Certification releases

`GET /v1/certifications/releases` requires the local owner session and returns `{releases, active}`. Each published row includes vendor, certification, exam version, numeric package revision, title, curriculum revision and digest. Active rows also include the activation generation; the legacy CKA row uses null. Staged candidates and operator attestations stay private. Reading creates no registry or enrollment. Unauthenticated requests return 401 and an unreadable registry returns 503. The [operator guide](CERTIFICATION_REGISTRY.md) describes the separate local write commands.

## Session

`GET /v1/auth/session` -> `{user: null | {id,email,display_name}, csrf_token: string, setup_required: boolean}`. Creates anonymous CSRF session if necessary. `POST /v1/auth/setup` `{email,password,display_name}` atomically creates the sole owner, only if unconfigured, and signs in. `POST /v1/auth/login` `{email,password}` signs in. Both return session shape and rotate cookie/token; password 12–128 characters. `POST /v1/auth/logout` revokes session and returns fresh anonymous session shape. No public registration after setup. Local-only profile, no default credentials. Invalid login generic 401 and bounded rate limiting. Argon2id hashing.

## Content and progress

`GET /v1/lesson` -> `{id,revision,title,subtitle,minutes,domain,sections:[{heading,paragraphs:string[],code?:string}],sources:[{title,url}],completed:boolean,completed_at:string|null}`. One original lesson ID `cka-service-selectors`, revision 1. No quiz answers embedded in lesson metadata.

`PUT /v1/lesson/completion` `{completed:boolean}` -> `{completed,completed_at}`. Owner scoped, idempotent, self-report only.

`GET /v1/progress` -> `{lesson_completed:boolean,completed_at:string|null,attempt_count:number,best_score:number|null,total_questions:5,latest_attempt:Attempt|null,active_attempt_id:string|null,practical_evidence:"not_assessed"}`. Counts/best reflect submitted/expired scored attempts, zero attempts has null score. No fixture stats.

## Attempts

`POST /v1/attempts` `{}` plus `Idempotency-Key` -> Attempt. Resume existing active attempt instead of duplicating; freeze five item revisions and server answer keys privately in DB, 10-minute deadline.

`GET /v1/attempts/{id}` -> Attempt; if deadline passed, atomically expire and score.

`PUT /v1/attempts/{id}/responses/{item_id}` `{option_id:string|null, revision:number}` -> Attempt. revision is current attempt revision for optimistic locking; accepted mutation increments revision. Stale returns409; invalid item/option422; closed attempt409. Reject writes at/after server deadline and finalize expiry. No score before closure.

`POST /v1/attempts/{id}/submit` `{}` -> Attempt; same final score returned on retries. Deadline already passed yields expired result. All scoring transactionally on server, blank0, no client score accepted. SQLite BEGIN IMMEDIATE or PostgreSQL row locking required to prevent double-submit/save races.

Attempt = `{id,status:"in_progress"|"submitted"|"expired",revision:number,started_at:string,deadline_at:string,server_now:string,submitted_at:string|null,questions:[{id,prompt,options:[{id,text}],selected_option_id:string|null}],score:number|null,total:5,review:null|[{item_id,correct:boolean,correct_option_id:string,explanation:string}]}`.

Keys/rationales absent from active attempts, frontend fixtures and progress. Review only after finalization. Use stable opaque item/option IDs without correct-answer meaning. Repeated practice is explicitly not fresh evidence or CKA readiness.

## Health

`GET /health` -> `{status:"ok"}` after initialized DB. Add schema-backed OpenAPI types; no generated implementation claims until generation verified.
