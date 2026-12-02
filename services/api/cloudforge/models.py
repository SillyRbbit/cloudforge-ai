"""Private assessment snapshots never cross the API boundary."""

from sqlalchemy import CheckConstraint, JSON, Float, ForeignKey, Integer, String, Text, UniqueConstraint, event, select
from sqlalchemy.orm import DeclarativeBase, Mapped, column_property, declared_attr, mapped_column, synonym


class Base(DeclarativeBase):
    pass


class SchemaVersion(Base):
    __tablename__ = "schema_version"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(Integer)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_slot: Mapped[int] = mapped_column(Integer, unique=True, default=1)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(255))


class BetaInvitation(Base):
    __tablename__ = "beta_invitation"
    __table_args__ = (CheckConstraint("id = 1", name="ck_one_beta_invitation"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254))
    code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[float] = mapped_column(Float)
    redeemed_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class BetaRecovery(Base):
    __tablename__ = "beta_recovery"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[float] = mapped_column(Float)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    expires_at: Mapped[float] = mapped_column(Float)


class LoginLimit(Base):
    __tablename__ = "login_limits"
    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    window_started: Mapped[float] = mapped_column(Float)
    blocked_until: Mapped[float] = mapped_column(Float, default=0)


class Enrollment(Base):
    __tablename__ = "enrollments"
    __table_args__ = (
        UniqueConstraint("owner_id", "vendor_id", "certification_id", "exam_version"),
        CheckConstraint("package_revision >= 1", name="ck_enrollment_package_revision"),
        # The established CKA edition uses the account ID as its compatibility enrollment ID.
        CheckConstraint("(vendor_id = 'cncf' AND certification_id = 'cka' AND exam_version = 'v1.37') "
                        "= (id = owner_id)", name="ck_legacy_cka_identity"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    vendor_id: Mapped[str] = mapped_column(String(80))
    certification_id: Mapped[str] = mapped_column(String(80))
    exam_version: Mapped[str] = mapped_column(String(80))
    package_revision: Mapped[int] = mapped_column(Integer)


def cka_enrollment_values(owner_id, revision):
    return dict(id=owner_id, owner_id=owner_id, vendor_id="cncf", certification_id="cka",
                exam_version="v1.37", package_revision=revision)


@event.listens_for(User, "after_insert")
def _enroll_new_cka_owner(_mapper, connection, user):
    revision = getattr(user, "_cka_package_revision", None)
    if revision is None:
        from .catalog import ACTIVE_PACK_REVISION
        revision = ACTIVE_PACK_REVISION
    connection.execute(Enrollment.__table__.insert(), cka_enrollment_values(user.id, revision))


class EnrollmentScoped:
    # Old CKA service code uses the compatibility enrollment ID where it called this field owner_id.
    @declared_attr
    def owner_id(cls):
        return synonym("enrollment_id")


class Completion(EnrollmentScoped, Base):
    __tablename__ = "completions"
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), primary_key=True)
    lesson_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    completed_at: Mapped[float] = mapped_column(Float)


class Attempt(EnrollmentScoped, Base):
    __tablename__ = "attempts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    lesson_id: Mapped[str] = mapped_column(String(80), default="cka-service-selectors", server_default="cka-service-selectors")
    lesson_revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    status: Mapped[str] = mapped_column(String(20), default="in_progress")
    revision: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[float] = mapped_column(Float)
    deadline_at: Mapped[float] = mapped_column(Float)
    submitted_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    package_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot: Mapped[list] = mapped_column(JSON)
    responses: Mapped[dict] = mapped_column(JSON, default=dict)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)


class IdempotencyRecord(EnrollmentScoped, Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("enrollment_id", "key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"))
    key: Mapped[str] = mapped_column(String(128))
    attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id"))


class StudyPlan(EnrollmentScoped, Base):
    __tablename__ = "study_plans"
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer)
    weekly_minutes: Mapped[int] = mapped_column(Integer)
    start_date: Mapped[str] = mapped_column(String(10))
    entries: Mapped[list] = mapped_column(JSON)


