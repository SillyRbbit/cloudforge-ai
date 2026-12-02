"""Public v1 contracts. Private question keys have no active-attempt schema field."""

from datetime import date
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmptyInput(StrictInput):
    pass


class LoginInput(StrictInput):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def email_format(cls, value: str) -> str:
        value = value.strip().lower()
        if value.count("@") != 1 or any(c.isspace() for c in value):
            raise ValueError("Enter a valid email address")
        local, domain = value.split("@")
        if not local or not domain or "." not in domain:
            raise ValueError("Enter a valid email address")
        return value


class SetupInput(LoginInput):
    display_name: str = Field(min_length=1, max_length=80)

    @field_validator("display_name")
    @classmethod
    def nonempty_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Display name cannot be blank")
        return value


class RedeemBetaInvitation(SetupInput):
    code: str = Field(min_length=1, max_length=128)


class RedeemBetaRecovery(LoginInput):
    code: str = Field(min_length=1, max_length=128)


class UserView(BaseModel):
    id: str
    email: str
    display_name: str
    installation_owner: bool | None = Field(default=None, exclude_if=lambda value: value is None)
    beta_learner: bool | None = Field(default=None, exclude_if=lambda value: value is None)


class SessionResponse(BaseModel):
    user: UserView | None
    csrf_token: str
    setup_required: bool
    beta_invites_enabled: bool | None = Field(default=None, exclude_if=lambda value: value is None)


class CompletionInput(StrictInput):
    completed: bool


class CompletionResponse(BaseModel):
    completed: bool
    completed_at: str | None


class LessonSection(BaseModel):
    heading: str
    paragraphs: list[str]
    code: str | None = None


class Source(BaseModel):
    title: str
    url: str


class ExerciseLink(BaseModel):
    id: str
    title: str


class ExerciseRequirement(BaseModel):
    id: str
    label: str


class ExerciseDetail(ExerciseLink):
    input_notice: str | None = Field(default=None, min_length=1, exclude_if=lambda value: value is None)
    revision: int
    grader_revision: int
    lesson_id: str
    objective_id: str
    instructions: str
    requirements: list[ExerciseRequirement]
    source_url: str


CaseEvidenceId = Literal["service", "pods", "endpointslice"]
CaseDiagnosis = Literal["selector", "readiness", "port"]


class CaseEvidence(BaseModel):
    id: CaseEvidenceId
    title: str
    content: str


class CaseHint(BaseModel):
    result_id: str
    text: str


class DiagnosisChoice(BaseModel):
    id: CaseDiagnosis
    label: str


class ServiceCaseView(BaseModel):
    fixture_revision: int
    ticket: str
    starter_manifest: str
    evidence: list[CaseEvidence]
    inspected: list[CaseEvidenceId]
    hints: list[CaseHint]
    diagnoses: list[DiagnosisChoice]


class ServiceCaseResult(ServiceCaseView):
    diagnosis: CaseDiagnosis | None
    outcome: Literal["miss", "first_unassisted", "unassisted_repair", "hinted_repair", "practice_pass"]


class InspectCase(StrictInput):
    exercise_revision: int = Field(strict=True, ge=1)
    evidence_id: CaseEvidenceId


class RequestCaseHint(StrictInput):
    exercise_revision: int = Field(strict=True, ge=1)
    result_id: str = Field(min_length=1, max_length=36)


class ExerciseDraftView(BaseModel):
    diagnosis: CaseDiagnosis | None = Field(default=None, exclude_if=lambda value: value is None)
    manifest: str
    revision: int
    exercise_revision: int
    updated_at: str


class SaveExerciseDraft(StrictInput):
    diagnosis: CaseDiagnosis | None = None
    manifest: str = Field(max_length=16384)
    revision: int = Field(strict=True, ge=0)
    exercise_revision: int = Field(strict=True, ge=1)

    @field_validator("manifest")
    @classmethod
    def storable_text(cls, manifest):
        if "\x00" in manifest:
            raise ValueError("Use text without NUL characters")
        try:
            manifest.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("Use valid UTF-8 text") from exc
        return manifest


class PolicyPracticeSource(StrictInput):
    run_id: str = Field(min_length=1, max_length=36)
    event_id: str = Field(min_length=1, max_length=36)


class CheckExerciseDraft(StrictInput):
    policy_practice_source: PolicyPracticeSource | None = None
    draft_revision: int = Field(strict=True, ge=1)
    exercise_revision: int = Field(strict=True, ge=1)


class ExerciseSummary(BaseModel):
    id: str
    exercise_id: str
    title: str
    exercise_revision: int
    grader_revision: int
    checked_at: str
    score: int
    total: int
    label: Literal["manifest checked"]


class ExerciseFeedback(ExerciseRequirement):
    passed: bool
    message: str


class ExerciseResultView(ExerciseSummary):
    case: ServiceCaseResult | None = Field(default=None, exclude_if=lambda value: value is None)
    manifest: str
    instructions: str
    feedback: list[ExerciseFeedback]
    diagnostic: str | None


class SourcePassage(BaseModel):
    id: str = Field(min_length=1)
    revision: int = Field(strict=True, ge=1)
    title: str = Field(min_length=1)
    passage: str = Field(min_length=1)
    url: str


class ConnectionPod(BaseModel):
    name: str
    namespace: str
    labels: dict[str, str]
    namespace_labels: dict[str, str]


class PolicyConnection(BaseModel):
    source: ConnectionPod
    destination: ConnectionPod
    protocol: Literal["TCP", "UDP", "SCTP"]
    port: int
    expected: Literal["allow", "deny"]
    submitted: Literal["allow", "deny"]


class NetworkPolicyComparison(BaseModel):
    result_id: str
    exercise_id: str
    draft_revision: int
    status: Literal["demonstrated", "insufficient_evidence"]
    snapshot_id: str
    snapshot_revision: int
    explanation: str
    citation: SourcePassage | None
    connection: PolicyConnection | None


class NetworkPolicyDraftPreview(BaseModel):
    result_id: str
    snapshot_id: str
    snapshot_revision: int
    draft_revision: int
    connection: PolicyConnection
    status: Literal["evaluated", "invalid_manifest", "destination_not_selected", "ingress_not_selected"]
    draft_decision: Literal["allow", "deny"] | None
    explanation: str


