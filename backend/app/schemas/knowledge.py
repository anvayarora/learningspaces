"""Knowledge base schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class KnowledgeDocumentRead(ORMModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    scope: str
    classroom_id: uuid.UUID | None
    student_id: uuid.UUID | None
    title: str
    original_filename: str
    content_type: str
    size_bytes: int
    status: str
    error: str | None
    char_count: int
    created_by_id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class KnowledgeQuery(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    classroom_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None
    limit: int = Field(default=5, ge=1, le=20)


class KnowledgeSearchHit(BaseModel):
    document_id: uuid.UUID
    document_title: str
    chunk_index: int
    excerpt: str
    score: float


class KnowledgeSearchResponse(BaseModel):
    query: str
    hits: list[KnowledgeSearchHit]
