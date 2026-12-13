"""Learning telemetry, knowledge gap and intervention routes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep, require_staff
from app.core.errors import Conflict, NotFound, PermissionDenied
from app.models.approval import ApprovalRequest
from app.models.enums import ApprovalStatus, ApprovalType, EventSource, InterventionStatus
from app.models.telemetry import Intervention, KnowledgeGap
from app.models.user import User
from app.schemas.telemetry import (
    GapReview,
    InterventionRead,
    KnowledgeGapRead,
    LearningEventRead,
)
from app.services.access import require_classroom_manager, resolve_classroom_access
from app.services.approvals import ApprovalService
from app.services.telemetry import TelemetryService

router = APIRouter(tags=["telemetry"])
telemetry = TelemetryService()
approvals = ApprovalService()


@router.get("/classrooms/{classroom_id}/telemetry", response_model=list[LearningEventRead])
async def classroom_telemetry(
    classroom_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
    student_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[LearningEventRead]:
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    events = await telemetry.list_events(
        session,
        organisation_id=actor.organisation_id,
        classroom_id=classroom_id,
        student_id=student_id,
        limit=limit,
    )
    return [LearningEventRead.model_validate(event) for event in events]


@router.get("/classrooms/{classroom_id}/gaps", response_model=list[KnowledgeGapRead])
async def classroom_gaps(
    classroom_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
    student_id: uuid.UUID | None = Query(default=None),
) -> list[KnowledgeGapRead]:
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    query = select(KnowledgeGap).where(KnowledgeGap.classroom_id == classroom_id)
    if student_id:
        query = query.where(KnowledgeGap.student_id == student_id)
    query = query.order_by(KnowledgeGap.created_at.desc())
    gaps = (await session.execute(query)).scalars().all()
    return [KnowledgeGapRead.model_validate(gap) for gap in gaps]


@router.get("/students/{student_id}/gaps", response_model=list[KnowledgeGapRead])
async def student_gaps(
    student_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> list[KnowledgeGapRead]:
    if user.role != "admin" and user.id != student_id:
        raise PermissionDenied("You can only view your own learning gaps.")
    query = (
        select(KnowledgeGap)
        .where(
            KnowledgeGap.student_id == student_id,
            KnowledgeGap.organisation_id == user.organisation_id,
        )
        .order_by(KnowledgeGap.created_at.desc())
    )
    gaps = (await session.execute(query)).scalars().all()
    return [KnowledgeGapRead.model_validate(gap) for gap in gaps]


@router.post("/gaps/{gap_id}/review", response_model=KnowledgeGapRead)
async def review_gap(
    gap_id: uuid.UUID,
    payload: GapReview,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> KnowledgeGapRead:
    gap = await session.get(KnowledgeGap, gap_id)
    if gap is None or gap.organisation_id != actor.organisation_id:
        raise NotFound("Knowledge gap was not found.")
    await require_classroom_manager(session, user=actor, classroom_id=gap.classroom_id)
    gap.status = payload.status
    gap.reviewed_by_id = actor.id
    gap.reviewed_at = datetime.now(UTC)
    if payload.note:
        gap.summary = payload.note
    telemetry.record(
        session,
        organisation_id=gap.organisation_id,
        event_type="knowledge_gap.reviewed",
        actor=actor,
        classroom_id=gap.classroom_id,
        source=EventSource.TEACHER,
        payload={"gap_id": str(gap.id), "status": payload.status},
    )
    await session.commit()
    await session.refresh(gap)
    return KnowledgeGapRead.model_validate(gap)


@router.get(
    "/classrooms/{classroom_id}/interventions",
    response_model=list[InterventionRead],
)
async def classroom_interventions(
    classroom_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> list[InterventionRead]:
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    query = (
        select(Intervention)
        .where(Intervention.classroom_id == classroom_id)
        .order_by(Intervention.created_at.desc())
    )
    items = (await session.execute(query)).scalars().all()
    return [InterventionRead.model_validate(item) for item in items]


async def _decide_intervention(
    session,
    *,
    actor: User,
    intervention_id: uuid.UUID,
    approve: bool,
    note: str | None,
) -> Intervention:
    intervention = await session.get(Intervention, intervention_id)
    if intervention is None or intervention.organisation_id != actor.organisation_id:
        raise NotFound("Intervention was not found.")
    await require_classroom_manager(session, user=actor, classroom_id=intervention.classroom_id)
    if intervention.status != InterventionStatus.PROPOSED:
        raise Conflict("This intervention was already decided.")

    intervention.status = InterventionStatus.APPROVED if approve else InterventionStatus.REJECTED
    intervention.approved_by_id = actor.id
    intervention.approved_at = datetime.now(UTC)
    intervention.decision_note = note

    pending = (
        await session.execute(
            select(ApprovalRequest).where(
                ApprovalRequest.target_type == ApprovalType.INTERVENTION,
                ApprovalRequest.target_id == intervention.id,
                ApprovalRequest.status == ApprovalStatus.PENDING,
            )
        )
    ).scalar_one_or_none()
    if pending is not None:
        await approvals.decide(session, approval=pending, actor=actor, approve=approve, note=note)
    await session.commit()
    await session.refresh(intervention)
    return intervention


@router.post("/interventions/{intervention_id}/approve", response_model=InterventionRead)
async def approve_intervention(
    intervention_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
    note: str | None = Query(default=None, max_length=2000),
) -> InterventionRead:
    intervention = await _decide_intervention(
        session,
        actor=actor,
        intervention_id=intervention_id,
        approve=True,
        note=note,
    )
    return InterventionRead.model_validate(intervention)


@router.post("/interventions/{intervention_id}/reject", response_model=InterventionRead)
async def reject_intervention(
    intervention_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
    note: str | None = Query(default=None, max_length=2000),
) -> InterventionRead:
    intervention = await _decide_intervention(
        session,
        actor=actor,
        intervention_id=intervention_id,
        approve=False,
        note=note,
    )
    return InterventionRead.model_validate(intervention)


@router.post("/interventions/{intervention_id}/deliver", response_model=InterventionRead)
async def deliver_intervention(
    intervention_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> InterventionRead:
    intervention = await session.get(Intervention, intervention_id)
    if intervention is None or intervention.organisation_id != actor.organisation_id:
        raise NotFound("Intervention was not found.")
    await require_classroom_manager(session, user=actor, classroom_id=intervention.classroom_id)
    if intervention.status != InterventionStatus.APPROVED:
        raise Conflict("Only an approved intervention can be delivered.")
    intervention.status = InterventionStatus.DELIVERED
    intervention.delivered_at = datetime.now(UTC)
    telemetry.record(
        session,
        organisation_id=intervention.organisation_id,
        event_type="intervention.delivered",
        actor=actor,
        classroom_id=intervention.classroom_id,
        source=EventSource.TEACHER,
        payload={"intervention_id": str(intervention.id)},
    )
    await session.commit()
    await session.refresh(intervention)
    return InterventionRead.model_validate(intervention)


@router.get("/interventions", response_model=list[InterventionRead])
async def list_interventions(
    session: SessionDep,
    actor: User = Depends(require_staff),
    classroom_id: uuid.UUID | None = Query(default=None),
) -> list[InterventionRead]:
    if classroom_id:
        await resolve_classroom_access(session, user=actor, classroom_id=classroom_id)
    query = select(Intervention).where(Intervention.organisation_id == actor.organisation_id)
    if classroom_id:
        query = query.where(Intervention.classroom_id == classroom_id)
    query = query.order_by(Intervention.created_at.desc())
    items = (await session.execute(query)).scalars().all()
    return [InterventionRead.model_validate(item) for item in items]