SelectorQuestion = Literal["matched", "missed", "worker"]


class SelectorLabelComparison(BaseModel):
    key: str
    expected: str
    actual: str | None
    matches: bool


class SelectorPodComparison(BaseModel):
    name: str
    namespace: str
    role: Literal["intended", "worker"]
    namespace_matches: bool
    matched: bool
    labels: list[SelectorLabelComparison]


class SelectorAnswer(BaseModel):
    result_id: str
    question: SelectorQuestion
    status: Literal["explained", "insufficient_evidence"]
    explanation: str
    service_namespace: str | None
    pods: list[SelectorPodComparison]
    citation: SourcePassage | None
    suggested_takeaway: str | None


class SaveSelectorNote(StrictInput):
    text: str = Field(min_length=1, max_length=600)

    @field_validator("text")
    @classmethod
    def valid_text(cls, value):
        value = value.strip()
        if not value or "\x00" in value:
            raise ValueError("Enter a takeaway without NUL characters")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("Use valid UTF-8 text") from exc
        return value


class EditSelectorNote(SaveSelectorNote):
    revision: int = Field(strict=True, ge=1)


class SelectorNoteView(BaseModel):
    id: str
    text: str
    result_id: str
    exercise_id: str
    question: SelectorQuestion
    failure_type: Literal["none", "subset", "unintended"]
    citation: SourcePassage
    evidence: SelectorAnswer
    created_at: str
    updated_at: str
    revision: int


class SelectorNotesList(BaseModel):
    notes: list[SelectorNoteView]


class SelectorNoteSuggestion(BaseModel):
    note: SelectorNoteView
    reason: str


class NoteSuggestionResponse(BaseModel):
    suggestion: SelectorNoteSuggestion | None


class SavedResultExplanation(BaseModel):
    result_id: str
    exercise_id: str
    draft_revision: int
    requirement_id: str
    status: Literal["explained", "insufficient_evidence"]
    explanation: str
    citation: SourcePassage | None
    action: str


class ExerciseWorkspaceResponse(BaseModel):
    case: ServiceCaseView | None = Field(default=None, exclude_if=lambda value: value is None)
    exercise: ExerciseDetail
    draft: ExerciseDraftView | None
    results: list[ExerciseSummary]


class LessonResponse(BaseModel):
    exercises: list[ExerciseLink]
    id: str
    revision: int
    title: str
    subtitle: str
    minutes: int
    domain: str
    domain_id: str
    objective_ids: list[str]
    supporting_objective_ids: list[str] = []
    mapping_note: str = ""
    prerequisite_ids: list[str]
    sections: list[LessonSection]
    sources: list[Source]
    completed: bool
    completed_at: str | None


class OptionView(BaseModel):
    id: str
    text: str


class QuestionView(BaseModel):
    id: str
    item_id: str | None = None
    item_revision: int | None = None
    prompt: str
    options: list[OptionView]
    selected_option_id: str | None


class ReviewItem(BaseModel):
    item_id: str
    correct: bool
    correct_option_id: str
    explanation: str


class AttemptResponse(BaseModel):
    id: str
    pack_id: str | None = None
    pack_revision: int | None = None
    curriculum_revision: str | None = None
    lesson_id: str
    lesson_title: str
    lesson_revision: int
    status: Literal["in_progress", "submitted", "expired"]
    revision: int
    started_at: str
    deadline_at: str
    server_now: str
    submitted_at: str | None
    questions: list[QuestionView]
    score: int | None
    total: Literal[5]
    review: list[ReviewItem] | None


class ResponseInput(StrictInput):
    option_id: str | None
    revision: int = Field(ge=0)


class ProgressResponse(BaseModel):
    lesson_completed: bool
    completed_at: str | None
    attempt_count: int
    best_score: int | None
    total_questions: Literal[5]
    latest_attempt: AttemptResponse | None
    active_attempt_id: str | None
    practical_evidence: Literal["not_assessed"]
    completed_lessons: int
    total_lessons: int
    available_questions: int


class HealthResponse(BaseModel):
    status: Literal["ok"]


class CreateAttemptInput(StrictInput):
    lesson_id: str = "cka-service-selectors"


class LessonSummary(BaseModel):
    id: str
    revision: int
    title: str
    subtitle: str
    minutes: int
    domain: str
    domain_id: str
    objective_ids: list[str]
    supporting_objective_ids: list[str] = []
    mapping_note: str = ""
    prerequisite_ids: list[str]
    completed: bool
    completed_at: str | None
    question_count: Literal[5]
    best_score: int | None
    attempt_count: int
    active_attempt_id: str | None


class LessonCatalogResponse(BaseModel):
    lessons: list[LessonSummary]


class ObjectiveOutcome(BaseModel):
    exercises: list[ExerciseLink]
    exercise_count: int
    id: str
    lesson_count: int
    question_count: int
    supporting_lesson_ids: list[str]
    practice_lesson_ids: list[str]
    supporting_question_count: int
    coverage: Literal["lesson_and_practice", "lesson_only", "practice_only", "gap"]
    title: str
    lesson_ids: list[str]
    status: Literal["not_covered", "not_started", "in_progress", "studied"]
    completed_lessons: int
    total_lessons: int


class CertificationRelease(BaseModel):
    vendor_id: str
    certification_id: str
    exam_version: str
    package_revision: int
    title: str
    curriculum_revision: str
    digest: str


class ActiveCertificationRelease(CertificationRelease):
    generation: int | None


class CertificationReleaseCatalog(BaseModel):
    releases: list[CertificationRelease]
    active: list[ActiveCertificationRelease]


class ObjectiveEvidenceLink(BaseModel):
    label: str
    href: str


class ObjectiveEvidenceAction(ObjectiveEvidenceLink):
    reason: str


class ObjectiveEvidenceCoverage(BaseModel):
    lessons: list[ObjectiveEvidenceLink]
    lesson_ids: list[str]
    lesson_count: int
    question_count: int
    exercise_count: int
    completed_lessons: int


