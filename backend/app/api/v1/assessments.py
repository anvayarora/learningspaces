"""Assessment routes: generation, approval, distribution and attempts."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from agents.base import LLMProvider
from app.api.deps import CurrentUser, SessionDep, get_llm_provider, require_staff
from app.core.errors import NotFound, PermissionDenied
from app.models.assessment import Answer, Assessment, AssessmentAttempt
from app.models.enums import AssessmentStatus, UserRole
from app.models.user import User
from app.schemas.assessment import (
    AnswerCorrection,
    AnswerRead,
    AssessmentGenerate,
    AssessmentRead,
    AssessmentUpdate,
    AttemptRead,
    AttemptResult,
    AttemptSubmit,
)
from app.services.access import require_classroom_manager, resolve_classroom_access
from app.services.assessments import AssessmentService
from app.services.knowledge import KnowledgeService

router = APIRouter(tags=["assessments"])
service = AssessmentService()
knowledge = KnowledgeService()

VISIBLE_TO_STUDENTS = (AssessmentStatus.DISTRIBUTED, AssessmentStatus.CLOSED)


async def _load_for(session, user: User, assessment_id: uuid.UUID) -> Assessment:
    assessment = await service.load(
        session, assessment_id=assessment_id, organisation_id=user.organisation_id
    )
    await resolve_classroom_access(session, user=user, classroom_id=assessment.classroom_id)
    if user.role == UserRole.STUDENT and assessment.status not in VISIBLE_TO_STUDENTS:
        raise NotFound("Assessment was not found.")
    return assessment


@router.post(
    "/assessments/generate",
    response_model=AssessmentRead,
    status_code=status.HTTP_201_CREATED,
)
async def generate_assessment(
    payload: AssessmentGenerate,
    session: SessionDep,
    actor: User = Depends(require_staff),
    provider: LLMProvider = Depends(get_llm_provider),
) -> AssessmentRead:
    access = await require_classroom_manager(session, user=actor, classroom_id=payload.classroom_id)
    excerpts = await knowledge.authorised_excerpts(
        session, user=actor, document_ids=payload.source_document_ids
    )
    assessment = await service.generate(
        session,
        provider=provider,
        actor=actor,
        access=access,
        topic=payload.topic,
        question_count=payload.question_count,
        excerpts=excerpts,
        class_session_id=payload.class_session_id,
    )
    return AssessmentRead.model_validate(assessment)


@router.get("/classrooms/{classroom_id}/assessments", response_model=list[AssessmentRead])
async def list_assessments(
    classroom_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> list[AssessmentRead]:
    await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
    query = (
        select(Assessment)
        .options(selectinload(Assessment.questions))
        .where(Assessment.classroom_id == classroom_id)
        .order_by(Assessment.created_at.desc())
    )
    if user.role == UserRole.STUDENT:
        query = query.where(Assessment.status.in_(VISIBLE_TO_STUDENTS))
    assessments = (await session.execute(query)).scalars().all()
    return [AssessmentRead.model_validate(item) for item in assessments]


@router.get("/assessments/{assessment_id}", response_model=AssessmentRead)
async def get_assessment(
    assessment_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> AssessmentRead:
    assessment = await _load_for(session, user, assessment_id)
    return AssessmentRead.model_validate(assessment)


@router.patch("/assessments/{assessment_id}", response_model=AssessmentRead)
async def update_assessment(
    assessment_id: uuid.UUID,
    payload: AssessmentUpdate,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> AssessmentRead:
    assessment = await _load_for(session, actor, assessment_id)
    await require_classroom_manager(session, user=actor, classroom_id=assessment.classroom_id)
    assessment = await service.update(session, assessment=assessment, payload=payload)
    return AssessmentRead.model_validate(assessment)


@router.post("/assessments/{assessment_id}/approve", response_model=AssessmentRead)
async def approve_assessment(
    assessment_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
    note: str | None = Query(default=None, max_length=2000),
) -> AssessmentRead:
    assessment = await _load_for(session, actor, assessment_id)
    await require_classroom_manager(session, user=actor, classroom_id=assessment.classroom_id)
    assessment = await service.approve(session, assessment=assessment, teacher=actor, note=note)
    return AssessmentRead.model_validate(assessment)


@router.post("/assessments/{assessment_id}/distribute", response_model=AssessmentRead)
async def distribute_assessment(
    assessment_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> AssessmentRead:
    assessment = await _load_for(session, actor, assessment_id)
    await require_classroom_manager(session, user=actor, classroom_id=assessment.classroom_id)
    assessment = await service.distribute(session, assessment=assessment, teacher=actor)
    return AssessmentRead.model_validate(assessment)


@router.post(
    "/assessments/{assessment_id}/attempts",
    response_model=AttemptRead,
    status_code=status.HTTP_201_CREATED,
)
async def start_attempt(
    assessment_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> AttemptRead:
    assessment = await _load_for(session, user, assessment_id)
    if user.role != UserRole.STUDENT:
        raise PermissionDenied("Only students can start an attempt.")
    attempt = await service.start_attempt(session, assessment=assessment, student=user)
    return AttemptRead.model_validate(attempt)


async def _attempt_for(session, user: User, attempt_id: uuid.UUID) -> AssessmentAttempt:
    attempt = await session.get(AssessmentAttempt, attempt_id)
    if attempt is None:
        raise NotFound("Attempt was not found.")
    assessment = await _load_for(session, user, attempt.assessment_id)
    if user.role == UserRole.STUDENT and attempt.student_id != user.id:
        raise PermissionDenied("This attempt belongs to another student.")
    if user.role != UserRole.STUDENT:
        await require_classroom_manager(session, user=user, classroom_id=assessment.classroom_id)
    return attempt


@router.get("/attempts/{attempt_id}", response_model=AttemptResult)
async def get_attempt(
    attempt_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> AttemptResult:
    attempt = await _attempt_for(session, user, attempt_id)
    return await service._result(session, attempt=attempt)


@router.post("/attempts/{attempt_id}/submit", response_model=AttemptResult)
async def submit_attempt(
    attempt_id: uuid.UUID,
    payload: AttemptSubmit,
    session: SessionDep,
    user: CurrentUser,
    provider: LLMProvider = Depends(get_llm_provider),
) -> AttemptResult:
    attempt = await _attempt_for(session, user, attempt_id)
    if attempt.student_id != user.id:
        raise PermissionDenied("Only the student who started the attempt can submit it.")
    return await service.submit_attempt(
        session, provider=provider, attempt=attempt, student=user, payload=payload
    )


@router.post("/answers/{answer_id}/correct", response_model=AnswerRead)
async def correct_answer(
    answer_id: uuid.UUID,
    payload: AnswerCorrection,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> AnswerRead:
    answer = await session.get(Answer, answer_id)
    if answer is None:
        raise NotFound("Answer was not found.")
    attempt = await session.get(AssessmentAttempt, answer.attempt_id)
    if attempt is None:
        raise NotFound("Attempt was not found.")
    assessment = await service.load(
        session, assessment_id=attempt.assessment_id, organisation_id=actor.organisation_id
    )
    await require_classroom_manager(session, user=actor, classroom_id=assessment.classroom_id)
    answer = await service.correct_answer(session, answer=answer, teacher=actor, correction=payload)
    return AnswerRead.model_validate(answer)
