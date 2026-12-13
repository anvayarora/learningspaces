"""Notebook submission, OCR and verification routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Header, Query, UploadFile, status
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep, get_storage, require_staff
from app.core.config import Settings, get_settings
from app.models.submission import Submission
from app.models.user import User
from app.schemas.submission import (
    OcrRequest,
    OcrResult,
    SubmissionRead,
    SubmissionVerify,
)
from app.services.access import require_classroom_manager, resolve_classroom_access
from app.services.ocr import build_ocr_provider
from app.services.storage import StorageProvider
from app.services.submissions import SubmissionService

router = APIRouter(tags=["submissions"])
service = SubmissionService()


@router.post(
    "/classrooms/{classroom_id}/submissions",
    response_model=SubmissionRead,
    status_code=status.HTTP_201_CREATED,
)
async def upload_submission(
    classroom_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    file: UploadFile = File(...),
    class_session_id: uuid.UUID | None = Query(default=None),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    storage: StorageProvider = Depends(get_storage),
    settings: Settings = Depends(get_settings),
) -> SubmissionRead:
    access = await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
    submission = await service.create(
        session,
        storage=storage,
        user=user,
        access=access,
        upload=file,
        idempotency_key=idempotency_key,
        class_session_id=class_session_id,
        max_upload_size=settings.max_upload_size,
    )
    return SubmissionRead.model_validate(submission)


@router.get("/classrooms/{classroom_id}/submissions", response_model=list[SubmissionRead])
async def list_submissions(
    classroom_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
    student_id: uuid.UUID | None = Query(default=None),
) -> list[SubmissionRead]:
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    query = select(Submission).where(Submission.classroom_id == classroom_id)
    if student_id:
        query = query.where(Submission.student_id == student_id)
    query = query.order_by(Submission.created_at.desc()).limit(200)
    submissions = (await session.execute(query)).scalars().all()
    return [SubmissionRead.model_validate(item) for item in submissions]


@router.get(
    "/classrooms/{classroom_id}/submissions/{submission_id}",
    response_model=SubmissionRead,
)
async def get_submission(
    classroom_id: uuid.UUID,
    submission_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
) -> SubmissionRead:
    submission = await service.get_for_classroom(
        session,
        user=user,
        classroom_id=classroom_id,
        submission_id=submission_id,
    )
    return SubmissionRead.model_validate(submission)


@router.post(
    "/classrooms/{classroom_id}/submissions/{submission_id}/ocr",
    response_model=OcrResult,
)
async def run_ocr(
    classroom_id: uuid.UUID,
    submission_id: uuid.UUID,
    payload: OcrRequest,
    session: SessionDep,
    user: CurrentUser,
    storage: StorageProvider = Depends(get_storage),
    settings: Settings = Depends(get_settings),
) -> OcrResult:
    submission = await service.get_for_classroom(
        session,
        user=user,
        classroom_id=classroom_id,
        submission_id=submission_id,
    )
    provider = build_ocr_provider(settings, payload.provider)
    return await service.run_ocr(session, submission=submission, provider=provider, storage=storage)


@router.post(
    "/classrooms/{classroom_id}/submissions/{submission_id}/verify",
    response_model=SubmissionRead,
)
async def verify_submission(
    classroom_id: uuid.UUID,
    submission_id: uuid.UUID,
    payload: SubmissionVerify,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> SubmissionRead:
    await require_classroom_manager(session, user=actor, classroom_id=classroom_id)
    submission = await session.get(Submission, submission_id)
    if submission is None or submission.classroom_id != classroom_id:
        from app.core.errors import NotFound

        raise NotFound("Submission was not found.")
    submission = await service.verify(
        session,
        submission=submission,
        teacher=actor,
        note=payload.note,
        corrected_text=payload.corrected_text,
    )
    return SubmissionRead.model_validate(submission)