class ObjectiveEvidenceItem(BaseModel):
    id: str
    kind: Literal["study", "knowledge", "manifest", "snapshot", "render", "guided_live", "timed_live", "cleanup"]
    title: str
    outcome: str
    detail: str
    at: str | None
    href: str | None
    assistance: str | None
    exposure: str | None
    versions: list[str]
    related: list[ObjectiveEvidenceLink]
    finding: Literal["met", "miss", "ungraded"] | None
    resolved_by: ObjectiveEvidenceLink | None


class ObjectiveEvidenceView(BaseModel):
    objective_id: str
    title: str
    coverage: ObjectiveEvidenceCoverage
    items: list[ObjectiveEvidenceItem]
    remaining: list[str]
    next_action: ObjectiveEvidenceAction | None


class ObjectiveExportSelection(StrictInput):
    miss_id: str = Field(min_length=1, max_length=100)
    resolution_id: str = Field(min_length=1, max_length=100)


class ObjectiveExportDownload(ObjectiveExportSelection):
    preview_token: str = Field(min_length=1, max_length=128)


class ObjectiveExportPreview(BaseModel):
    preview_token: str
    json_text: str


class ExportCourse(StrictInput):
    vendor_id: Literal["cncf"]
    certification_id: Literal["cka"]
    exam_version: Literal["v1.37"]
    enrollment_package_revision: int


class ExportObjective(StrictInput):
    id: Literal["storage-03", "troubleshooting-05", "networking-02"]
    title: str


class ExportProvenance(StrictInput):
    event_id: str
    attempt_number: int | None
    variant: Literal["harbor", "orchard"] | None
    checked_at: str | None
    fixture_revision: int | None
    adapter_id: Literal["cka-kubernetes-practical"] | None
    adapter_revision: int | None
    package_revision: None
    assistance: Literal["hint_requested", "no_hint_requested"] | None
    prior_exposure: None
    attempt_outcome: Literal["miss", "first_unassisted", "assisted_pass", "retry_pass", "repeat_pass"] | None


class ExportVolumeObservation(StrictInput):
    marker_recovered: bool | None
    replacement_mount: Literal["emptyDir"] | None
    marker_present: bool | None


class ExportServiceObservation(StrictInput):
    ready_endpoints: int | None
    api_targets_only: bool | None
    client_access: bool | None


class ExportPolicyObservation(StrictInput):
    api_listeners_verified: int | None
    worker_denied_count: int | None
    worker_denied: bool | None


class ExportFinding(StrictInput):
    finding: Literal["miss", "met"]
    observation: ExportServiceObservation | ExportPolicyObservation | ExportVolumeObservation
    provenance: ExportProvenance


class ObjectiveExportDocument(StrictInput):
    schema_version: Literal[1]
    course: ExportCourse
    objective: ExportObjective
    evidence_type: Literal["timed_live"]
    requirement: Literal["service", "policy", "volume"]
    miss: ExportFinding
    resolution: ExportFinding


class ObjectiveDomain(BaseModel):
    id: str
    title: str
    weight_percent: int
    objectives: list[ObjectiveOutcome]


class ObjectiveMapResponse(BaseModel):
    title: str
    curriculum_revision: str
    pack_revision: int
    scope: str
    source_url: str
    verified_on: str
    domains: list[ObjectiveDomain]


