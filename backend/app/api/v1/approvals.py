"""Approval queue routes for AI-generated content.

Content-specific approval endpoints perform the state change. This queue shows
pending work and delegates decisions to the same rules.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.api.deps import SessionDep, require_staff
from app.core.errors import Conflict, NotFound
from app.models.approval import ApprovalRequest
from app.models.assessment import Assessment
from app.models.enums import (
    ApprovalStatus,
    ApprovalType,
    InterventionStatus,
)
from app.models.lesson_plan import LessonPlan
from app.models.telemetry import Intervention
from app.models.user import User
from app.schemas.approval import ApprovalDecision, ApprovalRead
from app.services.access import require_classroom_manager
from app.services.approvals import ApprovalService
from app.services.assessments import AssessmentService
from app.services.lesson_plans import LessonPlanService

router = APIRouter(prefix="/approvals", tags=["approvals"])
approval_service = ApprovalService()


@router.get("", response_model=list[ApprovalRead])
async def list_approvals(
    session: SessionDep,
    actor: User = Depends(require_staff),
    status_filter: ApprovalStatus = Query(default=ApprovalStatus.PENDING, alias="status"),
) -> list[ApprovalRead]:
    query = select(ApprovalRequest).where(
        ApprovalRequest.organisation_id == actor.organisation_id,
        ApprovalRequest.status == status_filter,
    )
    query = query.order_by(ApprovalRequest.created_at)
    items = (await session.execute(query)).scalars().all()
    return [ApprovalRead.model_validate(item) for item in items]


@router.get("/{approval_id}", response_model=ApprovalRead)
async def get_approval(
    approval_id: uuid.UUID, session: SessionDep, actor: User = Depends(require_staff)
) -> ApprovalRead:
    approval = await approval_service.get(
        session, approval_id=approval_id, organisation_id=actor.organisation_id
    )
    return ApprovalRead.model_validate(approval)


@router.post("/{approval_id}/approve", response_model=ApprovalRead)
async def approve(
    approval_id: uuid.UUID,
    payload: ApprovalDecision,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> ApprovalRead:
    return await _decide(session, actor, approval_id, payload.note, approve=True)


@router.post("/{approval_id}/reject", response_model=ApprovalRead)
async def reject(
    approval_id: uuid.UUID,
    payload: ApprovalDecision,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> ApprovalRead:
    return await _decide(session, actor, approval_id, payload.note, approve=False)


async def _target_classroom_id(session, approval: ApprovalRequest) -> uuid.UUID:
    """Resolve the classroom that owns an approval target.

    The same lookup is used for approval and rejection, so a teacher cannot act
    on another teacher's classroom by rejecting instead of approving.
    """
    if approval.target_type == ApprovalType.ASSESSMENT:
        assessment = await session.get(Assessment, approval.target_id)
        if assessment is None:
            raise NotFound("Assessment was not found.")
        return assessment.classroom_id
    if approval.target_type == ApprovalType.LESSON_PLAN:
        plan = await session.get(LessonPlan, approval.target_id)
        if plan is None:
            raise NotFound("Lesson plan was not found.")
        return plan.classroom_id
    intervention = await session.get(Intervention, approval.target_id)
    if intervention is None:
        raise NotFound("Intervention was not found.")
    return intervention.classroom_id


async def _decide(
    session, actor: User, approval_id: uuid.UUID, note: str | None, *, approve: bool
) -> ApprovalRead:
    approval = await approval_service.get(
        session, approval_id=approval_id, organisation_id=actor.organisation_id
    )
    if approval.status != ApprovalStatus.PENDING:
        raise Conflict("This approval request was already decided.")

    # Authorise the classroom before any decision, for both approve and reject.
    classroom_id = await _target_classroom_id(session, approval)
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)

    if not approve:
        await approval_service.decide(
            session, approval=approval, actor=actor, approve=False, note=note
        )
        if approval.target_type == ApprovalType.INTERVENTION:
            intervention = await session.get(Intervention, approval.target_id)
            if intervention is not None:
                intervention.status = InterventionStatus.REJECTED
                intervention.approved_by_id = actor.id
                intervention.approved_at = datetime.now(UTC)
                intervention.decision_note = note
        await session.commit()
        await session.refresh(approval)
        return ApprovalRead.model_validate(approval)

    if approval.target_type == ApprovalType.ASSESSMENT:
        assessment = await session.get(Assessment, approval.target_id)
        assert assessment is not None
        await AssessmentService().approve(session, assessment=assessment, teacher=actor, note=note)

    elif approval.target_type == ApprovalType.LESSON_PLAN:
        plan = await session.get(LessonPlan, approval.target_id)
        assert plan is not None
        await LessonPlanService().approve(session, plan=plan, teacher=actor, note=note)

    else:
        intervention = await session.get(Intervention, approval.target_id)
        assert intervention is not None
        intervention.status = InterventionStatus.APPROVED
        intervention.approved_by_id = actor.id
        intervention.approved_at = datetime.now(UTC)
        intervention.decision_note = note
        await approval_service.decide(
            session, approval=approval, actor=actor, approve=True, note=note
        )
        await session.commit()

    await session.refresh(approval)
    return ApprovalRead.model_validate(approval)
