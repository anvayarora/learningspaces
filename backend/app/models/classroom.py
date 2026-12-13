"""Classroom, membership and live class session models.

A classroom is a persistent teaching space. A class session is one live or
scheduled occurrence of that classroom.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import (
    ClassroomStatus,
    MediaCleanupStatus,
    MemberRole,
    MemberStatus,
    SessionStatus,
)


class Classroom(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "classrooms"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'archived')", name="classrooms_status_valid"),
    )

    organisation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organisations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ClassroomStatus.ACTIVE, server_default="active"
    )
    join_code: Mapped[str] = mapped_column(String(12), unique=True, nullable=False, index=True)
    created_by_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class ClassroomMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "classroom_members"
    __table_args__ = (
        UniqueConstraint("classroom_id", "user_id", name="uq_classroom_members_classroom_user"),
        CheckConstraint("role IN ('teacher', 'student')", name="classroom_members_role_valid"),
        CheckConstraint("status IN ('active', 'removed')", name="classroom_members_status_valid"),
    )

    classroom_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("classrooms.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False, default=MemberRole.STUDENT)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=MemberStatus.ACTIVE, server_default="active"
    )


class ClassSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "class_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'live', 'ended', 'cancelled')",
            name="class_sessions_status_valid",
        ),
        CheckConstraint(
            "scheduled_end IS NULL OR scheduled_start IS NULL OR scheduled_end > scheduled_start",
            name="class_sessions_time_order",
        ),
        CheckConstraint(
            "media_cleanup_status IN ('not_required', 'pending', 'complete', 'failed')",
            name="media_cleanup_status_valid",
        ),
        # At most one live session per classroom, enforced by PostgreSQL.
        Index(
            "uq_class_sessions_one_live",
            "classroom_id",
            unique=True,
            postgresql_where=text("status = 'live'"),
        ),
    )

    classroom_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("classrooms.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=SessionStatus.SCHEDULED,
        server_default="scheduled",
        index=True,
    )
    title: Mapped[str | None] = mapped_column(String(200))
    scheduled_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scheduled_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    livekit_room_name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    # LiveKit cleanup is tracked separately from the class state so a provider
    # failure can be retried and survives an application restart.
    media_cleanup_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=MediaCleanupStatus.NOT_REQUIRED,
        server_default="not_required",
        index=True,
    )
    media_cleanup_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    media_cleanup_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # Identities that received a token for this session. They are revoked when
    # the room is terminated, including tokens never used to connect.
    media_issued_identities: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    participant_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_by_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
