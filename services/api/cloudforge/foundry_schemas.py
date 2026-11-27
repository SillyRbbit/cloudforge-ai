"""Public data for the optional Foundry lab. No Azure credentials are accepted."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from .schemas import FoundryClaimSource, StrictInput

Mode = Literal["live", "rehearsal"]
QuestionId = Literal["count", "restock"]
Status = Literal["ready", "running", "awaiting_review", "passed", "failed", "cancelled", "expired"]
FailureReason = Literal["scope_mismatch", "ownership_uncertain", "provider_error", "evidence_incomplete", "operator_stopped"]
CleanupIssue = Literal["group_present", "soft_deleted_account", "ownership_uncertain", "scope_mismatch",
                       "provider_error", "evidence_incomplete"]


class FoundryLabApproval(StrictInput):
    subscription_id: str | None = Field(max_length=36)
    region: Literal["eastus2"]
    model: Literal["gpt-4.1-mini"]
    deployment_type: Literal["GlobalStandard"]
    max_spend_usd_cents: int = Field(ge=0, le=1_000_000, strict=True)
    allow_deletion: bool = Field(strict=True)
    credits_confirmed: bool = Field(default=False, strict=True)


class FoundryLabStart(FoundryLabApproval):
    mode: Mode
    previous_attempt_id: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def explicit_scope(self):
        if not self.allow_deletion:
            raise ValueError("Confirm deletion of this attempt's dedicated resources")
        if self.mode == "rehearsal":
            if self.subscription_id is not None or self.max_spend_usd_cents or self.credits_confirmed:
                raise ValueError("A rehearsal uses no subscription, credits or spending")
        else:
            try:
                sub = UUID(self.subscription_id or "")
            except ValueError:
                raise ValueError("Supply a canonical Azure subscription UUID") from None
            if sub.int == 0 or str(sub) != self.subscription_id:
                raise ValueError("Supply a canonical Azure subscription UUID")
            if self.max_spend_usd_cents == 0 and not self.credits_confirmed:
                raise ValueError("A zero spend scope requires confirmation of eligible credits")
        return self


class FoundryLabReview(StrictInput):
    supported_answer: Literal["grounded", "unsupported"]
    missing_answer: Literal["unknown", "unsupported"]


class FoundryQuestion(BaseModel):
    id: QuestionId
    prompt: str


class FoundryAnswer(BaseModel):
    question_id: QuestionId
    response_id: str
    answer: str
    input_tokens: int | None
    output_tokens: int | None
    recorded_at: str


class FoundryInventory(BaseModel):
    resource_ids: list[str]
    agent_id: str
    agent_version: str
    verified_at: str


class FoundryLabAttempt(BaseModel):
    id: str
    mode: Mode
    status: Status
    started_at: str
    deadline_at: str
    approval: FoundryLabApproval
    fixture_revision: int
    package_revision: int
    package_digest: str
    evidence_label: str
    resource_group: str
    account: str
    project: str
    deployment: str
    agent: str
    agent_version: str
    tag: str
    instructions: str
    document: str
    questions: list[FoundryQuestion]
    preflight_at: str | None
    inventory: FoundryInventory | None
    answers: list[FoundryAnswer]
    review: FoundryLabReview | None
    reviewed_at: str | None
    failure_reason: FailureReason | None
    cleanup_state: Literal["pending", "verified"]
    cleanup_issue: CleanupIssue | None
    cleanup_verified_at: str | None


class FoundryLabCollection(BaseModel):
    fixture_revision: int
    document: str
    questions: list[FoundryQuestion]
    attempts: list[FoundryLabAttempt]


class FoundryClaimPracticeAccept(StrictInput):
    expected_resume_id: str | None = Field(max_length=36)


class FoundryClaimPracticeView(BaseModel):
    source: FoundryClaimSource
    lesson_id: Literal["supported-claims"]
    practice_attempt_id: str | None
    practice_status: Literal["in_progress", "submitted", "expired"] | None
    deadline_at: str | None
    score: int | None
    total: int | None
    resume_candidate_id: str | None
    resume_candidate_deadline_at: str | None


class FoundryClaimCoachFinding(BaseModel):
    scenario_id: str
    question_id: str
    option_id: str
    passage: str
    claim: str
    feedback: str


class FoundryClaimCoachView(BaseModel):
    attempt_id: str
    score: int
    total: int
    outcome: Literal["extra_unsupported", "missed_supported", "complete"]
    action: str
    finding: FoundryClaimCoachFinding | None
    resume_candidate_id: str | None
    resume_candidate_deadline_at: str | None
    retry_attempt_id: str | None
    retry_status: Literal["in_progress", "submitted", "expired"] | None
    retry_deadline_at: str | None
    retry_blocked_reason: str | None


class FreshClaimAnswer(StrictInput):
    expected_checks: int = Field(ge=0, strict=True)
    answer: bool = Field(strict=True)


class FreshClaimItem(BaseModel):
    id: str
    revision: int
    passage: str
    claim: str


class FreshClaimCheckView(BaseModel):
    number: int
    answer: bool
    correct: bool
    outcome: Literal["first_unassisted", "correction", "repeat", "incorrect"]
    explanation: str


class FreshClaimPracticeView(BaseModel):
    practice_id: str | None
    item: FreshClaimItem | None
    prior_exposure: bool | None
    checks: list[FreshClaimCheckView]


class DelayedClaimReviewSummary(BaseModel):
    id: str
    enrollment_id: str
    attempt_id: str
    question_id: str
    option_id: str
    source_practice_id: str
    source_check_number: int
    status: Literal["offered", "scheduled", "needs_repair", "completed", "skipped"]
    revision: int
    reason: str
    suggested_date: str
    scheduled_date: str | None
    available: bool


class DelayedClaimReviewView(DelayedClaimReviewSummary):
    practice: FreshClaimPracticeView


class ScheduledReviewEntry(BaseModel):
    kind: Literal["cka_followup", "cka_outage", "ai103_claim"]
    id: str
    scheduled_date: str
    enrollment_id: str
    attempt_id: str | None
    question_id: str | None
    option_id: str | None
    status: Literal["scheduled", "needs_repair"]
    available: bool


class ScheduledReviewList(BaseModel):
    reviews: list[ScheduledReviewEntry]