def calendar_date(value: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Use a date in YYYY-MM-DD format")
    date.fromisoformat(value)
    return value


class PlanInput(StrictInput):
    weekly_minutes: int = Field(strict=True, ge=30, le=600)
    start_date: str
    revision: int | None = Field(strict=True, ge=1)

    _valid_date = field_validator("start_date")(calendar_date)


class PlanEntryInput(StrictInput):
    revision: int = Field(strict=True, ge=1)
    scheduled_date: str | None = None
    skipped: bool | None = Field(default=None, strict=True)
    completed: bool | None = Field(default=None, strict=True)

    @field_validator("scheduled_date")
    @classmethod
    def valid_date(cls, value):
        return calendar_date(value) if value is not None else value

    @model_validator(mode="after")
    def has_change(self):
        changes = self.model_fields_set - {"revision"}
        if not changes or any(getattr(self, field) is None for field in changes):
            raise ValueError("Provide a scheduled_date, skipped, or completed value")
        return self


class PlanEntry(BaseModel):
    id: str
    source_attempt_id: str | None = None
    lesson_id: str
    title: str
    estimated_minutes: int
    scheduled_date: str
    completed: bool
    skipped: bool


class StudyPlan(BaseModel):
    revision: int
    weekly_minutes: int
    start_date: str
    entries: list[PlanEntry]
    remaining_minutes: int
    warnings: list[str]


class StudyPlanResponse(BaseModel):
    plan: StudyPlan | None


class PracticeHistoryItem(BaseModel):
    id: str
    lesson_id: str
    lesson_title: str
    status: Literal["submitted", "expired"]
    submitted_at: str
    score: int
    total: Literal[5]


class PracticeHistoryResponse(BaseModel):
    attempts: list[PracticeHistoryItem]


class ScheduleReviewInput(StrictInput):
    attempt_id: str
    scheduled_date: str
    revision: int = Field(strict=True, ge=1)

    _valid_date = field_validator("scheduled_date")(calendar_date)


CoachAction = Literal["diagnostic", "lesson", "original", "repair", "transfer", "complete", "followup", "checkpoint"]
CoachRedirect = Literal["diagnostic", "lesson", "original"]


ReviewObjective = Literal["workloads-02", "networking-02", "troubleshooting-05"]
ReviewPass = Literal["first_unassisted", "after_repair", "practice_pass", "hinted_repair", "unassisted_repair"]
CoachObjective = Literal["workloads-02", "networking-02", "troubleshooting-05"]
CoachScope = Literal["dashboard", "workloads-02", "networking-02", "troubleshooting-05"]


class CoachStart(StrictInput):
    scope: CoachScope = "workloads-02"


class CoachCommand(StrictInput):
    session_id: str = Field(min_length=1, max_length=36)
    revision: int = Field(strict=True, ge=1)
    command: Literal["refresh", "hint", "redirect", "end", "switch_review", "defer_review", "switch_activity"]
    review_id: str | None = Field(default=None, min_length=1, max_length=36)
    target: CoachRedirect | None = None

    @model_validator(mode="after")
    def validate_target(self):
        if (self.command == "redirect") != (self.target is not None):
            raise ValueError("Supply a target only when redirecting the session")
        if (self.command in ("switch_review", "defer_review")) != (self.review_id is not None):
            raise ValueError("Supply the displayed review ID when switching or deferring a review")
        return self


class CoachEvidence(BaseModel):
    kind: Literal["delayed_review", "manifest", "quiz", "checkpoint"]
    run_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    finding: Literal["diagnosis", "evidence", "repair"] | None = Field(default=None, exclude_if=lambda value: value is None)
    snapshot_id: Literal["endpointslice", "policy"] | None = Field(default=None, exclude_if=lambda value: value is None)
    objective_id: CoachObjective
    result_id: str
    exercise_id: str | None
    review_id: str | None
    score: int
    total: int
    outcome: Literal["first_unassisted", "after_repair", "practice_pass", "hinted_repair", "unassisted_repair", "failed", "passed", "submitted", "expired"]


class ReviewLocation(BaseModel):
    kind: Literal["outage"] | None = Field(default=None, exclude_if=lambda value: value is None)
    run_id: str | None = Field(default=None, exclude_if=lambda value: value is None)


class CoachDueReview(ReviewLocation):
    evidence: list[CoachEvidence] = Field(default_factory=list)
    objective_id: ReviewObjective
    id: str
    revision: int
    status: Literal["scheduled", "needs_repair"]
    scheduled_date: str
    reason: str
    recommendation: str | None


class CoachReviewOutcome(ReviewLocation):
    objective_id: ReviewObjective
    id: str
    result_id: str
    outcome: ReviewPass


class CoachActivityCandidate(BaseModel):
    evidence: list[CoachEvidence] = Field(default_factory=list)
    objective_id: CoachObjective
    action: CoachAction
    target_id: str | None
    reason: str


class NetworkOutcome(BaseModel):
    result_id: str
    outcome: Literal["first_unassisted", "assisted_repair", "unassisted_repair", "practice_pass"]


class CoachSessionView(BaseModel):
    evidence: list[CoachEvidence] = Field(default_factory=list)
    scope: CoachScope
    objective_id: CoachObjective
    activity_candidate: CoachActivityCandidate | None = Field(default=None, exclude_if=lambda value: value is None)
    network_outcome: NetworkOutcome | None = Field(default=None, exclude_if=lambda value: value is None)
    id: str
    revision: int
    status: Literal["active", "ended"]
    action: CoachAction
    due_review: CoachDueReview | None = Field(default=None, exclude_if=lambda value: value is None)
    switch_candidate: CoachDueReview | None = Field(default=None, exclude_if=lambda value: value is None)
    last_review: CoachReviewOutcome | None = Field(default=None, exclude_if=lambda value: value is None)
    target_id: str | None
    reason: str
    hint: str | None
    hints_shown: int
    repair_outcome: Literal["assisted", "unassisted"] | None
    transfer_outcome: Literal["first_unassisted", "after_retry", "assisted"] | None


class CoachResponse(BaseModel):
    session: CoachSessionView | None


class FollowupView(ReviewLocation):
    source_run_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    source_miss_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    objective_id: ReviewObjective
    id: str
    revision: int
    status: Literal["offered", "skipped", "scheduled", "needs_repair", "completed"]
    reason: str
    suggested_date: str
    scheduled_date: str | None
    available: bool
    exercise_id: str | None
    first_result_id: str | None
    last_result_id: str | None
    outcome: ReviewPass | None
    recommendation: str | None


class FollowupList(BaseModel):
    reviews: list[FollowupView]


class FollowupCommand(StrictInput):
    command: Literal["accept", "reschedule", "skip"]
    revision: int = Field(strict=True, ge=1)
    scheduled_date: str | None = None

    @model_validator(mode="after")
    def validate_schedule(self):
        if self.scheduled_date is not None:
            calendar_date(self.scheduled_date)
        if self.command == "skip" and self.scheduled_date is not None:
            raise ValueError("A skipped review does not need a date")
        if self.command == "reschedule" and self.scheduled_date is None:
            raise ValueError("Choose a new date")
        return self


# Cross-objective checkpoint. Response types explicitly project learner-visible data.
OutageResource = Literal["service", "policy"]
OutageStatus = Literal["active", "completed"]
OutageOutcome = Literal["miss", "first_unassisted", "unassisted_repair", "hinted_repair", "practice_pass"]


class OutageStart(StrictInput):
    after_run_id: str | None = Field(default=None, max_length=36)


class OutageInspection(StrictInput):
    snapshot_id: str = Field(max_length=40)


class OutageHintRequest(StrictInput):
    result_id: str = Field(max_length=36)


class OutageDraft(StrictInput):
    revision: int = Field(strict=True, ge=0)
    diagnosis: str | None = Field(max_length=64)
    observation: str | None = Field(max_length=64)
    resource: OutageResource | None
    manifest: str = Field(max_length=16384)


class OutageCheck(StrictInput):
    draft_revision: int = Field(strict=True, ge=0)


class OutageOption(BaseModel):
    id: str
    label: str


class OutageSnapshot(OutageOption):
    content: str


class OutageHint(BaseModel):
    result_id: str
    text: str


class OutageSummary(BaseModel):
    id: str
    case_id: str
    case_revision: int
    status: OutageStatus
    latest_result_id: str | None


class OutageHistory(BaseModel):
    can_assign: bool
    runs: list[OutageSummary]


class OutageFinding(BaseModel):
    id: Literal["diagnosis", "evidence", "repair"]
    passed: bool
    message: str


class OutageScore(BaseModel):
    id: str
    score: int
    total: int
    outcome: OutageOutcome


class OutageRecord(BaseModel):
    review_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    case_id: str
    case_revision: int
    grader_revision: int
    title: str
    ticket: str
    snapshots: list[OutageSnapshot]
    diagnoses: list[OutageOption]
    observations: list[OutageOption]
    inspected: list[str]
    hints: list[OutageHint]
    draft: OutageDraft


class OutageWorkspace(OutageRecord):
    id: str
    status: OutageStatus
    instructions: str
    starters: dict[OutageResource, str]
    results: list[OutageScore]


class OutageResult(OutageRecord, OutageScore):
    run_id: str
    label: Literal["manifest checked"]
    feedback: list[OutageFinding]
    recommendation: str | None


class CoachBlockView(BaseModel):
    id: str
    session_id: str
    revision: int
    status: Literal["scheduled", "finished"]
    scheduled_date: str
    date_reason: str
    activity: CoachActivityCandidate
    attempt_id: str | None
    candidate: CoachActivityCandidate | None
    candidate_key: str | None


class CoachBlockList(BaseModel):
    blocks: list[CoachBlockView]


class CoachBlockProposal(BaseModel):
    plan_required: bool
    session_id: str
    session_revision: int
    decision_key: str
    activity: CoachActivityCandidate
    available_dates: list[str]
    suggested_date: str | None
    date_reason: str
    date_reasons: dict[str, str]
    block: CoachBlockView | None


class CoachBlockAccept(StrictInput):
    session_id: str = Field(max_length=36, min_length=1)
    decision_key: str = Field(pattern=r"^[a-f0-9]{64}$")
    scheduled_date: str

    _valid_date = field_validator("scheduled_date")(calendar_date)


class CoachBlockRevision(StrictInput):
    revision: int = Field(strict=True, ge=1)


class CoachBlockSwitch(CoachBlockRevision):
    decision_key: str = Field(pattern=r"^[a-f0-9]{64}$")


class CoachBlockAttempt(StrictInput):
    revision: int | None = Field(default=None, strict=True, ge=1)


class NotePracticePod(BaseModel):
    id: str
    name: str
    namespace: str
    labels: dict[str, str]


class NotePracticeFixture(BaseModel):
    id: str
    revision: int = Field(strict=True, ge=1)
    service_name: str
    namespace: str
    selector: dict[str, str]
    pods: list[NotePracticePod]


class NotePrediction(StrictInput):
    revision: int = Field(strict=True, ge=1)
    selected_pod_ids: list[str] = Field(max_length=64)
    no_pods_match: bool = Field(strict=True)

    @model_validator(mode="after")
    def consistent_choices(self):
        if len(set(self.selected_pod_ids)) != len(self.selected_pod_ids):
            raise ValueError("Select each Pod once.")
        if self.no_pods_match and self.selected_pod_ids:
            raise ValueError("Choose Pods or explicitly choose No Pods match.")
        return self


class NotePracticeFeedback(BaseModel):
    pod_id: str
    name: str
    namespace: str
    matched: bool
    selected: bool
    explanation: str


class NotePracticeResultView(BaseModel):
    id: str
    submitted_revision: int
    checked_at: str
    selected_pod_ids: list[str]
    no_pods_match: bool
    correct: bool
    outcome: Literal["incorrect", "fresh_first", "retry", "repeat"]
    feedback: list[NotePracticeFeedback]


class NotePracticeView(BaseModel):
    id: str
    note_id: str
    source_result_id: str
    fixture: NotePracticeFixture
    revision: int
    selected_pod_ids: list[str]
    no_pods_match: bool
    results: list[NotePracticeResultView]


class NoteRepairHandoff(BaseModel):
    practice_id: str
    prediction_id: str
    source_result_id: str
    exercise_id: str
    action: Literal["retry_prediction", "repair_selector", "view_resolution"]
    reason: str
    focus: NotePracticeFeedback | None
    draft_revision: int | None
    service_result_id: str | None


class CourseResumeInput(StrictInput):
    kind: Literal["lesson", "practice"]
    lesson_id: str


class CourseResume(BaseModel):
    kind: Literal["lesson", "practice", "final", "completion"]
    lesson_id: str | None
    attempt_id: str | None


class CourseLesson(BaseModel):
    id: str
    title: str
    domain_id: str
    objective_ids: list[str]
    completed: bool
    best_score: int | None
    active_attempt_id: str | None


class CourseDomain(BaseModel):
    id: str
    title: str
    weight_percent: int
    objective_ids: list[str]


class FinalSummary(BaseModel):
    id: str
    status: Literal["in_progress", "submitted"]
    form_id: str
    form_revision: int
    fresh: bool
    score: int | None
    total: int
    capstone_passed: bool | None
    passed: bool | None


class CourseView(BaseModel):
    started: bool
    title: str
    pack_revision: int
    curriculum_revision: str
    source_url: str
    lessons: list[CourseLesson]
    domains: list[CourseDomain]
    resume: CourseResume
    completed: bool
    lessons_read: int
    quizzes_passed: int
    assisted_repairs: int
    unassisted_practicals: int
    finals: list[FinalSummary]


class FinalStart(StrictInput):
    previous_attempt_id: str | None = None


class FinalSubmit(StrictInput):
    revision: int = Field(ge=0)


class FinalDraft(FinalSubmit):
    responses: dict[str, str | None] = Field(default_factory=dict, max_length=40)
    manifests: dict[str, str] = Field(default_factory=dict, max_length=3)

    @field_validator("manifests")
    @classmethod
    def bounded_manifests(cls, manifests):
        if any(len(manifest) > 16384 for manifest in manifests.values()):
            raise ValueError("Each manifest must fit within 16384 characters.")
        return manifests


class FinalQuestion(BaseModel):
    id: str
    objective_id: str
    prompt: str
    options: list[OptionView]
    selected_option_id: str | None


class FinalTask(BaseModel):
    id: str
    title: str
    instructions: str
    objective_id: str
    manifest: str


class FinalReviewItem(BaseModel):
    id: str
    objective_id: str
    correct: bool
    correct_option_id: str
    explanation: str
    source_url: str


class FinalFinding(BaseModel):
    task_id: str
    id: str
    label: str
    passed: bool
    message: str


class CourseFinalView(FinalSummary):
    course_pack_revision: int
    curriculum_revision: str
    revision: int
    questions: list[FinalQuestion]
    tasks: list[FinalTask]
    review: list[FinalReviewItem] | None
    findings: list[FinalFinding] | None
    revisit_objective_ids: list[str]
    pass_score: int


class OverlayStart(StrictInput):
    variant: Literal["summary", "detail"]


class OverlayPrediction(StrictInput):
    replicas: int | None = Field(default=None, ge=0, le=1000, strict=True)
    config_map: Literal["generated", "literal"] | None = None
    key: str | None = Field(default=None, max_length=253)
    name_changes: bool | None = Field(default=None, strict=True)
    reference_changes: bool | None = Field(default=None, strict=True)


class OverlayCheck(StrictInput):
    revision: int = Field(ge=0)


class OverlayDraft(OverlayCheck):
    prediction: OverlayPrediction


class OverlayHint(StrictInput):
    result_id: str = Field(min_length=1, max_length=36)


class OverlayFile(BaseModel):
    path: str
    content: str


class OverlayFields(BaseModel):
    namespace: str
    replicas: int
    config_map: str
    reference_name: str
    key: str
    value: str
    manifest_yaml: str


class OverlayEvidence(BaseModel):
    kubectl_version: str
    kustomize_version: str
    summary: OverlayFields
    detail: OverlayFields | None


class OverlayCheckedResult(BaseModel):
    id: str
    draft_revision: int
    fixture_revision: int
    prediction: OverlayPrediction
    passed: bool
    outcome: Literal["miss", "first_unassisted", "retry", "hinted_retry", "repeat"]
    observation: str
    hint: str | None
    evidence: OverlayEvidence
    label: Literal["local render verified"]


class OverlayView(BaseModel):
    id: str
    variant: Literal["summary", "detail"]
    revision: int
    fixture_revision: int
    inputs: list[OverlayFile]
    prediction: OverlayPrediction
    results: list[OverlayCheckedResult]
    detail_unlocked: bool


LiveLabType = Literal["service", "storage-03", "practical", "workloads-01", "workloads-04"]
RolloutEvidenceOrigin = Literal["live_cluster", "synthetic"]
LiveStage = Literal["setup", "submit", "hint", "write", "replace", "preflight", "deploy", "baseline", "fault", "diagnose",
                    "repair", "recovery", "cleanup", "expect_ready", "unready", "rejoin", "expect_live", "restart", "expect_pod"]
PodPrediction = Literal["endpoint_removed", "container_restarted", "pod_replaced"]
LiveDiagnosis = Literal["selector_mismatch", "port_mismatch", "policy_exclusion", "rollback_previous", "wait_longer", "restart_pods"]
LiveReason = Literal["storage_unavailable", "prerequisites", "identity", "unavailable", "observation", "ownership"]


class LiveLabStart(StrictInput):
    lab_type: LiveLabType = "service"
    previous_run_id: str | None = Field(default=None, max_length=36)


class LiveLabDiagnosis(StrictInput):
    revision: int = Field(ge=0)
    choice: LiveDiagnosis


class LiveLabPrediction(StrictInput):
    revision: int = Field(ge=0, le=2**31 - 1)
    choice: PodPrediction


class LiveLabFields(StrictInput):
    """Only these normalized fields can be stored or displayed. Each stage further restricts the subset."""
    model_config = ConfigDict(extra="forbid", strict=True)
    context: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:@-]+$")
    api_endpoint: str | None = Field(default=None, min_length=9, max_length=260)
    cluster_uid: str | None = Field(default=None, max_length=36)
    namespace_uid: str | None = Field(default=None, max_length=36)
    server_version: str | None = Field(default=None, max_length=80, pattern=r"^v?[0-9]+\.[0-9]+\.[0-9]+[A-Za-z0-9.+-]*$")
    nodes_ready: int | None = Field(default=None, ge=0, le=1000)
    image_preloaded: bool | None = None
    policy_enforcing: bool | None = None
    dns_ready: bool | None = None
    namespace_empty: bool | None = None
    resource_count: int | None = Field(default=None, ge=0, le=6)
    api_ready: int | None = Field(default=None, ge=0, le=100)
    client_ready: bool | None = None
    worker_ready: bool | None = None
    ready_endpoints: int | None = Field(default=None, ge=0, le=100)
    ready_targets: list[str] | None = Field(default=None, max_length=100)
    api_targets_only: bool | None = None
    endpoint_port: int | None = Field(default=None, ge=1, le=65535)
    client_response: Literal["summary", "unexpected", "unreachable"] | None = None
    worker_dns_ok: bool | None = None
    worker_transport_denied: bool | None = None
    selector: Literal["app=report-api", "app=report-old", "unexpected"] | None = None
    client_blocked: bool | None = None
    owned_objects_remaining: int | None = Field(default=None, ge=0, le=6)
    namespace_retained: bool | None = None
    choice: LiveDiagnosis | None = None
    correct: bool | None = None
    evidence_origin: RolloutEvidenceOrigin | None = None
    deployment_uid: str | None = Field(default=None, max_length=36)
    replicaset_uid: str | None = Field(default=None, max_length=36)
    pod_name: str | None = Field(default=None, min_length=1, max_length=63)
    pod_uid: str | None = Field(default=None, max_length=36)
    pod_ready: bool | None = None
    restart_count: int | None = Field(default=None, ge=0, le=2**31 - 1)
    peer_name: str | None = Field(default=None, min_length=1, max_length=63)
    peer_uid: str | None = Field(default=None, max_length=36)
    peer_ready: bool | None = None
    peer_restart_count: int | None = Field(default=None, ge=0, le=2**31 - 1)
    prediction: PodPrediction | None = None
    hint_for: Literal["expect_ready", "expect_live", "expect_pod"] | None = None
    original_replicaset_uid: str | None = Field(default=None, max_length=36)
    revision: int | None = Field(default=None, gt=0)
    original_revision: int | None = Field(default=None, gt=0)
    restored_from_revision: int | None = Field(default=None, gt=0)
    template_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    ready_replicas: int | None = Field(default=None, ge=0, le=100)
    available_old_replicas: int | None = Field(default=None, ge=0, le=100)
    new_ready_replicas: int | None = Field(default=None, ge=0, le=100)
    unready_new_pods: int | None = Field(default=None, ge=0, le=100)
    available_condition: Literal["True", "False", "Unknown"] | None = None
    progressing_condition: Literal["True", "False", "Unknown"] | None = None
    progressing_reason: Literal["ProgressDeadlineExceeded", "ReplicaSetUpdated", "NewReplicaSetAvailable", "other"] | None = None
    old_ready_pods: list[str] | None = Field(default=None, max_length=100)
    new_unready_pods: list[str] | None = Field(default=None, max_length=100)
    storage_class_count: int | None = Field(default=None, ge=0, le=10000)
    storage_issue: Literal["no_classes", "class_missing", "class_changed", "unsupported_provisioner",
                           "provisioner_unready", "no_usable_class", "disposition_pending"] | None = None
    storage_class: str | None = Field(default=None, min_length=1, max_length=253)
    storage_class_uid: str | None = Field(default=None, max_length=36)
    provisioner: str | None = Field(default=None, min_length=1, max_length=253)
    volume_binding_mode: Literal["Immediate", "WaitForFirstConsumer"] | None = None
    reclaim_policy: Literal["Delete", "Retain"] | None = None
    claim_name: Literal["marker-claim"] | None = None
    claim_uid: str | None = Field(default=None, max_length=36)
    pv_uid: str | None = Field(default=None, max_length=36)
    pv_name: str | None = Field(default=None, min_length=1, max_length=253)
    backing_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    backing_present: bool | None = None
    claim_phase: Literal["Pending", "Bound", "Lost"] | None = None
    writer_uid: str | None = Field(default=None, max_length=36)
    reader_uid: str | None = Field(default=None, max_length=36)
    writer_removed: bool | None = None
    marker: str | None = Field(default=None, pattern=r"^cloudforge-[a-f0-9-]{36}$")
    client_access: bool | None = None
    worker_denied: bool | None = None
    marker_recovered: bool | None = None
    replacement_uid: str | None = Field(default=None, max_length=36)
    replacement_mount: Literal["emptyDir"] | None = None
    marker_present: bool | None = None
    api_listeners_verified: int | None = Field(default=None, ge=0, le=2)
    worker_denied_count: int | None = Field(default=None, ge=0, le=2)
    claim_removed: bool | None = None
    pv_disposition: Literal["deleted", "released", "never_bound"] | None = None
    backing_disposition: Literal["removed", "retained", "never_bound"] | None = None


