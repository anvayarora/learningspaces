"""Canvas documents and ordered stroke events."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import CanvasEventType, CanvasType


class Canvas(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "canvases"
    __table_args__ = (
        CheckConstraint("type IN ('individual', 'shared')", name="canvases_type_valid"),
        CheckConstraint(
            "(type = 'individual' AND owner_id IS NOT NULL)"
            " OR (type = 'shared' AND classroom_id IS NOT NULL)",
            name="canvases_owner_or_classroom",
        ),
    )

    organisation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organisations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    classroom_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("classrooms.id", ondelete="CASCADE"),
        index=True,
    )
    class_session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("class_sessions.id", ondelete="SET NULL")
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[str] = mapped_column(String(20), nullable=False, default=CanvasType.INDIVIDUAL)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="Canvas")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    is_locked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    snapshot: Mapped[dict | None] = mapped_column(JSONB)


class CanvasEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "canvas_events"
    __table_args__ = (
        UniqueConstraint("canvas_id", "seq", name="uq_canvas_events_canvas_seq"),
        UniqueConstraint(
            "canvas_id", "client_event_id", name="uq_canvas_events_canvas_client_event"
        ),
        CheckConstraint("seq > 0", name="canvas_events_seq_positive"),
        CheckConstraint(
            "event_type IN ('stroke_start', 'stroke_move', 'stroke_end', 'clear', 'snapshot')",
            name="canvas_events_type_valid",
        ),
        CheckConstraint(
            "(event_type <> 'stroke_move' AND event_type <> 'stroke_start') OR payload IS NOT NULL",
            name="canvas_events_payload_present",
        ),
    )

    canvas_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("canvases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default=CanvasEventType.STROKE_MOVE
    )
    client_event_id: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
