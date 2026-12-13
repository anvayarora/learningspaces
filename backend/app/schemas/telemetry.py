"""Learning telemetry, gap and intervention schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import GapStatus
from app.schemas.common import ORMModel


class LearningEventRead(ORMModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    classroom_id: uuid.UUID | None
    class_session_id: uuid.UUID | None
    actor_id: uuid.UUID | None
    event_type: str
    source: str
    payload: dict
    occurred_at: datetime


class KnowledgeGapRead(ORMModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    classroom_id: uuid.UUID
    student_id: uuid.UUID
    concept: str
    status: str
    summary: str | None
    evidence: list
    ai_generated: bool
    reviewed_by_id: uuid.UUID | None
    reviewed_at: datetime | None
    created_at: datetime


class GapReview(BaseModel):
    status: GapStatus
    note: str | None = Field(default=None, max_length=2000)


class InterventionRead(ORMModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    classroom_id: uuid.UUID
    student_id: uuid.UUID
    knowledge_gap_id: uuid.UUID | None
    title: str
    content: dict
    status: str
    proposed_by_agent: bool
    model: str | None
    approved_by_id: uuid.UUID | None
    approved_at: datetime | None
    decision_note: str | None
    delivered_at: datetime | None
    created_at: datetime
