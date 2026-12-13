"""Evidence recording for learning events."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import EventSource
from app.models.telemetry import LearningEvent
from app.models.user import User


class TelemetryService:
    @staticmethod
    def record(
        session: AsyncSession,
        *,
        organisation_id: uuid.UUID,
        event_type: str,
        actor: User | None = None,
        classroom_id: uuid.UUID | None = None,
        class_session_id: uuid.UUID | None = None,
        source: EventSource = EventSource.SYSTEM,
        payload: dict[str, Any] | None = None,
        correlation_id: str | None = None,
    ) -> LearningEvent:
        """Add an event to the unit of work. The caller commits."""
        event = LearningEvent(
            organisation_id=organisation_id,
            classroom_id=classroom_id,
            class_session_id=class_session_id,
            actor_id=actor.id if actor else None,
            event_type=event_type,
            source=source,
            payload=payload or {},
            correlation_id=correlation_id,
        )
        session.add(event)
        return event

    @staticmethod
    async def list_events(
        session: AsyncSession,
        *,
        organisation_id: uuid.UUID,
        classroom_id: uuid.UUID | None = None,
        student_id: uuid.UUID | None = None,
        limit: int = 100,
    ) -> list[LearningEvent]:
        query = select(LearningEvent).where(LearningEvent.organisation_id == organisation_id)
        if classroom_id:
            query = query.where(LearningEvent.classroom_id == classroom_id)
        if student_id:
            query = query.where(LearningEvent.actor_id == student_id)
        query = query.order_by(LearningEvent.occurred_at.desc()).limit(limit)
        return list((await session.execute(query)).scalars().all())
