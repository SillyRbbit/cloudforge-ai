# Slice 2 — additive learning contract

Keep auth/CSRF and legacy /v1/lesson and /v1/lesson/completion aliases for cka-service-selectors. Preserve existing owner/session/completion/attempt data. Scope six original lessons / 30 questions (five per lesson), all server scored. No AI/labs/public identity changes.

## Content and objectives

Lesson IDs in prerequisite order: `cka-contexts`, `cka-rbac`, `cka-deployments`, `cka-service-selectors` (existing ID/revision1 preserved), `cka-storage`, `cka-troubleshooting`.

`GET /v1/lessons` -> `{lessons:LessonSummary[]}`. LessonSummary fields `{id,revision,title,subtitle,minutes,domain,domain_id,objective_ids:string[],prerequisite_ids:string[],completed:boolean,completed_at:string|null,question_count:5,best_score:number|null,attempt_count:number,active_attempt_id:string|null}`. Domain ID strings: `cluster`, `workloads`, `networking`, `storage`, `troubleshooting`.

`GET /v1/lessons/{lesson_id}` -> LessonResponse (existing fields plus domain_id, objective_ids, prerequisite_ids). `PUT /v1/lessons/{lesson_id}/completion` `{completed:boolean}` -> existing CompletionResponse. Unknown ID404. Auth+owner scope throughout.

`GET /v1/objectives` -> ObjectiveMapResponse `{title,scope,source_url,verified_on,domains:[{id,title,weight_percent,objectives:[{id,title,lesson_ids:string[],status:"not_covered"|"not_started"|"in_progress"|"studied",completed_lessons:number,total_lessons:number}]}]}`. Five official domain weights25/15/20/10/30. Objective titles are original CloudForge starter learning outcomes, not a claim to reproduce the full official blueprint. At least one uncovered outcome per domain; ~12–16 outcomes total. scope explains partial map; source links official full curriculum. An outcome with no lessons is not_covered; all linked lessons complete -> studied (self-report), some progress -> in_progress. No practical readiness or weighted mastery score.

## Practice/progress additions

`POST /v1/attempts` now accepts `{lesson_id?:string}` default legacy service lesson; freezes five questions for that lesson. At most one active attempt per owner PER LESSON. Same Idempotency-Key with a different lesson ->409. Idempotent same request returns same attempt. `AttemptResponse` gains `{lesson_id,lesson_title,lesson_revision}`; existing total5/timer600s/fields unchanged. Old rows migrate to service lesson revision1 without modifying snapshot/responses/scores/deadline.

`GET /v1/progress` keeps old fields compatible (legacy lesson_completed/completed_at still service lesson; attempt aggregates can remain overall) and gains `{completed_lessons:number,total_lessons:6,available_questions:30}`. Frontend uses catalog for per-lesson progress and correct attempt selection. Each LessonSummary shows owner-specific attempts and best score; no answered-item count advertised as fresh evidence.

## Study plan

`GET /v1/study-plan` -> StudyPlanResponse `{plan:StudyPlan|null}`. No auto-generation or writes on read other than normal expiry. `PUT /v1/study-plan` `{weekly_minutes:int(30..600),start_date:"YYYY-MM-DD",revision:int|null}` creates/regenerates plan. revision null only creates if absent; mismatched revision409. Regeneration explicitly replaces edited dates/skips; UI labels button and confirms in-page intent before regeneration. All mutations locked on owner; increment plan revision.

StudyPlan `{revision,weekly_minutes,start_date,entries:PlanEntry[],remaining_minutes:number,warnings:string[]}`.
PlanEntry `{id,lesson_id,title,estimated_minutes,scheduled_date,completed:boolean,skipped:boolean}`. One lesson+practice pair per row, cost lesson.minutes+10, all lessons <=20min so each pair<=30. Generate in prerequisite order, max one entry per date, no generated week exceeds weekly_minutes; week is a seven-day bucket anchored to start_date. Include all six rows, including completed ones for context; completed rows cost zero in scheduling/remaining work. Completed derives from lesson self-report AND at least one submitted practice for that lesson (expired alone insufficient). This is an activity checklist, not competency. Don't rewrite past attempts when toggling lesson completion.

`PATCH /v1/study-plan/entries/{entry_id}` `{revision:int,scheduled_date?:"YYYY-MM-DD",skipped?:boolean}` changes at least one field and returns StudyPlanResponse. Reject impossible dates or dates before plan start. Entry IDs belong only to owner plan; foreign404. Preserve manual edits on refresh/login; unrelated lesson updates do not regenerate dates. Skip/unskip is an owner preference, not mastery. Warn on manual weekly budget overrun or prerequisite date/order conflicts; do not silently reschedule edits. remaining_minutes excludes completed/skipped rows. Warnings explain any overload in plain language.

## Storage and checks

Schema version2 additive migration: existing Attempt gains lesson_id and lesson_revision; add owner-specific study plan table storing settings/version/entries. Explicit transactional, repeatable v1->v2 upgrade must preserve all old record values and reject unknown future schema before modifications. Root backs up live DB before upgrade. Test old-schema fixture with real original data, repeated upgrade, active attempt restart, all lesson banks, valid objective mappings, plan budgets/prerequisite order/manual edits/CAS, cross-owner denial and no key leakage. SQLite and PostgreSQL both supported only after checks. No new runtime libraries required.
