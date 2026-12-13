"""Lesson plan schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class LessonPlanGenerate(BaseModel):
    classroom_id: uuid.UUID
    topic: str = Field(min_length=3, max_length=300)
    objectives: list[str] = Field(default_factory=list, max_length=10)
    duration_minutes: int = Field(default=45, ge=5, le=240)
    source_document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)


class LessonPlanUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=255)
    summary: str | None = Field(default=None, max_length=2000)
    objectives: list[str] | None = None
    content: dict | None = None


class LessonPlanRead(ORMModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    classroom_id: uuid.UUID
    title: str
    summary: str | None
    objectives: list
    content: dict
    status: str
    source: str
    ai_generated: bool
    model: str | None
    version: int
    approved_version: int | None
    approved_by_id: uuid.UUID | None
    approved_at: datetime | None
    created_by_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
