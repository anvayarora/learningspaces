"""Approval workflow schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class ApprovalRead(ORMModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    classroom_id: uuid.UUID | None
    target_type: str
    target_id: uuid.UUID
    target_version: int
    title: str
    summary: str | None
    payload: dict
    status: str
    requested_by_id: uuid.UUID | None
    decided_by_id: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    created_at: datetime
    updated_at: datetime


class ApprovalDecision(BaseModel):
    note: str | None = Field(default=None, max_length=2000)
