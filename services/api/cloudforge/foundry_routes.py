"""The learner may authorize, review or end a lab. Only the terminal records observations."""
from fastapi import Request
from fastapi.responses import JSONResponse

from . import fresh_claim, foundry_claim_coach, foundry_claim_practice, foundry_lab as lab
from .enrollment_routes import scoped_session
from .foundry_schemas import FreshClaimAnswer, FreshClaimPracticeView, FoundryClaimCoachView, FoundryClaimPracticeAccept, FoundryClaimPracticeView, FoundryLabAttempt, FoundryLabCollection, FoundryLabReview, FoundryLabStart
from .schemas import EmptyInput


def attach_foundry_routes(api):
    base = "/v1/enrollments/{enrollment_id}/foundry-lab/attempts"

    @api.exception_handler(lab.FoundryError)
    async def error(_request, exc):
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status)

    @api.get(base, response_model=FoundryLabCollection)
    def list_foundry_attempts(enrollment_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            return lab.collection(db, enrollment)

    @api.post(base, response_model=FoundryLabAttempt)
    def start_foundry_attempt(enrollment_id: str, payload: FoundryLabStart, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            return lab.start(db, enrollment, payload)

    @api.get(base + "/{attempt_id}", response_model=FoundryLabAttempt)
    def read_foundry_attempt(enrollment_id: str, attempt_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            return lab.view(lab.owned(db, enrollment, attempt_id))

    @api.post(base + "/{attempt_id}/review", response_model=FoundryLabAttempt)
    def review_foundry_attempt(enrollment_id: str, attempt_id: str, payload: FoundryLabReview, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            return lab.review(lab.owned(db, enrollment, attempt_id, lock=True), payload)

    @api.post(base + "/{attempt_id}/cancel", response_model=FoundryLabAttempt)
    def cancel_foundry_attempt(enrollment_id: str, attempt_id: str, _payload: EmptyInput, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            return lab.cancel(lab.owned(db, enrollment, attempt_id, lock=True))


    practice = base + "/{attempt_id}/answers/{question_id}/practice"

    @api.get(practice, response_model=FoundryClaimPracticeView)
    def read_foundry_claim_practice(enrollment_id: str, attempt_id: str, question_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            return foundry_claim_practice.practice(db, enrollment, attempt_id, question_id)

    @api.post(practice, response_model=FoundryClaimPracticeView)
    def accept_foundry_claim_practice(enrollment_id: str, attempt_id: str, question_id: str,
                                      payload: FoundryClaimPracticeAccept, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            return foundry_claim_practice.practice(db, enrollment, attempt_id, question_id, accept=payload)


    coach = "/v1/enrollments/{enrollment_id}/attempts/{attempt_id}/claim-practice-coach"

    @api.get(coach, response_model=FoundryClaimCoachView)
    def read_foundry_claim_coach(enrollment_id: str, attempt_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            return foundry_claim_coach.project(db, enrollment, attempt_id)

    @api.post(coach + "/retry", response_model=FoundryClaimCoachView)
    def accept_foundry_claim_retry(enrollment_id: str, attempt_id: str, payload: FoundryClaimPracticeAccept, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            return foundry_claim_coach.project(db, enrollment, attempt_id, accept=payload)


    fresh = coach + "/claims/{question_id}/{option_id}/fresh-practice"

    @api.get(fresh, response_model=FreshClaimPracticeView)
    def read_fresh_claim(enrollment_id: str, attempt_id: str, question_id: str, option_id: str, request: Request):
        with scoped_session(request, enrollment_id) as (db, enrollment):
            return fresh_claim.practice(db, enrollment, attempt_id, question_id, option_id)

    @api.post(fresh, response_model=FreshClaimPracticeView)
    def start_fresh_claim(enrollment_id: str, attempt_id: str, question_id: str, option_id: str,
                          payload: EmptyInput, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            return fresh_claim.practice(db, enrollment, attempt_id, question_id, option_id, start=True)

    @api.post(fresh + "/checks", response_model=FreshClaimPracticeView)
    def check_fresh_claim(enrollment_id: str, attempt_id: str, question_id: str, option_id: str,
                          payload: FreshClaimAnswer, request: Request):
        with scoped_session(request, enrollment_id, mutate=True) as (db, enrollment):
            return fresh_claim.practice(db, enrollment, attempt_id, question_id, option_id, answer=payload)