class ExerciseDraft(EnrollmentScoped, Base):
    __tablename__ = "exercise_drafts"
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), primary_key=True)
    exercise_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    exercise_revision: Mapped[int] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer)
    manifest: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[float] = mapped_column(Float)


class ServiceCaseProgress(EnrollmentScoped, Base):
    __tablename__ = "service_case_progress"
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), primary_key=True)
    exercise_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    fixture_revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    inspected: Mapped[list] = mapped_column(JSON, default=list)
    hints: Mapped[list] = mapped_column(JSON, default=list)
    diagnosis: Mapped[str | None] = mapped_column(String(16), nullable=True)


class ExerciseResult(EnrollmentScoped, Base):
    __tablename__ = "exercise_results"
    __table_args__ = (UniqueConstraint("enrollment_id", "exercise_id", "draft_revision"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    exercise_id: Mapped[str] = mapped_column(String(80))
    draft_revision: Mapped[int] = mapped_column(Integer)
    checked_at: Mapped[float] = mapped_column(Float)
    title: Mapped[str] = mapped_column(String(250))
    exercise_revision: Mapped[int] = mapped_column(Integer)
    grader_revision: Mapped[int] = mapped_column(Integer)
    score: Mapped[int] = mapped_column(Integer)
    total: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON)

class PolicyConnectionComparison(Base):
    __tablename__ = "policy_connection_comparisons"
    result_id: Mapped[str] = mapped_column(ForeignKey("exercise_results.id"), primary_key=True)
    # The open miss when help was requested can differ from the viewed result.
    repair_miss_id: Mapped[str | None] = mapped_column(ForeignKey("exercise_results.id"), index=True)
    answer: Mapped[dict] = mapped_column(JSON)


class CoachSession(EnrollmentScoped, Base):
    __tablename__ = "coach_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    started_at: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16))
    revision: Mapped[int] = mapped_column(Integer)
    state: Mapped[dict] = mapped_column(JSON)


class ReviewSchedule:
    repaired_on: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    revision: Mapped[int] = mapped_column(Integer)
    scheduled_date: Mapped[str | None] = mapped_column(String(10))
    opened_on: Mapped[str | None] = mapped_column(String(10))
    outcome: Mapped[str | None] = mapped_column(String(24))
    recommendation: Mapped[str | None] = mapped_column(Text)


class FollowupReview(EnrollmentScoped, ReviewSchedule, Base):
    __tablename__ = "followup_reviews"
    # One offer per repaired result, even when a later coach session inherits it.
    id: Mapped[str] = mapped_column(ForeignKey("exercise_results.id"), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    # Route both old and new invitations using the immutable original checked result.
    source_exercise_id = column_property(select(ExerciseResult.exercise_id).where(ExerciseResult.id == id)
                                         .correlate_except(ExerciseResult).scalar_subquery())
    first_result_id: Mapped[str | None] = mapped_column(ForeignKey("exercise_results.id"))
    last_result_id: Mapped[str | None] = mapped_column(ForeignKey("exercise_results.id"))


class OutageRun(EnrollmentScoped, Base):
    __tablename__ = "outage_runs"
    __table_args__ = (UniqueConstraint("enrollment_id", "sequence"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    case_id: Mapped[str] = mapped_column(String(80))
    case_revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    # Pin both public evidence and private rubric when assigning the run.
    content: Mapped[dict] = mapped_column(JSON)
    draft: Mapped[dict] = mapped_column(JSON)
    inspected: Mapped[list] = mapped_column(JSON)
    hints: Mapped[list] = mapped_column(JSON)


class OutageCheckedResult(Base):
    __tablename__ = "outage_results"
    __table_args__ = (UniqueConstraint("run_id", "draft_revision"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("outage_runs.id"), index=True)
    draft_revision: Mapped[int] = mapped_column(Integer)
    score: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(24))
    snapshot: Mapped[dict] = mapped_column(JSON)


class OutageReview(EnrollmentScoped, ReviewSchedule, Base):
    __tablename__ = "outage_reviews"
    id: Mapped[str] = mapped_column(ForeignKey("outage_results.id"), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    source_run_id: Mapped[str] = mapped_column(ForeignKey("outage_runs.id"))
    source_miss_id: Mapped[str] = mapped_column(ForeignKey("outage_results.id"))
    # Scope of the original repair. The delayed assignment is cross-objective.
    objective_id: Mapped[str] = mapped_column(String(32))
    run_id: Mapped[str | None] = mapped_column(ForeignKey("outage_runs.id"), unique=True)
    first_result_id: Mapped[str | None] = mapped_column(ForeignKey("outage_results.id"))
    last_result_id: Mapped[str | None] = mapped_column(ForeignKey("outage_results.id"))


class CoachBlock(EnrollmentScoped, Base):
    __tablename__ = "coach_blocks"
    __table_args__ = (UniqueConstraint("enrollment_id", "session_id", "booking_key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("coach_sessions.id"))
    booking_key: Mapped[str] = mapped_column(String(64))
    scheduled_date: Mapped[str] = mapped_column(String(10))
    date_reason: Mapped[str] = mapped_column(Text)
    activity: Mapped[dict] = mapped_column(JSON)
    # Latest dashboard evidence at booking/switch; a learner can book a redirected activity.
    baseline_key: Mapped[str] = mapped_column(String(64))
    attempt_id: Mapped[str | None] = mapped_column(ForeignKey("attempts.id"))
    revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))


class SelectorNote(EnrollmentScoped, Base):
    __tablename__ = "selector_notes"
    __table_args__ = (UniqueConstraint("enrollment_id", "result_id", "question"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    result_id: Mapped[str] = mapped_column(ForeignKey("exercise_results.id"))
    question: Mapped[str] = mapped_column(String(16))
    failure_type: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[float] = mapped_column(Float)
    revision: Mapped[int] = mapped_column(Integer)


class NoteSuggestionDismissal(EnrollmentScoped, Base):
    __tablename__ = "note_suggestion_dismissals"
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), primary_key=True)
    result_id: Mapped[str] = mapped_column(ForeignKey("exercise_results.id"), primary_key=True)


class NotePractice(EnrollmentScoped, Base):
    __tablename__ = "note_practices"
    __table_args__ = (UniqueConstraint("enrollment_id", "note_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    # Historical source ID survives deletion of the learner's editable note.
    note_id: Mapped[str] = mapped_column(String(36))
    source_result_id: Mapped[str] = mapped_column(ForeignKey("exercise_results.id"))
    fixture_id: Mapped[str] = mapped_column(String(80))
    fixture_revision: Mapped[int] = mapped_column(Integer)
    fixture: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer)
    selected_pod_ids: Mapped[list] = mapped_column(JSON)
    no_pods_match: Mapped[bool]


class NotePracticeResult(Base):
    __tablename__ = "note_practice_results"
    __table_args__ = (UniqueConstraint("practice_id", "submitted_revision"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    practice_id: Mapped[str] = mapped_column(ForeignKey("note_practices.id"), index=True)
    submitted_revision: Mapped[int] = mapped_column(Integer)
    checked_at: Mapped[float] = mapped_column(Float)
    snapshot: Mapped[dict] = mapped_column(JSON)


class CoursePosition(EnrollmentScoped, Base):
    __tablename__ = "course_positions"
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(12))
    target_id: Mapped[str] = mapped_column(String(80))


class CourseFinal(EnrollmentScoped, Base):
    __tablename__ = "course_finals"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("enrollment_id", "number"),)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    package_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot: Mapped[dict] = mapped_column(JSON)
    responses: Mapped[dict] = mapped_column(JSON, default=dict)
    manifests: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)


class OverlayRun(EnrollmentScoped, Base):
    __tablename__ = "overlay_runs"
    __table_args__ = (UniqueConstraint("enrollment_id", "variant", "fixture_revision"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    variant: Mapped[str] = mapped_column(String(12))
    fixture_revision: Mapped[int] = mapped_column(Integer)
    inputs: Mapped[list] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer)
    prediction: Mapped[dict] = mapped_column(JSON)


class OverlayResult(Base):
    __tablename__ = "overlay_results"
    __table_args__ = (UniqueConstraint("run_id", "draft_revision"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("overlay_runs.id"), index=True)
    draft_revision: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON)
    hint: Mapped[str | None] = mapped_column(String(500))


class LiveLabRun(EnrollmentScoped, Base):
    __tablename__ = "live_lab_runs"
    __table_args__ = (UniqueConstraint("enrollment_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    revision: Mapped[int] = mapped_column(Integer)
    fixture_revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12))
    next_stage: Mapped[str | None] = mapped_column(String(12))
    lab_type: Mapped[str] = mapped_column(String(16), server_default="service", default="service")
    created_at: Mapped[float] = mapped_column(Float)
    namespace_uid: Mapped[str | None] = mapped_column(String(36))
    resource_uids: Mapped[dict] = mapped_column(JSON)
    create_tokens: Mapped[dict] = mapped_column(JSON)


class LiveLabPreparation(Base):
    """Private terminal reservation. Legacy runs have no preparation row."""
    __tablename__ = "live_lab_preparations"
    __table_args__ = (UniqueConstraint("cluster_uid", "namespace_uid"),)
    run_id: Mapped[str] = mapped_column(ForeignKey("live_lab_runs.id"), primary_key=True)
    context: Mapped[str | None] = mapped_column(String(128))
    api_endpoint: Mapped[str | None] = mapped_column(String(260))
    cluster_uid: Mapped[str | None] = mapped_column(String(36))
    witness_uid: Mapped[str | None] = mapped_column(String(36))
    descendant_uids: Mapped[list] = mapped_column(JSON, default=list)
    token: Mapped[str | None] = mapped_column(String(36))
    namespace_uid: Mapped[str | None] = mapped_column(String(36))


class LiveLabBacking(Base):
    """Bind the discovered local PV and node before removing a claim."""
    __tablename__ = "live_lab_backings"
    run_id: Mapped[str] = mapped_column(ForeignKey("live_lab_runs.id"), primary_key=True)
    identity: Mapped[dict] = mapped_column(JSON)


class LivePractical(Base):
    """Independent timed assessment state. The release of a rubric is tied to a saved submission."""
    __tablename__ = "live_practicals"
    adapter_id: Mapped[str] = mapped_column(String(80))
    adapter_revision: Mapped[int] = mapped_column(Integer)
    run_id: Mapped[str] = mapped_column(ForeignKey("live_lab_runs.id"), primary_key=True)
    attempt_number: Mapped[int] = mapped_column(Integer)
    variant: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[float | None] = mapped_column(Float)
    deadline: Mapped[float | None] = mapped_column(Float)
    hint_at: Mapped[float | None] = mapped_column(Float)
    expired_at: Mapped[float | None] = mapped_column(Float)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class LiveLabEvent(Base):
    __tablename__ = "live_lab_events"
    __table_args__ = (UniqueConstraint("run_id", "ordinal"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("live_lab_runs.id"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str | None] = mapped_column(String(20))
    fields: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[float] = mapped_column(Float)


class StoragePracticeLink(Base):
    """Each immutable timed storage miss can link to one guided run."""
    __tablename__ = "storage_practice_links"
    source_event_id: Mapped[str] = mapped_column(ForeignKey("live_lab_events.id"), primary_key=True)
    storage_run_id: Mapped[str] = mapped_column(ForeignKey("live_lab_runs.id"), index=True)


class ServicePracticeLink(Base):
    """One explicitly linked guided Service run for an exact timed submit event."""
    __tablename__ = "service_practice_links"
    source_event_id: Mapped[str] = mapped_column(ForeignKey("live_lab_events.id"), primary_key=True)
    service_run_id: Mapped[str] = mapped_column(ForeignKey("live_lab_runs.id"), index=True)


class FoundryLabRun(Base):
    """The optional AI-103 lab has independent approval, observations and review."""
    __tablename__ = "foundry_lab_runs"
    __table_args__ = (UniqueConstraint("enrollment_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    previous_id: Mapped[str | None] = mapped_column(String(36))
    package_revision: Mapped[int] = mapped_column(Integer)
    package_digest: Mapped[str] = mapped_column(String(64))
    fixture_revision: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(12))
    approval: Mapped[dict] = mapped_column(JSON)
    started_at: Mapped[float] = mapped_column(Float)
    deadline: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(24))
    preflight_at: Mapped[float | None] = mapped_column(Float)
    inventory: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    answers: Mapped[list] = mapped_column(JSON, default=list)
    review: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    reviewed_at: Mapped[float | None] = mapped_column(Float)
    failure_reason: Mapped[str | None] = mapped_column(String(40))
    cleanup_issue: Mapped[str | None] = mapped_column(String(40))
    cleanup_verified_at: Mapped[float | None] = mapped_column(Float)


class FoundryClaimPracticeLink(Base):
    """One explicit practice acceptance for one immutable learner-reviewed answer."""
    __tablename__ = "foundry_claim_practice_links"
    __table_args__ = (CheckConstraint("question_id IN ('count', 'restock')"),)
    foundry_attempt_id: Mapped[str] = mapped_column(ForeignKey("foundry_lab_runs.id"), primary_key=True)
    question_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    practice_attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id"), index=True)
    accepted_at: Mapped[float] = mapped_column(Float)


class FoundryClaimPracticeRetry(Base):
    """An accepted retry has one parent result and inherits its original reviewed sources."""
    __tablename__ = "foundry_claim_practice_retries"
    __table_args__ = (CheckConstraint("parent_id <> retry_id AND root_id <> retry_id"),)
    parent_id: Mapped[str] = mapped_column(ForeignKey("attempts.id"), primary_key=True)
    retry_id: Mapped[str] = mapped_column(ForeignKey("attempts.id"), unique=True)
    root_id: Mapped[str] = mapped_column(ForeignKey("attempts.id"))
    accepted_at: Mapped[float] = mapped_column(Float)


class FoundryFreshClaimPractice(Base):
    __tablename__ = "foundry_fresh_claim_practices"
    __table_args__ = (UniqueConstraint("source_attempt_id", "question_id", "option_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    source_attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id"))
    question_id: Mapped[str] = mapped_column(String(36))
    option_id: Mapped[str] = mapped_column(String(36))
    item_id: Mapped[str] = mapped_column(String(80))
    item_revision: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON)
    prior_exposure: Mapped[bool]
    assigned_at: Mapped[float] = mapped_column(Float)


class FoundryFreshClaimCheck(Base):
    __tablename__ = "foundry_fresh_claim_checks"
    __table_args__ = (CheckConstraint("number > 0"),)
    practice_id: Mapped[str] = mapped_column(ForeignKey("foundry_fresh_claim_practices.id"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    answer: Mapped[bool]
    correct: Mapped[bool]
    outcome: Mapped[str] = mapped_column(String(24))
    explanation: Mapped[str] = mapped_column(Text)
    checked_at: Mapped[float] = mapped_column(Float)


class FoundryDelayedClaimReview(Base):
    """A saved scheduling decision, followed by an optional separately frozen assignment."""
    __tablename__ = "foundry_delayed_claim_reviews"
    id: Mapped[str] = mapped_column(ForeignKey("foundry_fresh_claim_practices.id"), primary_key=True)
    source_check_number: Mapped[int] = mapped_column(Integer)
    repaired_on: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    revision: Mapped[int] = mapped_column(Integer)
    scheduled_date: Mapped[str | None] = mapped_column(String(10))
    practice_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    snapshot: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    item_id: Mapped[str | None] = mapped_column(String(80))
    prior_exposure: Mapped[bool | None]
    assigned_at: Mapped[float | None] = mapped_column(Float)


class FoundryDelayedClaimCheck(Base):
    __tablename__ = "foundry_delayed_claim_checks"
    __table_args__ = (CheckConstraint("number > 0"),)
    practice_id: Mapped[str] = mapped_column(ForeignKey("foundry_delayed_claim_reviews.practice_id"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    answer: Mapped[bool]
    correct: Mapped[bool]
    outcome: Mapped[str] = mapped_column(String(24))
    explanation: Mapped[str] = mapped_column(Text)
    checked_at: Mapped[float] = mapped_column(Float)


class CriterionPractice(Base):
    """One remediation and optional review, anchored to one immutable submitted finding."""
    __tablename__ = "criterion_practices"
    __table_args__ = (UniqueConstraint("source_attempt_id", "question_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    source_attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id"))
    question_id: Mapped[str] = mapped_column(String(36))
    source_item_id: Mapped[str] = mapped_column(String(120))
    objective_id: Mapped[str] = mapped_column(String(120))
    fixture_revision: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    repaired_on: Mapped[str | None] = mapped_column(String(10))
    scheduled_date: Mapped[str | None] = mapped_column(String(10))


class CriterionAssignment(Base):
    """An explicit start records exposure even when the learner never checks an answer."""
    __tablename__ = "criterion_assignments"
    practice_id: Mapped[str] = mapped_column(ForeignKey("criterion_practices.id"), primary_key=True)
    phase: Mapped[str] = mapped_column(String(12), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(160), index=True)
    prior_exposure: Mapped[bool]
    hint_used: Mapped[bool]
    checks: Mapped[list] = mapped_column(JSON)


class PolicyPracticeLink(Base):
    """One explicit practice choice for one immutable timed worker-isolation miss."""
    __tablename__ = "policy_practice_links"
    source_event_id: Mapped[str] = mapped_column(ForeignKey("live_lab_events.id"), primary_key=True)
    accepted_at: Mapped[float] = mapped_column(Float)


class PolicyPracticeCheck(Base):
    """Only checks the learner explicitly attaches to this source are recorded."""
    __tablename__ = "policy_practice_checks"
    source_event_id: Mapped[str] = mapped_column(ForeignKey("policy_practice_links.source_event_id"), primary_key=True)
    result_id: Mapped[str] = mapped_column(ForeignKey("exercise_results.id"), primary_key=True)
    reused_result: Mapped[bool]
    linked_at: Mapped[float] = mapped_column(Float)


@event.listens_for(Attempt, "before_insert")
def _bind_quiz_release(_mapper, connection, row):
    from .enrollment_provenance import quiz_release
    binding = connection.execute(select(Enrollment.vendor_id, Enrollment.certification_id, Enrollment.exam_version,
                                        Enrollment.package_revision).where(Enrollment.id == row.enrollment_id)).one()
    if tuple(binding[:3]) == ("cncf", "cka", "v1.37"):
        row.package_revision = quiz_release(row.snapshot)
    else:
        pack_id = "/".join(binding[:3])
        if not row.snapshot or any(q.get("pack_id") != pack_id or q.get("pack_revision") != binding.package_revision
                                   for q in row.snapshot):
            raise ValueError("Frozen practice form conflicts with its enrollment release")
        row.package_revision = binding.package_revision


@event.listens_for(CourseFinal, "before_insert")
def _bind_final_release(_mapper, _connection, row):
    from .enrollment_provenance import final_release
    row.package_revision = final_release(row.snapshot)


class MockExam(Base):
    __tablename__ = "cka_mock_exams"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enrollment_id: Mapped[str] = mapped_column(ForeignKey("enrollments.id"), index=True)
    fixture_revision: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = mapped_column(Float)
    prepared_at: Mapped[float | None] = mapped_column(Float)
    deadline_at: Mapped[float | None] = mapped_column(Float)
    cleaned_at: Mapped[float | None] = mapped_column(Float)
    journal: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
