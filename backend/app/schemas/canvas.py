"""Canvas schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import CanvasEventType, CanvasType
from app.schemas.common import ORMModel


class CanvasCreate(BaseModel):
    type: CanvasType
    classroom_id: uuid.UUID | None = None
    class_session_id: uuid.UUID | None = None
    title: str = Field(default="Canvas", min_length=1, max_length=200)


class CanvasRead(ORMModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    classroom_id: uuid.UUID | None
    class_session_id: uuid.UUID | None
    owner_id: uuid.UUID | None
    type: str
    title: str
    version: int
    is_locked: bool
    snapshot: dict | None
    created_at: datetime
    updated_at: datetime


class CanvasEventCreate(BaseModel):
    event_type: CanvasEventType
    client_event_id: str | None = Field(default=None, max_length=64)
    payload: dict | None = None


class CanvasEventRead(ORMModel):
    id: uuid.UUID
    canvas_id: uuid.UUID
    actor_id: uuid.UUID
    seq: int
    event_type: str
    client_event_id: str | None
    payload: dict | None
    created_at: datetime


class CanvasSnapshotWrite(BaseModel):
    version: int = Field(ge=1)
    snapshot: dict


class CanvasEventsPage(BaseModel):
    canvas: CanvasRead
    events: list[CanvasEventRead]
    latest_seq: int
