"""Lesson plan routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select

from agents.base import LLMProvider
from app.api.deps import (
    SessionDep,
    get_llm_provider,
    require_staff,
)
from app.models.lesson_plan import LessonPlan
from app.models.user import User
from app.schemas.lesson_plan import (
    LessonPlanGenerate,
    LessonPlanRead,
    LessonPlanUpdate,
)
from app.services.access import require_classroom_manager, resolve_classroom_access
from app.services.knowledge import KnowledgeService
from app.services.lesson_plans import LessonPlanService

router = APIRouter(prefix="/lesson-plans", tags=["lesson-plans"])
service = LessonPlanService()
knowledge = KnowledgeService()


@router.post("/generate", response_model=LessonPlanRead, status_code=status.HTTP_201_CREATED)
async def generate_lesson_plan(
    payload: LessonPlanGenerate,
    session: SessionDep,
    actor: User = Depends(require_staff),
    provider: LLMProvider = Depends(get_llm_provider),
) -> LessonPlanRead:
    access = await require_classroom_manager(session, user=actor, classroom_id=payload.classroom_id)
    excerpts = await knowledge.authorised_excerpts(
        session, user=actor, document_ids=payload.source_document_ids
    )
    plan = await service.generate(
        session,
        provider=provider,
        actor=actor,
        access=access,
        topic=payload.topic,
        objectives=payload.objectives,
        duration_minutes=payload.duration_minutes,
        excerpts=excerpts,
    )
    return LessonPlanRead.model_validate(plan)


@router.get("", response_model=list[LessonPlanRead])
async def list_lesson_plans(
    session: SessionDep,
    actor: User = Depends(require_staff),
    classroom_id: uuid.UUID | None = Query(default=None),
) -> list[LessonPlanRead]:
    if classroom_id:
        await resolve_classroom_access(session, user=actor, classroom_id=classroom_id)
    query = select(LessonPlan).where(LessonPlan.organisation_id == actor.organisation_id)
    if classroom_id:
        query = query.where(LessonPlan.classroom_id == classroom_id)
    query = query.order_by(LessonPlan.created_at.desc())
    plans = (await session.execute(query)).scalars().all()
    return [LessonPlanRead.model_validate(plan) for plan in plans]


@router.get("/{plan_id}", response_model=LessonPlanRead)
async def get_lesson_plan(
    plan_id: uuid.UUID, session: SessionDep, actor: User = Depends(require_staff)
) -> LessonPlanRead:
    plan = await service.get(session, plan_id=plan_id, organisation_id=actor.organisation_id)
    await resolve_classroom_access(session, user=actor, classroom_id=plan.classroom_id)
    return LessonPlanRead.model_validate(plan)


@router.patch("/{plan_id}", response_model=LessonPlanRead)
async def update_lesson_plan(
    plan_id: uuid.UUID,
    payload: LessonPlanUpdate,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> LessonPlanRead:
    plan = await service.get(session, plan_id=plan_id, organisation_id=actor.organisation_id)
    await require_classroom_manager(session, user=actor, classroom_id=plan.classroom_id)
    plan = await service.update(session, plan=plan, payload=payload)
    return LessonPlanRead.model_validate(plan)


@router.post("/{plan_id}/approve", response_model=LessonPlanRead)
async def approve_lesson_plan(
    plan_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
    note: str | None = Query(default=None, max_length=2000),
) -> LessonPlanRead:
    plan = await service.get(session, plan_id=plan_id, organisation_id=actor.organisation_id)
    await require_classroom_manager(session, user=actor, classroom_id=plan.classroom_id)
    plan = await service.approve(session, plan=plan, teacher=actor, note=note)
    return LessonPlanRead.model_validate(plan)
