"""Knowledge base ingestion and retrieval routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, UploadFile, status

from app.api.deps import CurrentUser, SessionDep, get_storage, require_staff
from app.core.config import Settings, get_settings
from app.core.errors import PermissionDenied
from app.models.enums import KnowledgeScope
from app.models.user import User
from app.schemas.knowledge import (
    KnowledgeDocumentRead,
    KnowledgeQuery,
    KnowledgeSearchResponse,
)
from app.services.knowledge import KnowledgeService
from app.services.storage import StorageProvider

router = APIRouter(prefix="/knowledge", tags=["knowledge"])
service = KnowledgeService()


@router.post(
    "/documents", response_model=KnowledgeDocumentRead, status_code=status.HTTP_201_CREATED
)
async def upload_document(
    session: SessionDep,
    actor: User = Depends(require_staff),
    file: UploadFile = File(...),
    title: str = Form(min_length=1, max_length=255),
    scope: KnowledgeScope = Form(...),
    classroom_id: uuid.UUID | None = Form(default=None),
    student_id: uuid.UUID | None = Form(default=None),
    storage: StorageProvider = Depends(get_storage),
    settings: Settings = Depends(get_settings),
) -> KnowledgeDocumentRead:
    document = await service.ingest(
        session,
        storage=storage,
        user=actor,
        scope=scope,
        title=title,
        upload=file,
        classroom_id=classroom_id,
        student_id=student_id,
        max_upload_size=settings.max_upload_size,
    )
    return KnowledgeDocumentRead.model_validate(document)


@router.get("/documents", response_model=list[KnowledgeDocumentRead])
async def list_documents(
    session: SessionDep,
    user: CurrentUser,
    classroom_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
) -> list[KnowledgeDocumentRead]:
    documents = await service.list_documents(
        session, user=user, classroom_id=classroom_id, student_id=student_id
    )
    return [KnowledgeDocumentRead.model_validate(item) for item in documents]


@router.get("/documents/{document_id}", response_model=KnowledgeDocumentRead)
async def get_document(
    document_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> KnowledgeDocumentRead:
    document = await service.get_document(session, user=user, document_id=document_id)
    return KnowledgeDocumentRead.model_validate(document)


@router.post("/search", response_model=KnowledgeSearchResponse)
async def search(
    payload: KnowledgeQuery, session: SessionDep, user: CurrentUser
) -> KnowledgeSearchResponse:
    if payload.student_id and user.role.value == "student":
        if payload.student_id != user.id:
            raise PermissionDenied("Students can only search their own materials.")
    hits = await service.search(
        session,
        user=user,
        query=payload.query,
        classroom_id=payload.classroom_id,
        student_id=payload.student_id,
        limit=payload.limit,
    )
    return KnowledgeSearchResponse(query=payload.query, hits=hits)
