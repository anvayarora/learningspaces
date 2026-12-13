"""Submission and OCR schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class SubmissionRead(ORMModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    classroom_id: uuid.UUID
    class_session_id: uuid.UUID | None
    student_id: uuid.UUID
    original_filename: str
    content_type: str
    size_bytes: int
    checksum_sha256: str
    status: str
    ocr_text: str | None
    ocr_provider: str | None
    ocr_confidence: float | None
    ocr_error: str | None
    ocr_completed_at: datetime | None
    teacher_corrected_text: str | None
    teacher_verified_by_id: uuid.UUID | None
    teacher_verified_at: datetime | None
    teacher_verification_note: str | None
    created_at: datetime
    updated_at: datetime


class OcrRequest(BaseModel):
    provider: str | None = None


class OcrResult(BaseModel):
    submission_id: uuid.UUID
    status: str
    text: str | None
    provider: str | None
    confidence: float | None
    error: str | None
    is_derived_from_original: bool = True


class SubmissionVerify(BaseModel):
    note: str | None = Field(default=None, max_length=2000)
    corrected_text: str | None = Field(default=None, max_length=100_000)