class LiveLabEventView(BaseModel):
    id: str
    stage: LiveStage
    status: Literal["verified", "blocked", "answered", "checked", "assisted", "expired"]
    fields: LiveLabFields
    reason: LiveReason | None
    at: str


PracticalRequirement = Literal["service", "policy", "volume"]
PracticalOutcome = Literal["first_unassisted", "assisted_pass", "retry_pass", "repeat_pass", "miss"]


class PracticalCriterion(BaseModel):
    id: PracticalRequirement
    passed: bool
    feedback: str
    review_lesson_id: str


class PracticalResult(BaseModel):
    """Public readback preserves unknown historical summary fields."""
    event_id: str
    checked_at: str | None
    score: int | None
    total: Literal[3] | None
    outcome: PracticalOutcome | None
    requirements: list[PracticalCriterion]


class GradedPracticalResult(PracticalResult):
    """A newly graded submission always has a complete summary."""
    checked_at: str
    score: int
    total: Literal[3]
    outcome: PracticalOutcome


class PracticalEvidenceRef(BaseModel):
    run_id: str
    event_id: str
    variant: Literal["harbor", "orchard"]
    attempt_number: int
    assisted: bool
    outcome: PracticalOutcome
    score: int
    total: Literal[3]


class PracticalResolution(BaseModel):
    requirement: PracticalRequirement
    evidence: PracticalEvidenceRef


