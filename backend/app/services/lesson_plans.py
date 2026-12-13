"""Lesson planning with AI assistance and teacher approval."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agents.base import AgentError, LLMProvider
from agents.domains import LessonPlanAgent
from app.core.errors import NotFound
from app.models.approval import ApprovalRequest
from app.models.enums import ApprovalStatus, ApprovalType, LessonPlanStatus
from app.models.lesson_plan import LessonPlan
from app.models.user import User
from app.schemas.lesson_plan import LessonPlanUpdate
from app.services.access import ClassroomAccess
from app.services.ai_errors import map_agent_error
from app.services.approvals import ApprovalService


class LessonPlanService:
    async def generate(
        self,
        session: AsyncSession,
        *,
        provider: LLMProvider,
        actor: User,
        access: ClassroomAccess,
        topic: str,
        objectives: list[str],
        duration_minutes: int,
        excerpts: list[str],
    ) -> LessonPlan:
        agent = LessonPlanAgent(provider)
        try:
            result = await agent.generate(
                topic=topic,
                objectives=objectives,
                duration_minutes=duration_minutes,
                excerpts=excerpts,
            )
        except AgentError as exc:
            raise map_agent_error(exc) from exc

        plan = LessonPlan(
            organisation_id=actor.organisation_id,
            classroom_id=access.classroom.id,
            title=result.title,
            summary=result.summary,
            objectives=result.objectives,
            content={
                "activities": [activity.model_dump() for activity in result.activities],
                "assessment_ideas": result.assessment_ideas,
                "prompt_version": "2026-12-p0",
            },
            status=LessonPlanStatus.DRAFT,
            source="ai",
            ai_generated=True,
            model=provider.model,
            created_by_id=actor.id,
        )
        session.add(plan)
        await session.flush()
        await ApprovalService().create(
            session,
            organisation_id=actor.organisation_id,
            classroom_id=access.classroom.id,
            target_type=ApprovalType.LESSON_PLAN,
            target_id=plan.id,
            target_version=plan.version,
            title=f"Approve lesson plan: {plan.title}"[:255],
            requested_by=actor,
        )
        await session.commit()
        await session.refresh(plan)
        return plan

    async def get(
        self, session: AsyncSession, *, plan_id: uuid.UUID, organisation_id: uuid.UUID
    ) -> LessonPlan:
        plan = await session.get(LessonPlan, plan_id)
        if plan is None or plan.organisation_id != organisation_id:
            raise NotFound("Lesson plan was not found.")
        return plan

    async def update(
        self, session: AsyncSession, *, plan: LessonPlan, payload: LessonPlanUpdate
    ) -> LessonPlan:
        changed = False
        data = payload.model_dump(exclude_unset=True)
        for field, value in data.items():
            if getattr(plan, field) != value:
                setattr(plan, field, value)
                changed = True
        if changed:
            plan.version += 1
            plan.status = LessonPlanStatus.DRAFT
            plan.approved_version = None
            plan.approved_by_id = None
            plan.approved_at = None
            await ApprovalService().create(
                session,
                organisation_id=plan.organisation_id,
                classroom_id=plan.classroom_id,
                target_type=ApprovalType.LESSON_PLAN,
                target_id=plan.id,
                target_version=plan.version,
                title=f"Approve lesson plan: {plan.title}"[:255],
            )
        await session.commit()
        await session.refresh(plan)
        return plan

    async def approve(
        self, session: AsyncSession, *, plan: LessonPlan, teacher: User, note: str | None
    ) -> LessonPlan:
        if plan.status == LessonPlanStatus.APPROVED and plan.approved_version == plan.version:
            return plan
        plan.status = LessonPlanStatus.APPROVED
        plan.approved_version = plan.version
        plan.approved_by_id = teacher.id
        plan.approved_at = datetime.now(UTC)

        pending = (
            await session.execute(
                select(ApprovalRequest).where(
                    ApprovalRequest.target_type == ApprovalType.LESSON_PLAN,
                    ApprovalRequest.target_id == plan.id,
                    ApprovalRequest.target_version == plan.version,
                    ApprovalRequest.status == ApprovalStatus.PENDING,
                )
            )
        ).scalar_one_or_none()
        if pending is not None:
            await ApprovalService().decide(
                session, approval=pending, actor=teacher, approve=True, note=note
            )
        await session.commit()
        await session.refresh(plan)
        return plan
