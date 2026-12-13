"""Teacher approval workflow for AI-generated content."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.models.approval import ApprovalRequest
from app.models.enums import ApprovalStatus
from app.models.user import User


class ApprovalService:
    async def create(
        self,
        session: AsyncSession,
        *,
        organisation_id: uuid.UUID,
        target_type: str,
        target_id: uuid.UUID,
        target_version: int,
        title: str,
        summary: str | None = None,
        payload: dict | None = None,
        classroom_id: uuid.UUID | None = None,
        requested_by: User | None = None,
    ) -> ApprovalRequest:
        """Create one pending request per target version.

        Repeated generation or repeated button presses must not create duplicate
        approval tasks.
        """
        existing = (
            await session.execute(
                select(ApprovalRequest).where(
                    ApprovalRequest.target_type == target_type,
                    ApprovalRequest.target_id == target_id,
                    ApprovalRequest.target_version == target_version,
                    ApprovalRequest.status == ApprovalStatus.PENDING,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        approval = ApprovalRequest(
            organisation_id=organisation_id,
            classroom_id=classroom_id,
            target_type=target_type,
            target_id=target_id,
            target_version=target_version,
            title=title,
            summary=summary,
            payload=payload or {},
            status=ApprovalStatus.PENDING,
            requested_by_id=requested_by.id if requested_by else None,
        )
        session.add(approval)
        await session.flush()
        return approval

    async def get(
        self, session: AsyncSession, *, approval_id: uuid.UUID, organisation_id: uuid.UUID
    ) -> ApprovalRequest:
        approval = await session.get(ApprovalRequest, approval_id)
        if approval is None or approval.organisation_id != organisation_id:
            raise NotFound("Approval request was not found.")
        return approval

    async def decide(
        self,
        session: AsyncSession,
        *,
        approval: ApprovalRequest,
        actor: User,
        approve: bool,
        note: str | None = None,
    ) -> ApprovalRequest:
        if approval.status != ApprovalStatus.PENDING:
            raise Conflict("This approval request was already decided.")
        approval.status = ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED
        approval.decided_by_id = actor.id
        approval.decided_at = datetime.now(UTC)
        approval.decision_note = note
        await session.flush()
        return approval

    async def list_pending(
        self, session: AsyncSession, *, organisation_id: uuid.UUID
    ) -> list[ApprovalRequest]:
        return list(
            (
                await session.execute(
                    select(ApprovalRequest)
                    .where(
                        ApprovalRequest.organisation_id == organisation_id,
                        ApprovalRequest.status == ApprovalStatus.PENDING,
                    )
                    .order_by(ApprovalRequest.created_at)
                )
            )
            .scalars()
            .all()
        )
