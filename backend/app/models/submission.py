"""Notebook submissions. The original upload is always kept unchanged."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import SubmissionStatus


class Submission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "submissions"
    __table_args__ = (
        UniqueConstraint(
            "student_id", "idempotency_key", name="uq_submissions_student_idempotency"
        ),
        CheckConstraint(
            "status IN ('uploaded', 'ocr_pending', 'ocr_complete', 'ocr_failed', 'verified')",
            name="submissions_status_valid",
        ),
        CheckConstraint("size_bytes > 0", name="submissions_size_positive"),
    )

    organisation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organisations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    classroom_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("classrooms.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    class_session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("class_sessions.id", ondelete="SET NULL"), index=True
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SubmissionStatus.UPLOADED, server_default="uploaded"
    )

    # OCR output is derived data. It never replaces the original file.
    ocr_text: Mapped[str | None] = mapped_column(Text)
    ocr_provider: Mapped[str | None] = mapped_column(String(40))
    ocr_confidence: Mapped[float | None]
    ocr_error: Mapped[str | None] = mapped_column(Text)
    ocr_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Teacher-editable representation. Kept separate from ocr_text so the source
    # of each version stays clear.
    teacher_corrected_text: Mapped[str | None] = mapped_column(Text)

    teacher_verified_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    teacher_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    teacher_verification_note: Mapped[str | None] = mapped_column(Text)
