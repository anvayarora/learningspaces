"""Canvas creation, ordered events and snapshot persistence."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, PermissionDenied
from app.models.canvas import Canvas, CanvasEvent
from app.models.enums import CanvasType
from app.models.user import User
from app.schemas.canvas import CanvasCreate
from app.services.access import ClassroomAccess, resolve_classroom_access


class CanvasService:
    async def create(self, session: AsyncSession, *, user: User, payload: CanvasCreate) -> Canvas:
        if payload.type == CanvasType.SHARED:
            if payload.classroom_id is None:
                raise PermissionDenied("A shared canvas needs a classroom.")
            access = await resolve_classroom_access(
                session, user=user, classroom_id=payload.classroom_id
            )
            if not access.can_manage:
                raise PermissionDenied("Only teachers can create shared canvases.")
            canvas = Canvas(
                organisation_id=user.organisation_id,
                classroom_id=payload.classroom_id,
                class_session_id=payload.class_session_id,
                type=CanvasType.SHARED,
                title=payload.title,
            )
        else:
            canvas = Canvas(
                organisation_id=user.organisation_id,
                classroom_id=payload.classroom_id,
                class_session_id=payload.class_session_id,
                owner_id=user.id,
                type=CanvasType.INDIVIDUAL,
                title=payload.title,
            )
        session.add(canvas)
        await session.commit()
        await session.refresh(canvas)
        return canvas

    async def get(self, session: AsyncSession, canvas_id: uuid.UUID) -> Canvas:
        canvas = await session.get(Canvas, canvas_id)
        if canvas is None:
            raise NotFound("Canvas was not found.")
        return canvas

    async def authorise(
        self, session: AsyncSession, *, user: User, canvas: Canvas
    ) -> tuple[Canvas, ClassroomAccess | None]:
        if canvas.organisation_id != user.organisation_id:
            raise NotFound("Canvas was not found.")
        if canvas.type == CanvasType.INDIVIDUAL:
            if canvas.owner_id != user.id:
                raise PermissionDenied("This canvas belongs to another student.")
            return canvas, None
        if canvas.classroom_id is None:
            raise NotFound("Canvas was not found.")
        access = await resolve_classroom_access(
            session, user=user, classroom_id=canvas.classroom_id
        )
        return canvas, access

    async def latest_seq(self, session: AsyncSession, canvas_id: uuid.UUID) -> int:
        return (
            await session.execute(
                select(func.coalesce(func.max(CanvasEvent.seq), 0)).where(
                    CanvasEvent.canvas_id == canvas_id
                )
            )
        ).scalar_one()

    async def append_event(
        self,
        session: AsyncSession,
        *,
        canvas: Canvas,
        actor: User,
        event_type: str,
        payload: dict | None,
        client_event_id: str | None,
    ) -> CanvasEvent:
        if canvas.is_locked:
            raise Conflict("This canvas is locked.")

        if client_event_id:
            existing = (
                await session.execute(
                    select(CanvasEvent).where(
                        CanvasEvent.canvas_id == canvas.id,
                        CanvasEvent.client_event_id == client_event_id,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                # Duplicate delivery after a reconnect: return the stored event.
                return existing

        for _ in range(3):
            next_seq = await self.latest_seq(session, canvas.id) + 1
            event = CanvasEvent(
                canvas_id=canvas.id,
                actor_id=actor.id,
                seq=next_seq,
                event_type=event_type,
                client_event_id=client_event_id,
                payload=payload,
            )
            session.add(event)
            try:
                await session.commit()
                await session.refresh(event)
                return event
            except IntegrityError as exc:
                await session.rollback()
                if client_event_id:
                    existing = (
                        await session.execute(
                            select(CanvasEvent).where(
                                CanvasEvent.canvas_id == canvas.id,
                                CanvasEvent.client_event_id == client_event_id,
                            )
                        )
                    ).scalar_one_or_none()
                    if existing is not None:
                        return existing
                if "uq_canvas_events_canvas_seq" not in str(exc.orig):
                    raise
        raise Conflict("Canvas changed concurrently. Retry the event.")

    async def list_events(
        self, session: AsyncSession, *, canvas_id: uuid.UUID, after_seq: int = 0, limit: int = 500
    ) -> list[CanvasEvent]:
        return list(
            (
                await session.execute(
                    select(CanvasEvent)
                    .where(CanvasEvent.canvas_id == canvas_id, CanvasEvent.seq > after_seq)
                    .order_by(CanvasEvent.seq)
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )

    async def save_snapshot(
        self, session: AsyncSession, *, canvas: Canvas, version: int, snapshot: dict
    ) -> Canvas:
        canvas.snapshot = snapshot
        canvas.version = max(version, canvas.version)
        await session.commit()
        await session.refresh(canvas)
        return canvas

    async def set_locked(self, session: AsyncSession, *, canvas: Canvas, locked: bool) -> Canvas:
        canvas.is_locked = locked
        await session.commit()
        await session.refresh(canvas)
        return canvas
