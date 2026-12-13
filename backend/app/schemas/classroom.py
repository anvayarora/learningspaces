"""Classroom, membership and class session schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import ORMModel


class ClassroomCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    subject: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=4000)


class ClassroomUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    subject: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=4000)


class ClassroomRead(ORMModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    name: str
    subject: str | None
    description: str | None
    status: str
    join_code: str
    created_by_id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class ClassroomMemberRead(ORMModel):
    id: uuid.UUID
    classroom_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    status: str
    created_at: datetime


class TeacherAssignment(BaseModel):
    user_id: uuid.UUID


class StudentEnrolment(BaseModel):
    user_id: uuid.UUID


class SessionCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None

    @field_validator("scheduled_end")
    @classmethod
    def _check_order(cls, value: datetime | None, info):
        start = info.data.get("scheduled_start")
        if value and start and value <= start:
            raise ValueError("scheduled_end must be after scheduled_start")
        return value


class SessionRead(ORMModel):
    id: uuid.UUID
    classroom_id: uuid.UUID
    status: str
    title: str | None
    scheduled_start: datetime | None
    scheduled_end: datetime | None
    started_at: datetime | None
    ended_at: datetime | None
    livekit_room_name: str
    media_cleanup_status: str
    media_cleanup_attempts: int
    participant_count: int
    created_by_id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class ClassroomJoinResponse(BaseModel):
    classroom: ClassroomRead
    session: SessionRead | None
    websocket_path: str
    video_available: bool
    video: dict | None = None
