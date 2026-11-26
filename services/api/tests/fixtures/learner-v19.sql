-- Frozen empty schema from 8f5662f (schema v19), generated with SQLite.
CREATE TABLE attempts (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	lesson_id VARCHAR(80) DEFAULT 'cka-service-selectors' NOT NULL,
	lesson_revision INTEGER DEFAULT '1' NOT NULL,
	status VARCHAR(20) NOT NULL,
	revision INTEGER NOT NULL,
	started_at FLOAT NOT NULL,
	deadline_at FLOAT NOT NULL,
	submitted_at FLOAT,
	snapshot JSON NOT NULL,
	responses JSON NOT NULL,
	score INTEGER,
	PRIMARY KEY (id),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE auth_sessions (
	token_hash VARCHAR(64) NOT NULL,
	csrf_token VARCHAR(64) NOT NULL,
	user_id VARCHAR(36),
	expires_at FLOAT NOT NULL,
	PRIMARY KEY (token_hash),
	FOREIGN KEY(user_id) REFERENCES users (id)
);
CREATE TABLE coach_blocks (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	session_id VARCHAR(36) NOT NULL,
	booking_key VARCHAR(64) NOT NULL,
	scheduled_date VARCHAR(10) NOT NULL,
	date_reason TEXT NOT NULL,
	activity JSON NOT NULL,
	baseline_key VARCHAR(64) NOT NULL,
	attempt_id VARCHAR(36),
	revision INTEGER NOT NULL,
	status VARCHAR(16) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (owner_id, session_id, booking_key),
	FOREIGN KEY(owner_id) REFERENCES users (id),
	FOREIGN KEY(session_id) REFERENCES coach_sessions (id),
	FOREIGN KEY(attempt_id) REFERENCES attempts (id)
);
CREATE TABLE coach_sessions (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	started_at FLOAT NOT NULL,
	status VARCHAR(16) NOT NULL,
	revision INTEGER NOT NULL,
	state JSON NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE completions (
	owner_id VARCHAR(36) NOT NULL,
	lesson_id VARCHAR(80) NOT NULL,
	completed_at FLOAT NOT NULL,
	PRIMARY KEY (owner_id, lesson_id),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE course_finals (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	number INTEGER NOT NULL,
	revision INTEGER NOT NULL,
	snapshot JSON NOT NULL,
	responses JSON NOT NULL,
	manifests JSON NOT NULL,
	result JSON,
	PRIMARY KEY (id),
	UNIQUE (owner_id, number),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE course_positions (
	owner_id VARCHAR(36) NOT NULL,
	kind VARCHAR(12) NOT NULL,
	target_id VARCHAR(80) NOT NULL,
	PRIMARY KEY (owner_id),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE exercise_drafts (
	owner_id VARCHAR(36) NOT NULL,
	exercise_id VARCHAR(80) NOT NULL,
	exercise_revision INTEGER NOT NULL,
	revision INTEGER NOT NULL,
	manifest TEXT NOT NULL,
	updated_at FLOAT NOT NULL,
	PRIMARY KEY (owner_id, exercise_id),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE exercise_results (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	exercise_id VARCHAR(80) NOT NULL,
	draft_revision INTEGER NOT NULL,
	checked_at FLOAT NOT NULL,
	title VARCHAR(250) NOT NULL,
	exercise_revision INTEGER NOT NULL,
	grader_revision INTEGER NOT NULL,
	score INTEGER NOT NULL,
	total INTEGER NOT NULL,
	snapshot JSON NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (owner_id, exercise_id, draft_revision),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE followup_reviews (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	first_result_id VARCHAR(36),
	last_result_id VARCHAR(36),
	repaired_on VARCHAR(10) NOT NULL,
	reason TEXT NOT NULL,
	status VARCHAR(16) NOT NULL,
	revision INTEGER NOT NULL,
	scheduled_date VARCHAR(10),
	opened_on VARCHAR(10),
	outcome VARCHAR(24),
	recommendation TEXT,
	PRIMARY KEY (id),
	FOREIGN KEY(id) REFERENCES exercise_results (id),
	FOREIGN KEY(owner_id) REFERENCES users (id),
	FOREIGN KEY(first_result_id) REFERENCES exercise_results (id),
	FOREIGN KEY(last_result_id) REFERENCES exercise_results (id)
);
CREATE TABLE idempotency_records (
	id INTEGER NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	"key" VARCHAR(128) NOT NULL,
	attempt_id VARCHAR(36) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (owner_id, "key"),
	FOREIGN KEY(owner_id) REFERENCES users (id),
	FOREIGN KEY(attempt_id) REFERENCES attempts (id)
);
CREATE TABLE live_lab_backings (
	run_id VARCHAR(36) NOT NULL,
	identity JSON NOT NULL,
	PRIMARY KEY (run_id),
	FOREIGN KEY(run_id) REFERENCES live_lab_runs (id)
);
CREATE TABLE live_lab_events (
	id VARCHAR(36) NOT NULL,
	run_id VARCHAR(36) NOT NULL,
	ordinal INTEGER NOT NULL,
	stage VARCHAR(12) NOT NULL,
	status VARCHAR(12) NOT NULL,
	reason VARCHAR(20),
	fields JSON NOT NULL,
	created_at FLOAT NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (run_id, ordinal),
	FOREIGN KEY(run_id) REFERENCES live_lab_runs (id)
);
CREATE TABLE live_lab_preparations (
	run_id VARCHAR(36) NOT NULL,
	context VARCHAR(128),
	api_endpoint VARCHAR(260),
	cluster_uid VARCHAR(36),
	witness_uid VARCHAR(36),
	descendant_uids JSON NOT NULL,
	token VARCHAR(36),
	namespace_uid VARCHAR(36),
	PRIMARY KEY (run_id),
	UNIQUE (cluster_uid, namespace_uid),
	FOREIGN KEY(run_id) REFERENCES live_lab_runs (id)
);
CREATE TABLE live_lab_runs (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	number INTEGER NOT NULL,
	revision INTEGER NOT NULL,
	fixture_revision INTEGER NOT NULL,
	status VARCHAR(12) NOT NULL,
	next_stage VARCHAR(12),
	lab_type VARCHAR(16) DEFAULT 'service' NOT NULL,
	created_at FLOAT NOT NULL,
	namespace_uid VARCHAR(36),
	resource_uids JSON NOT NULL,
	create_tokens JSON NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (owner_id, number),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE live_practicals (
	run_id VARCHAR(36) NOT NULL,
	attempt_number INTEGER NOT NULL,
	variant VARCHAR(16) NOT NULL,
	started_at FLOAT,
	deadline FLOAT,
	hint_at FLOAT,
	expired_at FLOAT,
	result JSON,
	PRIMARY KEY (run_id),
	FOREIGN KEY(run_id) REFERENCES live_lab_runs (id)
);
CREATE TABLE login_limits (
	"key" VARCHAR(255) NOT NULL,
	failures INTEGER NOT NULL,
	window_started FLOAT NOT NULL,
	blocked_until FLOAT NOT NULL,
	PRIMARY KEY ("key")
);
CREATE TABLE note_practice_results (
	id VARCHAR(36) NOT NULL,
	practice_id VARCHAR(36) NOT NULL,
	submitted_revision INTEGER NOT NULL,
	checked_at FLOAT NOT NULL,
	snapshot JSON NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (practice_id, submitted_revision),
	FOREIGN KEY(practice_id) REFERENCES note_practices (id)
);
CREATE TABLE note_practices (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	note_id VARCHAR(36) NOT NULL,
	source_result_id VARCHAR(36) NOT NULL,
	fixture_id VARCHAR(80) NOT NULL,
	fixture_revision INTEGER NOT NULL,
	fixture JSON NOT NULL,
	revision INTEGER NOT NULL,
	selected_pod_ids JSON NOT NULL,
	no_pods_match BOOLEAN NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (owner_id, note_id),
	FOREIGN KEY(owner_id) REFERENCES users (id),
	FOREIGN KEY(source_result_id) REFERENCES exercise_results (id)
);
CREATE TABLE note_suggestion_dismissals (
	owner_id VARCHAR(36) NOT NULL,
	result_id VARCHAR(36) NOT NULL,
	PRIMARY KEY (owner_id, result_id),
	FOREIGN KEY(owner_id) REFERENCES users (id),
	FOREIGN KEY(result_id) REFERENCES exercise_results (id)
);
CREATE TABLE outage_results (
	id VARCHAR(36) NOT NULL,
	run_id VARCHAR(36) NOT NULL,
	draft_revision INTEGER NOT NULL,
	score INTEGER NOT NULL,
	outcome VARCHAR(24) NOT NULL,
	snapshot JSON NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (run_id, draft_revision),
	FOREIGN KEY(run_id) REFERENCES outage_runs (id)
);
CREATE TABLE outage_reviews (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	source_run_id VARCHAR(36) NOT NULL,
	source_miss_id VARCHAR(36) NOT NULL,
	objective_id VARCHAR(32) NOT NULL,
	run_id VARCHAR(36),
	first_result_id VARCHAR(36),
	last_result_id VARCHAR(36),
	repaired_on VARCHAR(10) NOT NULL,
	reason TEXT NOT NULL,
	status VARCHAR(16) NOT NULL,
	revision INTEGER NOT NULL,
	scheduled_date VARCHAR(10),
	opened_on VARCHAR(10),
	outcome VARCHAR(24),
	recommendation TEXT,
	PRIMARY KEY (id),
	FOREIGN KEY(id) REFERENCES outage_results (id),
	FOREIGN KEY(owner_id) REFERENCES users (id),
	FOREIGN KEY(source_run_id) REFERENCES outage_runs (id),
	FOREIGN KEY(source_miss_id) REFERENCES outage_results (id),
	UNIQUE (run_id),
	FOREIGN KEY(run_id) REFERENCES outage_runs (id),
	FOREIGN KEY(first_result_id) REFERENCES outage_results (id),
	FOREIGN KEY(last_result_id) REFERENCES outage_results (id)
);
CREATE TABLE outage_runs (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	sequence INTEGER NOT NULL,
	case_id VARCHAR(80) NOT NULL,
	case_revision INTEGER NOT NULL,
	status VARCHAR(16) NOT NULL,
	content JSON NOT NULL,
	draft JSON NOT NULL,
	inspected JSON NOT NULL,
	hints JSON NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (owner_id, sequence),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE overlay_results (
	id VARCHAR(36) NOT NULL,
	run_id VARCHAR(36) NOT NULL,
	draft_revision INTEGER NOT NULL,
	snapshot JSON NOT NULL,
	hint VARCHAR(500),
	PRIMARY KEY (id),
	UNIQUE (run_id, draft_revision),
	FOREIGN KEY(run_id) REFERENCES overlay_runs (id)
);
CREATE TABLE overlay_runs (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	variant VARCHAR(12) NOT NULL,
	fixture_revision INTEGER NOT NULL,
	inputs JSON NOT NULL,
	revision INTEGER NOT NULL,
	prediction JSON NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (owner_id, variant, fixture_revision),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE policy_connection_comparisons (
	result_id VARCHAR(36) NOT NULL,
	repair_miss_id VARCHAR(36),
	answer JSON NOT NULL,
	PRIMARY KEY (result_id),
	FOREIGN KEY(result_id) REFERENCES exercise_results (id),
	FOREIGN KEY(repair_miss_id) REFERENCES exercise_results (id)
);
CREATE TABLE schema_version (
	id INTEGER NOT NULL,
	version INTEGER NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE selector_notes (
	id VARCHAR(36) NOT NULL,
	owner_id VARCHAR(36) NOT NULL,
	result_id VARCHAR(36) NOT NULL,
	question VARCHAR(16) NOT NULL,
	failure_type VARCHAR(16) NOT NULL,
	text TEXT NOT NULL,
	evidence JSON NOT NULL,
	created_at FLOAT NOT NULL,
	updated_at FLOAT NOT NULL,
	revision INTEGER NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (owner_id, result_id, question),
	FOREIGN KEY(owner_id) REFERENCES users (id),
	FOREIGN KEY(result_id) REFERENCES exercise_results (id)
);
CREATE TABLE service_case_progress (
	owner_id VARCHAR(36) NOT NULL,
	exercise_id VARCHAR(80) NOT NULL,
	fixture_revision INTEGER NOT NULL,
	inspected JSON NOT NULL,
	hints JSON NOT NULL,
	diagnosis VARCHAR(16),
	PRIMARY KEY (owner_id, exercise_id, fixture_revision),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE storage_practice_links (
	source_event_id VARCHAR(36) NOT NULL,
	storage_run_id VARCHAR(36) NOT NULL,
	PRIMARY KEY (source_event_id),
	FOREIGN KEY(source_event_id) REFERENCES live_lab_events (id),
	FOREIGN KEY(storage_run_id) REFERENCES live_lab_runs (id)
);
CREATE TABLE study_plans (
	owner_id VARCHAR(36) NOT NULL,
	revision INTEGER NOT NULL,
	weekly_minutes INTEGER NOT NULL,
	start_date VARCHAR(10) NOT NULL,
	entries JSON NOT NULL,
	PRIMARY KEY (owner_id),
	FOREIGN KEY(owner_id) REFERENCES users (id)
);
CREATE TABLE users (
	id VARCHAR(36) NOT NULL,
	owner_slot INTEGER NOT NULL,
	email VARCHAR(254) NOT NULL,
	display_name VARCHAR(80) NOT NULL,
	password_hash VARCHAR(255) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (owner_slot),
	UNIQUE (email)
);
CREATE INDEX ix_attempts_owner_id ON attempts (owner_id);
CREATE INDEX ix_exercise_results_owner_id ON exercise_results (owner_id);
CREATE INDEX ix_coach_sessions_owner_id ON coach_sessions (owner_id);
CREATE INDEX ix_outage_runs_owner_id ON outage_runs (owner_id);
CREATE INDEX ix_course_finals_owner_id ON course_finals (owner_id);
CREATE INDEX ix_overlay_runs_owner_id ON overlay_runs (owner_id);
CREATE INDEX ix_live_lab_runs_owner_id ON live_lab_runs (owner_id);
CREATE INDEX ix_policy_connection_comparisons_repair_miss_id ON policy_connection_comparisons (repair_miss_id);
CREATE INDEX ix_followup_reviews_owner_id ON followup_reviews (owner_id);
CREATE INDEX ix_outage_results_run_id ON outage_results (run_id);
CREATE INDEX ix_coach_blocks_owner_id ON coach_blocks (owner_id);
CREATE INDEX ix_selector_notes_owner_id ON selector_notes (owner_id);
CREATE INDEX ix_note_practices_owner_id ON note_practices (owner_id);
CREATE INDEX ix_overlay_results_run_id ON overlay_results (run_id);
CREATE INDEX ix_live_lab_events_run_id ON live_lab_events (run_id);
CREATE INDEX ix_outage_reviews_owner_id ON outage_reviews (owner_id);
CREATE INDEX ix_note_practice_results_practice_id ON note_practice_results (practice_id);
CREATE INDEX ix_storage_practice_links_storage_run_id ON storage_practice_links (storage_run_id);