class PracticalUnfinished(BaseModel):
    kind: Literal["coach", "service-lab", "storage-lab", "practical", "rollout-lab", "pod-lab"]
    id: str
    scope: CoachScope | None


class PracticalCoachView(BaseModel):
    state: Literal["recommended", "resolved", "passed", "ungraded"]
    reason: str
    source: PracticalEvidenceRef | None
    evidence: PracticalEvidenceRef | None
    requirement: PracticalRequirement | None
    activity: Literal["service-lab", "network-policy", "storage-lab"] | None
    resolutions: list[PracticalResolution]
    unfinished: list[PracticalUnfinished]


class PolicyPracticeEvidenceRef(BaseModel):
    run_id: str
    event_id: str
    variant: Literal["harbor", "orchard"] | None
    attempt_number: int | None
    assisted: bool | None
    outcome: PracticalOutcome | None
    score: int | None
    total: Literal[3] | None
    prior_exposure: None


class PolicyPracticeResult(ExerciseSummary):
    reused_result: bool


class PolicyPracticeView(BaseModel):
    source: PolicyPracticeEvidenceRef
    observation: str
    accepted: bool
    exercise_id: str
    results: list[PolicyPracticeResult]
    resolving_result: PolicyPracticeEvidenceRef | None
    unfinished: list[PracticalUnfinished]


class ServicePracticeAccept(StrictInput):
    expected_service_run_id: str | None = Field(max_length=36)
    confirmed_switch_ids: list[str] = Field(default_factory=list, max_length=32)


class ServicePracticeObservation(BaseModel):
    event_id: str
    stage: LiveStage
    status: Literal["verified", "blocked", "answered"]


class ServicePracticeView(BaseModel):
    source: PolicyPracticeEvidenceRef
    observation: str
    state: Literal["available", "resume", "cleanup", "complete", "abandoned"]
    service_run_id: str | None
    observations: list[ServicePracticeObservation]
    resolving_result: PolicyPracticeEvidenceRef | None
    unfinished: list[PracticalUnfinished]


class StoragePracticeAccept(StrictInput):
    expected_storage_run_id: str | None = Field(max_length=36)


class StoragePracticeView(BaseModel):
    source: PracticalEvidenceRef
    state: Literal["available", "resume", "cleanup", "complete", "abandoned", "resolved", "superseded"]
    storage_run_id: str | None
    replacement_event_id: str | None
    cleanup_event_id: str | None
    resolving_result: PracticalEvidenceRef | None
    latest_result: PracticalEvidenceRef
    unfinished: list[PracticalUnfinished]


class PracticalView(BaseModel):
    adapter_id: str
    adapter_revision: int
    adapter_available: bool
    variant: Literal["harbor", "orchard"]
    attempt_number: int
    ticket: str
    success_criteria: list[str]
    duration_seconds: Literal[1200]
    started_at: str | None
    deadline_at: str | None
    server_now: str | None
    state: Literal["preparing", "running", "submitted", "expired", "abandoned"]
    hint: str | None
    assisted: bool
    result: PracticalResult | None


class LiveLabView(BaseModel):
    lab_type: Literal["storage-03", "practical", "workloads-01", "workloads-04"] | None = None
    evidence_origin: RolloutEvidenceOrigin | None = None
    practical: PracticalView | None = None
    service_practice_sources: list[PolicyPracticeEvidenceRef] = Field(default_factory=list)
    storage_practice_sources: list[PracticalEvidenceRef] = Field(default_factory=list)
    id: str
    revision: int
    fixture_revision: int
    namespace: str
    preparation_status: Literal["needed", "prepared"] | None = None
    status: Literal["active", "passed", "abandoned", "failed", "expired", "rehearsed"]
    next_stage: LiveStage | None
    events: list[LiveLabEventView]
    created_at: str


class LiveLabList(BaseModel):
    runs: list[LiveLabView]


class EnrollmentInput(StrictInput):
    vendor_id: str = Field(min_length=1, max_length=80)
    certification_id: str = Field(min_length=1, max_length=80)
    exam_version: str = Field(min_length=1, max_length=80)
    package_revision: int = Field(gt=0, strict=True)
    generation: int | None = Field(ge=0, strict=True)


class EnrollmentUpgrade(StrictInput):
    package_revision: int = Field(gt=0, strict=True)
    generation: int = Field(ge=1, strict=True)


class EnrollmentCreated(BaseModel):
    enrollment_id: str


class CertificationCard(BaseModel):
    vendor_id: str
    certification_id: str
    exam_version: str
    title: str
    package_revision: int
    generation: int | None
    enrollment_id: str | None
    enrolled_revision: int | None
    is_cka: bool
    lesson_count: int
    question_count: int
    covered_objective_count: int
    objective_count: int
    unavailable_reason: str | None


class CertificationCatalog(BaseModel):
    courses: list[CertificationCard]


class LessonReference(BaseModel):
    id: str
    title: str


class EnrolledLessonSummary(BaseModel):
    domains: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    id: str
    title: str
    completed: bool
    question_count: int
    practice_only: bool


class LessonSource(BaseModel):
    id: str
    url: str
    revision: str


class EnrolledLessonView(EnrolledLessonSummary):
    sources: list[LessonSource] = Field(default_factory=list, exclude_if=lambda value: not value)
    prerequisites: list[LessonReference] = Field(default_factory=list, exclude_if=lambda value: not value)
    body: str
    worked_example: str
    learning_outcome: str


class EnrollmentResume(BaseModel):
    kind: Literal["lesson", "practice", "final", "completion", "course"]
    target_id: str | None
    lesson_id: str | None


class EnrollmentAttemptSummary(BaseModel):
    id: str
    lesson_id: str
    status: Literal["in_progress", "submitted", "expired"]
    score: int | None
    total: int
    deadline_at: str


class EnrollmentProgress(BaseModel):
    study_path: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    course: CertificationCard
    lessons: list[EnrolledLessonSummary]
    lessons_completed: int
    attempts: list[EnrollmentAttemptSummary]
    resume: EnrollmentResume


class DashboardTopic(BaseModel):
    objectives: list[str]
    attempt_id: str
    lesson_id: str
    title: str
    review_lessons: list[LessonReference]


class DashboardFinal(FinalSummary):
    number: int


class DashboardCourse(EnrollmentProgress):
    server_now: str
    latest_final: DashboardFinal | None
    position_saved: bool
    review_topics: list[DashboardTopic]


class EnrollmentLessonInput(StrictInput):
    lesson_id: str = Field(min_length=1, max_length=80)


class MultiSelectQuestion(QuestionView):
    strategy_id: Literal["multi-select-v1"]
    source_passage: str | None = Field(default=None, exclude_if=lambda value: value is None)
    ai_reply: str | None = Field(default=None, exclude_if=lambda value: value is None)
    selected_option_id: None
    selected_option_ids: list[str]


class MultiSelectAnswer(StrictInput):
    option_ids: list[str] = Field(max_length=12)
    revision: int = Field(ge=0, strict=True)


class OptionFeedback(BaseModel):
    option_id: str
    selected: bool
    supported: bool
    explanation: str


class PortableReviewLinks(BaseModel):
    review_lessons: list[LessonReference] = Field(default_factory=list, exclude_if=lambda value: not value)


class PortableSingleSelectReview(ReviewItem, PortableReviewLinks):
    pass


class MultiSelectReview(PortableReviewLinks):
    item_id: str
    correct: bool
    correct_option_ids: list[str]
    option_feedback: list[OptionFeedback]


class FoundryClaimSource(BaseModel):
    foundry_attempt_id: str
    question_id: Literal["count", "restock"]
    response_id: str
    question: str
    answer: str
    document: str
    decision: Literal["unsupported"]
    reviewed_at: str
    mode: Literal["live", "rehearsal"]
    evidence_label: str
    fixture_revision: int
    package_revision: int
    package_digest: str
    resource_group: str
    cleanup_state: Literal["pending", "verified"]


class EnrollmentAttemptResponse(AttemptResponse):
    claim_retry_of: str | None = None
    foundry_claim_sources: list[FoundryClaimSource] = Field(default_factory=list)
    questions: list[MultiSelectQuestion | QuestionView]
    review: list[MultiSelectReview | PortableSingleSelectReview] | None
    total: int


class EnrollmentSubmit(StrictInput):
    revision: int = Field(ge=0, strict=True)


class CompetencyEvidence(BaseModel):
    result_id: str
    run_id: str
    href: str
    title: str
    checked_at: str | None
    case_id: str
    case_revision: int
    grader_revision: int
    observation_passed: bool
    assistance: str
    score: int
    total: int
    outcome: OutageOutcome


class CompetencyPractice(BaseModel):
    lesson_id: str
    title: str
    href: str


class CompetencyConnection(BaseModel):
    id: str
    revision: int
    relationship: Literal["supporting-overlap"]
    rationale: str
    source_course_title: str
    source_objective_id: str
    source_curriculum_revision: str
    destination_objective_id: str
    destination_curriculum_revision: str
    destination_package_revision: int
    evidence: CompetencyEvidence
    practice: CompetencyPractice


class CompetencyConnections(BaseModel):
    connections: list[CompetencyConnection]
